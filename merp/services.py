"""Business logic shared by the views."""
from dataclasses import dataclass, field

from sqlalchemy import text

from . import audit, db, items, notifications, permissions, skid, util

TASK_STATUSES = ["pending", "in_progress", "paused", "blocked", "completed"]


from merp.stock import (  # noqa: F401  (moved to merp/stock.py: still reachable as services.<name>)
    move_stock, adjust_stock, create_material, update_material,
    stock_mismatches, _restore_task_stock,
)


# Man-hours of a task (SQL expression, alias t = tasks): the time each person was on its clock (a running entry counts up to now), plus the time counted
# before people clocked themselves, kept as it was counted then (clock time x the people assigned, frozen in tasks.legacy_seconds).
MAN_HOURS_SQL = """(
    (t.legacy_seconds::float8 / 3600) * GREATEST(1, (SELECT COUNT(*) FROM task_assignments a WHERE a.task_id = t.id))
    + COALESCE((SELECT SUM(EXTRACT(EPOCH FROM COALESCE(e.ended_at, now()) - e.started_at)) FROM time_entries e WHERE e.task_id = t.id), 0)::float8 / 3600
)"""


@dataclass
class Completion:
    """What happened when a task was finished (None from complete_task means it was refused). short: (material, stock now) for materials that went below zero."""
    short: list = field(default_factory=list)
    item_short: list = field(default_factory=list)       # (part number, available) for parts that now show more used than were made


def refresh_job_status(conn, job_id: int) -> None:
    """Derive a job's status from its tasks (cancelled jobs are left alone)."""
    conn.execute(text("""
        UPDATE jobs SET status = CASE
            WHEN (SELECT COUNT(*) FROM tasks WHERE job_id = :j) > 0
                 AND (SELECT COUNT(*) FROM tasks WHERE job_id = :j AND status <> 'completed') = 0
                THEN 'completed'
            WHEN EXISTS (SELECT 1 FROM tasks WHERE job_id = :j AND status IN ('in_progress', 'paused', 'completed', 'blocked'))
                THEN 'in_progress'
            ELSE 'pending' END
        WHERE id = :j AND status <> 'cancelled'
    """), {"j": job_id})


def resolve_project(conn, project: str, customer: str) -> int:
    """Find or create the project and its customer. A project has exactly one customer:
    naming an existing project with a different customer raises ValueError."""
    project, customer = project.strip(), customer.strip()
    row = conn.execute(text("SELECT p.id, c.name FROM projects p JOIN customers c ON c.id = p.customer_id "
                            "WHERE lower(p.name) = lower(:p)"), {"p": project}).first()
    if row:
        if customer and customer.lower() != row[1].lower():
            raise ValueError(f"Project “{project}” already belongs to {row[1]}, so it cannot have another customer.")
        return row[0]
    cid = conn.execute(text("SELECT id FROM customers WHERE lower(name) = lower(:c)"), {"c": customer}).scalar()
    if cid is None:
        cid = conn.execute(text("INSERT INTO customers (name) VALUES (:c) RETURNING id"), {"c": customer}).scalar()
    return conn.execute(text("INSERT INTO projects (name, customer_id) VALUES (:p, :c) RETURNING id"),
                        {"p": project, "c": cid}).scalar()


def create_job(job_number, project, customer, description, priority, due_date, created_by) -> int:
    """Raises ValueError for a project/customer mismatch, IntegrityError for a duplicate job number."""
    with db.get_engine().begin() as conn:
        pid = resolve_project(conn, project, customer)
        return conn.execute(text(
            "INSERT INTO jobs (job_number, project_id, description, priority, due_date, created_by) "
            "VALUES (:n, :pr, :d, :p, :due, :by) RETURNING id"),
            dict(n=job_number, pr=pid, d=description or None,
                 p=priority, due=due_date, by=created_by)).scalar()


def update_job(job_id, job_number, project, customer, description, priority, due_date) -> None:
    with db.get_engine().begin() as conn:
        pid = resolve_project(conn, project, customer)
        conn.execute(text(
            "UPDATE jobs SET job_number=:n, project_id=:pr, description=:d, priority=:p, due_date=:due "
            "WHERE id=:j"), dict(n=job_number, pr=pid, d=description or None, p=priority,
                                 due=due_date, j=job_id))


# True while a prerequisite of the task (alias `tasks`) is not completed.
_WAITING = ("EXISTS (SELECT 1 FROM task_prerequisites p JOIN tasks pt ON pt.id = p.prerequisite_id "
            "WHERE p.task_id = tasks.id AND pt.status <> 'completed')")


_DEPENDENTS = """WITH RECURSIVE dep(id) AS (
        SELECT task_id FROM task_prerequisites WHERE prerequisite_id = :t
        UNION SELECT p.task_id FROM task_prerequisites p JOIN dep ON p.prerequisite_id = dep.id)"""


_between_check_and_write = None            # tests set a function here to hold a transaction between its loop check and its write


def _set_prerequisites(conn, task_id: int, prereq_ids) -> None:
    """Replace a task's prerequisites. Any other task of the same job can be chosen, whatever order they were added in (a task added later can come
    first); a choice that would make a loop (A waits for B and B, directly or through others, waits for A) is refused with a ValueError.
    The job is locked while checking, so two people cannot each add one half of a loop at the same moment."""
    job_id = conn.execute(text("SELECT job_id FROM tasks WHERE id = :t"), {"t": task_id}).scalar()
    conn.execute(text("SELECT id FROM jobs WHERE id = :j FOR UPDATE"), {"j": job_id})
    ids = sorted({int(i) for i in (prereq_ids or [])} - {int(task_id)})
    ids = [r[0] for r in conn.execute(text("SELECT id FROM tasks WHERE id = ANY(:ids) AND job_id = :j ORDER BY id"), {"ids": ids, "j": job_id})]
    if ids:
        loop = conn.execute(text(_DEPENDENTS + " SELECT t.name FROM tasks t WHERE t.id = ANY(:ids) AND t.id IN (SELECT id FROM dep) ORDER BY t.sequence"),
                            {"t": task_id, "ids": ids}).scalars().all()
        if loop:
            raise ValueError("That would make a loop: " + ", ".join(loop) + (" already waits" if len(loop) == 1 else " already wait") + " for this task, "
                             "so this task cannot wait for " + ("it." if len(loop) == 1 else "them."))
    if _between_check_and_write:
        _between_check_and_write()
    conn.execute(text("DELETE FROM task_prerequisites WHERE task_id = :t"), {"t": task_id})
    for i in ids:
        conn.execute(text("INSERT INTO task_prerequisites (task_id, prerequisite_id) VALUES (:t, :p)"), {"t": task_id, "p": i})


def possible_prerequisites(task_id: int):
    """The tasks of the same job this task may wait for: every other task except those that already wait for it, directly or through others."""
    return db.df(_DEPENDENTS + """ SELECT o.id, o.sequence, o.name FROM tasks me JOIN tasks o ON o.job_id = me.job_id
                                   WHERE me.id = :t AND o.id <> me.id AND o.id NOT IN (SELECT id FROM dep) ORDER BY o.sequence""", t=int(task_id))


def waiting_on(task_id: int) -> list[str]:
    """Names of the unfinished prerequisites that stop this task from starting."""
    d = db.df("""SELECT pt.name FROM task_prerequisites p JOIN tasks pt ON pt.id = p.prerequisite_id
                 WHERE p.task_id = :t AND pt.status <> 'completed' ORDER BY pt.sequence""", t=task_id)
    return d["name"].tolist()


def add_task(job_id, name, description, department_id, start_date, due_date,
             est_hours, employee_ids, materials, prereq_ids=(), station_id=None, scope_id=None, inputs=None, outputs=None, step=None) -> int:
    """materials: list of (material_id, qty_required). prereq_ids: tasks of this job that must be completed first.
    inputs / outputs: {item id: qty} of the scope's parts and assemblies the task uses / makes (ValueError when a rule of items.py is broken).
    step: the manufacturing step (a letter, see steps.py) of the task; the label made at the task prints it."""
    with db.get_engine().begin() as conn:
        return add_task_in(conn, job_id, name, description, department_id, start_date, due_date, est_hours, employee_ids, materials,
                           prereq_ids, station_id, scope_id, inputs, outputs, step)


def add_task_in(conn, job_id, name, description, department_id, start_date, due_date,
                est_hours, employee_ids, materials, prereq_ids=(), station_id=None, scope_id=None, inputs=None, outputs=None, step=None) -> int:
    """add_task inside the caller's transaction (several tasks that are all created or none)."""
    step = _check_step(conn, step)
    task_id = conn.execute(text("""
        INSERT INTO tasks (job_id, sequence, name, description, department_id,
                           start_date, due_date, estimated_hours, station_id, scope_id, step)
        VALUES (:j, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM tasks WHERE job_id = :j),
                :n, :d, :dep, :s, :due, :h, :st, :sc, :step) RETURNING id"""),
        dict(st=station_id, sc=scope_id, j=job_id, n=name, d=description or None, dep=department_id,
             s=start_date, due=due_date, h=est_hours or None, step=step)).scalar()
    for eid in employee_ids:
        conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})
    for mid, qty in materials:
        conn.execute(text("INSERT INTO task_materials (task_id, material_id, qty_required) "
                          "VALUES (:t, :m, :q) ON CONFLICT (task_id, material_id, (COALESCE(added_by, 0))) "
                          "DO UPDATE SET qty_required = EXCLUDED.qty_required"),
                     {"t": task_id, "m": mid, "q": qty})
    _set_prerequisites(conn, task_id, prereq_ids)
    if inputs or outputs:
        items.set_task_items(conn, task_id, inputs or {}, outputs or {})
    refresh_job_status(conn, job_id)
    return task_id


def _check_step(conn, step) -> str | None:
    """A task's step: None, or the letter of a step that exists (a switched-off step is refused for a task that does not have it already)."""
    step = (str(step).strip().upper() if step else None) or None
    if step is not None and not conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l"), {"l": step}).scalar():
        raise ValueError(f"There is no step {step}.")
    return step


_KEEP = object()


def set_assignments(task_id: int, employee_ids: list[int]) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM task_assignments WHERE task_id = :t"), {"t": task_id})
        for eid in employee_ids:
            conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})


def scope_number_taken(job_id: int, number: str, scope_id: int | None = None) -> bool:
    """A scope number is unique within its job (not case-sensitive); scope_id is the scope being edited, which may keep its own number."""
    return bool(db.scalar("SELECT EXISTS (SELECT 1 FROM scopes WHERE job_id = :j AND lower(number) = lower(:n) AND id IS DISTINCT FROM :s)",
                          j=job_id, n=number.strip(), s=scope_id))


def add_scope(job_id: int, number: str, title: str, description: str = "") -> int:
    """Raises IntegrityError when the job already has a scope with this number."""
    return db.scalar("INSERT INTO scopes (job_id, sequence, number, title, description) "
                     "VALUES (:j, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM scopes WHERE job_id = :j), :num, :t, :d) RETURNING id",
                     j=job_id, num=number.strip(), t=title.strip(), d=description or None)


def update_scope(scope_id: int, number: str, title: str, description: str = "") -> None:
    db.run("UPDATE scopes SET number = :num, title = :t, description = :d WHERE id = :s",
           num=number.strip(), t=title.strip(), d=description or None, s=scope_id)


@permissions.guard("scope.delete")
def delete_scope(scope_id: int) -> None:
    """The tasks of the scope are kept: they go back directly under the job. Its parts and recipes are deleted, and the tasks lose
    their lines of what they made and used."""
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM task_items WHERE item_id IN (SELECT id FROM scope_items WHERE scope_id = :s)"), {"s": scope_id})
        conn.execute(text("DELETE FROM scopes WHERE id = :s"), {"s": scope_id})


@permissions.guard("task.delete")
def delete_task(task_id: int, by: int | None = None, parts: str = "keep", labels: str = "keep", reason: str = "") -> None:
    """Delete a task. The material it used, or took from a lot, goes back into stock (and the ledger says so).
    parts: 'keep' leaves the pieces it counted in stock (they stay, no longer tied to a task); 'take_back' cancels every count of the task first.
    labels: 'keep' leaves its skid labels valid; 'void' marks them voided (they stay in the list). reason is kept with the voided labels."""
    if parts not in ("keep", "take_back") or labels not in ("keep", "void"):
        raise ValueError("Choose to keep or take back the parts, and to keep or void the labels.")
    reason = " ".join((reason or "").split())[:300]
    with db.get_engine().begin() as conn:
        info = conn.execute(text("SELECT t.name, t.status, j.job_number FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = :t FOR UPDATE OF t"),
                            {"t": task_id}).first()
        restored = _restore_task_stock(conn, [task_id], "Task deleted", by) if info else 0
        taken = items.take_back_task(conn, task_id, by, "Task deleted: counts taken back" + (f" ({reason})" if reason else "")) if info and parts == "take_back" else []
        voided = [r[0] for r in conn.execute(text("UPDATE skids SET voided_at = now(), voided_by = :b, void_reason = :r WHERE task_id = :t AND voided_at IS NULL "
                                                  "RETURNING code"), {"t": task_id, "b": by, "r": reason or None})] if info and labels == "void" else []
        job_id = conn.execute(text("DELETE FROM tasks WHERE id = :t RETURNING job_id"),
                              {"t": task_id}).scalar()
        if job_id:
            refresh_job_status(conn, job_id)
            audit.record("task.delete", "task", task_id, {"task": info[0], "serial": util.task_code(task_id), "job": info[2], "status": info[1],
                                                          "materials_returned_to_stock": restored, "parts": "taken back" if parts == "take_back" else "kept",
                                                          "counts_taken_back": len(taken), "labels": "voided" if labels == "void" else "kept",
                                                          "labels_voided": sorted(voided), "reason": reason or None}, conn=conn)


@permissions.guard("job.delete")
def delete_job(job_id: int, by: int | None = None) -> None:
    """Delete a job with its tasks and scopes. Material used by its finished tasks goes back into stock."""
    with db.get_engine().begin() as conn:
        info = conn.execute(text("SELECT j.job_number, p.name FROM jobs j LEFT JOIN projects p ON p.id = j.project_id WHERE j.id = :j"),
                            {"j": job_id}).first()
        if info is None:
            return
        every = [r[0] for r in conn.execute(text("SELECT id FROM tasks WHERE job_id = :j"), {"j": job_id})]
        restored = _restore_task_stock(conn, every, "Job deleted", by) if every else 0
        conn.execute(text("DELETE FROM jobs WHERE id = :j"), {"j": job_id})
        audit.record("job.delete", "job", job_id, {"job_number": info[0], "project": info[1], "materials_returned_to_stock": restored}, conn=conn)


@permissions.guard("job.reopen")
def reopen_job(job_id: int) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'pending' WHERE id = :j"), {"j": job_id})
        refresh_job_status(conn, job_id)
        audit.record("job.reopen", "job", job_id, conn=conn)


def reopen_preview(task_id: int) -> dict:
    """What reopening a task would touch besides the task itself, for the question put to the administrator: the parts it counted (what it made,
    scrapped and used, the stock of each now and if the counts were taken back) and the live skid labels made from it."""
    parts = db.df_fresh("""
        SELECT i.id AS item_id, i.part_number || '-' || sc.number || '-' || j.job_number AS code,
               COALESCE(SUM(m.qty) FILTER (WHERE m.kind IN ('made', 'step')), 0)::int AS made, COALESCE(SUM(m.qty) FILTER (WHERE m.kind = 'made'), 0)::int AS made_final,
               COALESCE(SUM(m.qty) FILTER (WHERE m.kind = 'scrap'), 0)::int AS scrap,
               COALESCE(SUM(m.qty) FILTER (WHERE m.kind = 'used'), 0)::int AS used,
               (SELECT COALESCE(SUM(x.qty) FILTER (WHERE x.kind = 'made'), 0) - COALESCE(SUM(x.qty) FILTER (WHERE x.kind = 'used'), 0)
                FROM item_movements x WHERE x.item_id = i.id)::int AS stock
        FROM item_movements m JOIN scope_items i ON i.id = m.item_id JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id
        WHERE m.task_id = :t GROUP BY i.id, i.part_number, sc.number, j.job_number
        HAVING SUM(m.qty) FILTER (WHERE m.kind IN ('made', 'step')) <> 0 OR SUM(m.qty) FILTER (WHERE m.kind = 'scrap') <> 0 OR SUM(m.qty) FILTER (WHERE m.kind = 'used') <> 0
        ORDER BY i.part_number""", t=task_id)
    parts["stock_after"] = parts["stock"] - parts["made_final"] + parts["used"]                  # without what this task made (pieces still on their route are not in stock), and with what it used put back
    skids = db.df_fresh("SELECT id, code, part_numbers FROM skids WHERE task_id = :t AND voided_at IS NULL ORDER BY id", t=task_id)
    return {"parts": parts, "skids": skids}


@permissions.guard("task.reopen")
def reopen_task(task_id: int, by: int | None = None, parts: str = "keep", labels: str = "keep", reason: str = "") -> bool:
    """Undo 'Mark as done' (administrators): the task goes back to Paused with its time kept, and the material it used goes back into stock.
    parts: 'keep' leaves the pieces it counted in stock (it continues from those counts); 'take_back' cancels every count of the task (stock goes
    back to what it was before it). labels: 'keep' leaves its skid labels valid; 'void' marks them voided (they stay in the list). reason is kept
    with the voided labels and in the audit log. Returns False if the task was not finished."""
    if parts not in ("keep", "take_back") or labels not in ("keep", "void"):
        raise ValueError("Choose to keep or take back the parts, and to keep or void the labels.")
    reason = " ".join((reason or "").split())[:300]
    with db.get_engine().begin() as conn:
        row = conn.execute(text("""
            UPDATE tasks SET status = 'paused', completed_at = NULL, completed_by = NULL, run_started_at = NULL
            WHERE id = :t AND status = 'completed' RETURNING job_id, name"""), {"t": task_id}).first()
        if row is None:
            return False
        restored = _restore_task_stock(conn, [task_id], "Task reopened", by)
        taken = items.take_back_task(conn, task_id, by, "Task reopened: counts taken back" + (f" ({reason})" if reason else "")) if parts == "take_back" else []
        voided = [r[0] for r in conn.execute(text("UPDATE skids SET voided_at = now(), voided_by = :b, void_reason = :r WHERE task_id = :t AND voided_at IS NULL "
                                                  "RETURNING code"), {"t": task_id, "b": by, "r": reason or None})] if labels == "void" else []
        refresh_job_status(conn, row[0])
        audit.record("task.reopen", "task", task_id, {"task": row[1], "materials_returned_to_stock": restored,
                                                      "parts": "taken back" if parts == "take_back" else "kept", "counts_taken_back": len(taken),
                                                      "labels": "voided" if labels == "void" else "kept", "labels_voided": sorted(voided), "reason": reason or None}, conn=conn)
    return True


# Adds the time since the clock started to worked_seconds and stops the clock.
_STOP_CLOCK = ("worked_seconds = worked_seconds + CASE WHEN run_started_at IS NOT NULL "
               "THEN ROUND(EXTRACT(EPOCH FROM now() - run_started_at))::int ELSE 0 END")


# ---- per-person time: a task runs exactly while somebody is on its clock (an open row of time_entries), and a person is on one task at a time ----
def _close_entries(conn, *, task_id: int | None = None, employee_id: int | None = None) -> list[int]:
    """Take people off the clock: every open entry of a task, or of a person. Returns the tasks that lost somebody."""
    assert task_id is not None or employee_id is not None
    rows = conn.execute(text("UPDATE time_entries SET ended_at = now() WHERE ended_at IS NULL "
                             "AND (CAST(:t AS int) IS NULL OR task_id = :t) AND (CAST(:e AS int) IS NULL OR employee_id = :e) RETURNING task_id"),
                        {"t": task_id, "e": employee_id}).all()
    return sorted({r[0] for r in rows})


def _pause_if_idle(conn, task_id: int) -> str | None:
    """A task with nobody left on its clock stops: paused, clock stopped. Returns its name if it was paused."""
    if conn.execute(text("SELECT 1 FROM time_entries WHERE task_id = :t AND ended_at IS NULL LIMIT 1"), {"t": task_id}).scalar():
        return None
    row = conn.execute(text(f"UPDATE tasks SET {_STOP_CLOCK}, run_started_at = NULL, status = 'paused' "
                            "WHERE id = :t AND status = 'in_progress' RETURNING job_id, name"), {"t": task_id}).first()
    if row is None:
        return None
    refresh_job_status(conn, row[0])
    return row[1]


def _put_on_clock(conn, task_id: int, employee_id: int | None) -> list[str]:
    """Put a person (None: an unnamed person) on a task's clock. Their entry on another task ends there (and that task is paused if they were the
    only one). Returns the names of the tasks they were taken off."""
    if employee_id is None:
        conn.execute(text("INSERT INTO time_entries (task_id, employee_id) SELECT :t, NULL "
                          "WHERE NOT EXISTS (SELECT 1 FROM time_entries WHERE task_id = :t AND employee_id IS NULL AND ended_at IS NULL)"), {"t": task_id})
        return []
    if conn.execute(text("SELECT 1 FROM time_entries WHERE task_id = :t AND employee_id = :e AND ended_at IS NULL"), {"t": task_id, "e": employee_id}).scalar():
        return []
    left = [t for t in _close_entries(conn, employee_id=employee_id) if t != task_id]
    names = [conn.execute(text("SELECT name FROM tasks WHERE id = :t"), {"t": t}).scalar() for t in left]
    for t in left:
        _pause_if_idle(conn, t)
    conn.execute(text("INSERT INTO time_entries (task_id, employee_id) VALUES (:t, :e)"), {"t": task_id, "e": employee_id})
    return names


def clock_in(task_id: int, employee_id: int) -> dict:
    """A person starts the work on a task, or joins it if somebody else already started it (only people assigned to it can join).
    Returns {"result": "started" | "joined" | "waiting" | "refused", "left": [names of the tasks they were taken off]}."""
    status = db.scalar("SELECT status FROM tasks WHERE id = :t", t=task_id)
    if status == "in_progress":
        with db.get_engine().begin() as conn:
            if not conn.execute(text("SELECT 1 FROM task_assignments WHERE task_id = :t AND employee_id = :e"), {"t": task_id, "e": employee_id}).scalar():
                return {"result": "refused", "left": []}
            return {"result": "joined", "left": _put_on_clock(conn, task_id, employee_id)}
    if status in (None, "completed"):
        return {"result": "refused", "left": []}
    left: list[str] = []
    ok = set_task_status(task_id, "in_progress", by=employee_id, _left=left)
    return {"result": "started" if ok else ("waiting" if waiting_on(task_id) else "refused"), "left": left}


def clock_out(task_id: int, employee_id: int) -> bool:
    """A person stops their own time on a task. The task is paused if they were the last one on its clock. False if they were not on it."""
    with db.get_engine().begin() as conn:
        if not _close_entries(conn, task_id=task_id, employee_id=employee_id):
            return False
        _pause_if_idle(conn, task_id)
    return True


def stop_work_of(employee_id: int) -> None:
    """A person leaves (switched off or deleted): take them off every clock, and pause the tasks that had nobody else."""
    with db.get_engine().begin() as conn:
        for t in _close_entries(conn, employee_id=employee_id):
            _pause_if_idle(conn, t)


def on_the_clock(task_ids) -> dict[int, list[str]]:
    """{task id: names of the people on its clock right now} (an unnamed person shows as 'Someone')."""
    d = db.df_fresh("SELECT e.task_id, COALESCE(p.full_name, 'Someone') AS who FROM time_entries e LEFT JOIN employees p ON p.id = e.employee_id "
                    "WHERE e.ended_at IS NULL AND e.task_id = ANY(:ids) ORDER BY e.started_at", ids=[int(i) for i in task_ids])
    out: dict[int, list[str]] = {}
    for r in d.itertuples():
        out.setdefault(int(r.task_id), []).append(r.who)
    return out


def set_task_status(task_id: int, status: str, by: int | None = None, crew: bool = False, _left: list | None = None) -> bool:
    """Start / resume (in_progress), pause, or flag as blocked. The clock runs only while in_progress.
    Starting is refused (returns False) while a prerequisite task is unfinished. Starting puts `by` on the task's clock (or, with crew=True or no `by`,
    everybody assigned to the task; an unnamed person if nobody is); every other status takes everybody off the clock.
    Use complete_task() for completion (handles stock) and reset_task() to cancel."""
    assert status in ("pending", "in_progress", "paused", "blocked")
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text(f"""
            UPDATE tasks SET {_STOP_CLOCK},
                run_started_at = CASE WHEN :s = 'in_progress' THEN now() ELSE NULL END,
                status = :s,
                started_at = CASE WHEN :s = 'in_progress' THEN COALESCE(started_at, now()) ELSE started_at END,
                completed_at = NULL
            WHERE id = :t AND status NOT IN ('completed', :s)
              AND (:s <> 'in_progress' OR NOT {_WAITING}) RETURNING job_id"""),
            {"s": status, "t": task_id}).scalar()
        if job_id:
            if status == "in_progress":
                if by is not None and not crew:
                    people = [by]
                else:
                    people = [r[0] for r in conn.execute(text("SELECT employee_id FROM task_assignments WHERE task_id = :t ORDER BY employee_id"), {"t": task_id})] or [None]
                for p in people:
                    names = _put_on_clock(conn, task_id, p)
                    if _left is not None:
                        _left.extend(names)
            else:
                _close_entries(conn, task_id=task_id)
            if status == "blocked":
                info = conn.execute(text("SELECT t.name, j.job_number, j.id FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = :t"), {"t": task_id}).first()
                notifications.notify(conn, "blocked", f"Blocked: {info[0]} ({info[1] or 'job'})", "A problem was reported on this task. The timer stopped.",
                                     job_id=info[2], task_id=task_id)
            refresh_job_status(conn, job_id)
    return job_id is not None


@permissions.guard("job.cancel")
def cancel_job(job_id: int) -> None:
    """Cancel a job and stop the clocks of its running tasks, so reopening it later does not
    count the time it sat cancelled as worked."""
    with db.get_engine().begin() as conn:
        conn.execute(text(f"""
            UPDATE tasks SET {_STOP_CLOCK}, run_started_at = NULL,
                             status = CASE WHEN status = 'in_progress' THEN 'paused' ELSE status END
            WHERE job_id = :j AND run_started_at IS NOT NULL"""), {"j": job_id})
        conn.execute(text("UPDATE time_entries SET ended_at = now() WHERE ended_at IS NULL AND task_id IN (SELECT id FROM tasks WHERE job_id = :j)"), {"j": job_id})
        conn.execute(text("UPDATE jobs SET status = 'cancelled' WHERE id = :j"), {"j": job_id})
        audit.record("job.cancel", "job", job_id, conn=conn)


def reset_task(task_id: int) -> None:
    """Cancel the work done so far: back to 'not started' with the clock at zero."""
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("""
            UPDATE tasks SET status = 'pending', worked_seconds = 0, legacy_seconds = 0, run_started_at = NULL,
                             started_at = NULL, completed_at = NULL
            WHERE id = :t AND status <> 'completed' RETURNING job_id"""), {"t": task_id}).scalar()
        if job_id:
            conn.execute(text("DELETE FROM time_entries WHERE task_id = :t"), {"t": task_id})
            _restore_task_stock(conn, [task_id], "Task cancelled and reset", None)          # what it took from lots goes back
            refresh_job_status(conn, job_id)


def add_task_material(task_id: int, material_id: int, qty: float, employee_id: int) -> bool:
    """An operator records a material they are using that was not planned. It is stored as their own
    row, separate from the planned quantity, so they can undo it. Returns False if it was refused
    (not assigned to the task, task already done, inactive material or a quantity of zero)."""
    if not qty or qty <= 0:
        return False
    with db.get_engine().begin() as conn:
        ok = conn.execute(text("""
            SELECT 1 FROM tasks t
            WHERE t.id = :t AND t.status <> 'completed'
              AND EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :e)
              AND EXISTS (SELECT 1 FROM raw_materials m WHERE m.id = :m AND m.active)"""),
            {"t": task_id, "m": material_id, "e": employee_id}).scalar()
        if not ok:
            return False
        conn.execute(text("""
            INSERT INTO task_materials (task_id, material_id, qty_required, added_by)
            VALUES (:t, :m, :q, :e)
            ON CONFLICT (task_id, material_id, (COALESCE(added_by, 0)))
            DO UPDATE SET qty_required = task_materials.qty_required + EXCLUDED.qty_required"""),
            {"t": task_id, "m": material_id, "q": qty, "e": employee_id})
    return True


def remove_task_material(task_id: int, task_material_id: int, employee_id: int) -> None:
    """Operators can only remove materials they added themselves, before the task is finished."""
    db.run("""DELETE FROM task_materials tm USING tasks t
              WHERE tm.id = :i AND tm.task_id = :t AND t.id = tm.task_id
                AND tm.added_by = :e AND t.status <> 'completed'""",
           i=task_material_id, t=task_id, e=employee_id)


def task_rows(where: str = "TRUE", **params):
    """Tasks with job, department, who is on them and how long they have run.
    `where` is trusted SQL written in code (never user input); values go in params."""
    return db.df(f"""
        SELECT t.id, t.name AS task, t.status, t.due_date, t.estimated_hours, t.sequence,
               j.id AS job_id, j.job_number, p.name AS job, j.priority,
               d.id AS department_id, d.name AS department,
               (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8
                   AS elapsed_seconds,
               (t.run_started_at IS NOT NULL) AS running,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id),
                        '{{}}') AS assignee_ids,
               COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name)
                         FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                         WHERE a.task_id = t.id), '') AS people
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
        LEFT JOIN projects p ON p.id = j.project_id
        WHERE j.status <> 'cancelled' AND ({where})
        ORDER BY CASE t.status WHEN 'in_progress' THEN 0 WHEN 'paused' THEN 1 WHEN 'blocked' THEN 2
                               WHEN 'pending' THEN 3 ELSE 4 END,
                 t.due_date NULLS LAST, j.id, t.sequence""", **params)


def claim_task(task_id: int, employee_id: int) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e) ON CONFLICT DO NOTHING"),
                     {"t": task_id, "e": employee_id})


def complete_task(task_id: int, usage: dict[int, float], by: int | None = None, item_final: dict[int, int] | None = None,
                  extra_outputs: dict[int, int] | None = None) -> Completion | None:
    """Mark done (by = the employee who finished it), record qty_used per task_materials.id and take it out of stock through the ledger.
    Stock may go below zero: the materials that did are listed in Completion.short so the person can be told. Returns None if the task
    was already completed (or still waits for a prerequisite).
    item_final: {item id: confirmed quantity} of the parts the task made (made) and used (used); the counts are made equal to it (only the difference is
    written). Completion.item_short lists parts that now show more used than were made.
    extra_outputs: {item id: quantity} of parts the task made although it was not set to make them (the finish box lets the person say so when the task has no
    "makes" line): they are added to what the task makes and counted as made in the same step; a rule that is broken refuses the whole finish (ValueError)."""
    short, item_short = [], []
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("""
            UPDATE tasks SET status = 'completed', completed_at = now(),
                             started_at = COALESCE(started_at, now()),
                             worked_seconds = worked_seconds + CASE WHEN run_started_at IS NOT NULL
                                 THEN ROUND(EXTRACT(EPOCH FROM now() - run_started_at))::int ELSE 0 END,
                             run_started_at = NULL, completed_by = :by
            WHERE id = :t AND status <> 'completed' AND (started_at IS NOT NULL OR NOT """ + _WAITING + """) RETURNING job_id"""), {"t": task_id, "by": by}).scalar()
        if job_id is None:
            return None
        _close_entries(conn, task_id=task_id)
        used = {}                                                       # material -> the quantity confirmed as used (all its rows of this task)
        for tm_id, qty in usage.items():
            mid = conn.execute(text(
                "UPDATE task_materials SET qty_used = :q WHERE id = :i AND task_id = :t "
                "RETURNING material_id"), {"q": qty, "i": tm_id, "t": task_id}).scalar()
            if mid is not None:
                used[mid] = used.get(mid, 0.0) + float(qty)
        for mid, total in used.items():
            # what was taken from lots when their labels were scanned is already out of stock: only the difference moves now
            delta = round(total - _drawn(conn, task_id, mid), 3)
            if delta > 0:
                now_qty = move_stock(conn, mid, -delta, "task_use", task_id=task_id, note="Task finished", by=by)
                if now_qty < 0:
                    name = conn.execute(text("SELECT name || ' (' || unit || ')' FROM raw_materials WHERE id = :m"), {"m": mid}).scalar()
                    short.append((name, now_qty))
            elif delta < 0:
                _put_back_to_lots(conn, task_id, mid, -delta, by, "task_use", "Task finished: used less than was taken from the lots")
        extra = {int(i): int(q) for i, q in (extra_outputs or {}).items() if int(q) > 0}
        if extra:
            item_final = (item_final or {}) | items.add_task_outputs(conn, task_id, extra)
        if item_final:
            item_short = items.finish_counts(conn, task_id, item_final, by)
        refresh_job_status(conn, job_id)
    return Completion(short=short, item_short=item_short)


from merp.lots import (  # noqa: F401  (moved to merp/lots.py: still reachable as services.<name>)
    LOT_LEFT_SQL, normalize_code, unlabelled_stock, receive_lot,
    lots_for_material, lot_info, _drawn, _put_back_to_lots,
    draw_from_lot, put_back_to_lot, lot_draws, drawn_by_material,
)


def finish_defaults(rows, drawn: dict) -> tuple[dict, dict]:
    """For the 'Finish task' form. rows: (task_materials.id, material_id, qty_required) of one task; drawn: material_id -> taken from lots so far.
    Returns (the quantity to start each box at, the part of each box that the lots already cover). A material that was taken from lots starts at what
    was taken (its first row; further rows of the same material at nothing); one that was not starts at the planned quantity, as before."""
    start, covered, seen = {}, {}, set()
    for tm_id, mid, qty in rows:
        d = float(drawn.get(mid, 0.0))
        if d > 0:
            first = mid not in seen
            start[tm_id], covered[tm_id] = (d if first else 0.0), (d if first else 0.0)
        else:
            start[tm_id], covered[tm_id] = float(qty), 0.0
        seen.add(mid)
    return start, covered


@permissions.guard("setup.people")
def import_employees(rows: list[tuple[str, str]]) -> tuple[int, list[str]]:
    """rows: (employee_no, full_name). Username = employee number, role = operator.
    Existing employee numbers / usernames are skipped. Imported accounts get a random
    password nobody knows; an admin sets a real one via Employees -> Edit."""
    import secrets
    from . import auth
    added, skipped = 0, []
    with db.get_engine().begin() as conn:
        for no, name in rows:
            exists = conn.execute(text(
                "SELECT 1 FROM employees WHERE employee_no = :n OR username = :n"), {"n": no}).scalar()
            if exists:
                skipped.append(f"{no} {name}")
                continue
            conn.execute(text(
                "INSERT INTO employees (full_name, username, employee_no, password_hash, role) "
                "VALUES (:f, :n, :n, :p, 'operator')"),
                {"f": name, "n": no, "p": auth.hash_password(secrets.token_urlsafe(16))})
            added += 1
        audit.record("employee.import", "account", None, {"added": added, "skipped": len(skipped)}, conn=conn)
    return added, skipped


def update_task(task_id: int, name: str, description: str, department_id: int, start_date, due_date,
                est_hours, materials: list[tuple[int, float]], prereq_ids=None, station_id=None, scope_id=None, inputs=None, outputs=None, step=_KEEP) -> bool:
    """Edit a task that is not finished yet. Replaces the *planned* materials; anything an operator
    added is left alone. Returns False if the task is already completed.
    inputs / outputs replace what the task uses / makes (None for both: unchanged, unless the task moves to another scope, which empties them).
    step: the task's manufacturing step (unchanged when left out); it cannot change once pieces are counted on the task."""
    with db.get_engine().begin() as conn:
        old_scope, old_step = conn.execute(text("SELECT scope_id, step FROM tasks WHERE id = :t"), {"t": task_id}).first() or (None, None)
        new_step = old_step if step is _KEEP else _check_step(conn, step)
        if new_step != old_step and conn.execute(text("SELECT EXISTS (SELECT 1 FROM item_movements WHERE task_id = :t)"), {"t": task_id}).scalar():
            raise ValueError("Pieces have been counted on this task, so its step cannot change.")
        if old_scope != scope_id and conn.execute(text("SELECT EXISTS (SELECT 1 FROM item_movements WHERE task_id = :t)"), {"t": task_id}).scalar():
            raise ValueError("Pieces have been counted on this task, so it cannot move to another scope.")
        job_id = conn.execute(text("""
            UPDATE tasks SET name = :n, description = :d, department_id = :dep, start_date = :s,
                             due_date = :due, estimated_hours = :h, station_id = :st, scope_id = :sc, step = :step
            WHERE id = :t AND status <> 'completed' RETURNING job_id"""),
            dict(n=name, d=description or None, dep=department_id, s=start_date, due=due_date,
                 h=est_hours or None, t=task_id, st=station_id, sc=scope_id, step=new_step)).scalar()
        if job_id is None:
            return False
        conn.execute(text("DELETE FROM task_materials WHERE task_id = :t AND added_by IS NULL"), {"t": task_id})
        for mid, qty in materials:
            conn.execute(text("INSERT INTO task_materials (task_id, material_id, qty_required) "
                              "VALUES (:t, :m, :q) ON CONFLICT (task_id, material_id, (COALESCE(added_by, 0))) "
                              "DO UPDATE SET qty_required = EXCLUDED.qty_required"),
                         {"t": task_id, "m": mid, "q": qty})
        if prereq_ids is not None:
            _set_prerequisites(conn, task_id, prereq_ids)
        if inputs is not None or outputs is not None:
            items.set_task_items(conn, task_id, inputs or {}, outputs or {})
        elif old_scope != scope_id:
            conn.execute(text("DELETE FROM task_items WHERE task_id = :t"), {"t": task_id})       # they belonged to the old scope
    return True


# ---- barcode labels: the skids made from a finished task ----
def label_info(task_id: int) -> dict | None:
    """What goes on the label of a task by default: job number, project, scope (if any), task, department, who finished it and when."""
    r = db.df("""
        SELECT t.id AS task_id, 'TK' || lpad(t.id::text, 6, '0') AS task_code, t.step, j.id AS job_id, j.job_number, p.name AS project, c.name AS customer, t.name AS task,
               d.name AS department, e.full_name AS finished_by, t.completed_at, sc.number || ' · ' || sc.title AS scope, sc.number AS scope_number
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
        LEFT JOIN scopes sc ON sc.id = t.scope_id
        LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
        LEFT JOIN employees e ON e.id = t.completed_by
        WHERE t.id = :t""", t=task_id)
    if r.empty:
        return None
    info = {k: util.nn(v) for k, v in r.iloc[0].to_dict().items()}
    tio = items.task_items_df([task_id])                  # the label starts from what the task makes
    made = items.counts_df([task_id]).set_index("item_id")["made"].to_dict()
    info["parts"] = "\n".join(f"{x.code} x{int(made.get(x.item_id) or x.qty)}" for x in tio[tio["role"] == "output"].itertuples())      # what was counted, else the plan; the full code says which scope of which job
    return info


def skids_for_task(task_id: int) -> list[dict]:
    r = db.df("SELECT id, code, part_numbers, step FROM skids WHERE task_id = :t AND voided_at IS NULL ORDER BY id", t=task_id)          # (a voided label is not printed again)
    return r.to_dict("records")


def save_skid(task_id: int, job_id: int, part_numbers: str, by: int, skid_id: int | None = None, step: str | None = None) -> dict:
    """The skid a label is for: a new one (gets its code, SK000123) or an existing one whose part numbers are updated (a reprint). The lines that name
    a part of the job with a quantity are linked to that part, so voiding the label can take them back. The result also says which lines could not be
    linked ('unlinked') and which parts the task's labels now carry more of than it counted ('over'). step: the letter printed on the label
    (the task's step, unless another one is given)."""
    with db.get_engine().begin() as conn:                                    # (db.df only reads: it would not keep the new row)
        if skid_id is not None:
            step = _check_step(conn, step)
            row = conn.execute(text("UPDATE skids SET part_numbers = :p, step = COALESCE(:s, step) WHERE id = :i AND voided_at IS NULL RETURNING id, code"),
                               {"p": part_numbers, "i": skid_id, "s": step}).mappings().first()
            if row is None:
                raise ValueError("This label was voided and cannot be printed again.")
        else:
            row = conn.execute(text("""
                WITH n AS (SELECT nextval(pg_get_serial_sequence('skids', 'id')) AS id)
                INSERT INTO skids (id, code, job_id, task_id, part_numbers, created_by, step)
                SELECT id, 'SK' || lpad(id::text, 6, '0'), :j, :t, :p, :u, COALESCE(:s, (SELECT step FROM tasks WHERE id = :t)) FROM n RETURNING id, code"""),
                {"j": job_id, "t": task_id, "p": part_numbers, "u": by, "s": _check_step(conn, step)}).mappings().first()
        _, unlinked = skid.sync(conn, int(row["id"]), task_id, job_id, part_numbers)
        over = skid.over_counted(conn, task_id)
    return dict(row) | {"unlinked": unlinked, "over": over}
