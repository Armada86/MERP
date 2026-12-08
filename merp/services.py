"""Business logic shared by the views."""
from dataclasses import dataclass, field

from sqlalchemy import text

from . import audit, db, notifications, util

TASK_STATUSES = ["pending", "in_progress", "paused", "blocked", "completed"]


# ---- the stock ledger: every change of raw_materials.stock_qty is one row of stock_movements, so stock_qty = the sum of its movements ----
def move_stock(conn, material_id: int, qty: float, kind: str, *, task_id: int | None = None, note: str | None = None,
               by: int | None = None) -> float:
    """Change a material's stock by qty (negative = out) and write it in the ledger, in the caller's transaction. Returns the new stock.
    Stock is allowed to go below zero (the work was done); callers tell the person."""
    qty = float(qty)
    if qty != 0:
        conn.execute(text("INSERT INTO stock_movements (material_id, qty, kind, task_id, note, created_by) "
                          "VALUES (:m, :q, :k, :t, :n, :b)"), {"m": material_id, "q": qty, "k": kind, "t": task_id, "n": note or None, "b": by})
    row = conn.execute(text("UPDATE raw_materials SET stock_qty = stock_qty + :q WHERE id = :m RETURNING stock_qty, reorder_level, name, unit"),
                       {"q": qty, "m": material_id}).first()
    new, reorder = round(float(row[0]), 3), float(row[1])
    old = round(new - qty, 3)
    if qty < 0 and old >= 0 > new:
        notifications.notify(conn, "negative_stock", f"Stock below zero: {row[2]}", f"Now {new:g} {row[3]}. The count is probably out of date: check it.",
                             material_id=material_id)
    elif qty < 0 and old > reorder >= new:
        notifications.notify(conn, "low_stock", f"Low stock: {row[2]}", f"{new:g} {row[3]} left (reorder at {reorder:g}).", material_id=material_id)
    return new


def adjust_stock(material_id: int, delta: float, note: str, by: int | None) -> float:
    """Receive (positive) or issue (negative) stock by hand. A reason or reference is required. Returns the new stock."""
    if not delta:
        raise ValueError("Enter an amount other than zero.")
    if not (note or "").strip():
        raise ValueError("Write the reason or reference (a delivery note, a count, a PO number ...).")
    with db.get_engine().begin() as conn:
        return move_stock(conn, material_id, delta, "receipt" if delta > 0 else "issue", note=note.strip(), by=by)


def create_material(name: str, unit: str, stock: float, reorder: float, type_id, category_id, substrate_id, thickness, length, width,
                    by: int | None = None) -> int:
    with db.get_engine().begin() as conn:
        mid = conn.execute(text(
            "INSERT INTO raw_materials (name, unit, stock_qty, reorder_level, type_id, category_id, substrate_id, thickness, length, width) "
            "VALUES (:n, :u, 0, :r, :t, :c, :s, :th, :ln, :wd) RETURNING id"),
            dict(n=name, u=unit, r=reorder, t=type_id, c=category_id, s=substrate_id, th=thickness, ln=length, wd=width)).scalar()
        if stock:
            move_stock(conn, mid, stock, "opening", note="Opening stock", by=by)
        audit.record("material.add", "material", mid, {"name": name, "unit": unit, "opening_stock": stock}, conn=conn)
    return mid


def stock_mismatches():
    """Materials whose stock_qty is not the sum of their ledger rows (someone changed the number outside the app)."""
    return db.df_fresh("""SELECT m.id, m.name, m.unit, m.stock_qty, COALESCE(SUM(s.qty), 0) AS ledger_qty
                          FROM raw_materials m LEFT JOIN stock_movements s ON s.material_id = m.id
                          GROUP BY m.id HAVING m.stock_qty <> COALESCE(SUM(s.qty), 0) ORDER BY m.name""")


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


def _restore_task_stock(conn, task_ids, note: str, by: int | None) -> int:
    """Put back into stock what finished tasks took out and forget the quantities used. Returns how many materials were restored."""
    n = 0
    rows = conn.execute(text("SELECT id, task_id, material_id, qty_used FROM task_materials WHERE task_id = ANY(:ids) AND qty_used IS NOT NULL "
                             "ORDER BY id FOR UPDATE"), {"ids": list(task_ids)}).all()
    for tm_id, task_id, mid, used in rows:
        if used:
            move_stock(conn, mid, used, "task_reopen", task_id=task_id, note=note, by=by)
            n += 1
        conn.execute(text("UPDATE task_materials SET qty_used = NULL WHERE id = :i"), {"i": tm_id})
    return n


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


def create_job(job_number, project, customer, title, description, priority, due_date, created_by) -> int:
    """Raises ValueError for a project/customer mismatch, IntegrityError for a duplicate job number."""
    with db.get_engine().begin() as conn:
        pid = resolve_project(conn, project, customer)
        return conn.execute(text(
            "INSERT INTO jobs (job_number, project_id, title, description, priority, due_date, created_by) "
            "VALUES (:n, :pr, :t, :d, :p, :due, :by) RETURNING id"),
            dict(n=job_number, pr=pid, t=title, d=description or None,
                 p=priority, due=due_date, by=created_by)).scalar()


def update_job(job_id, job_number, project, customer, title, description, priority, due_date) -> None:
    with db.get_engine().begin() as conn:
        pid = resolve_project(conn, project, customer)
        conn.execute(text(
            "UPDATE jobs SET job_number=:n, project_id=:pr, title=:t, description=:d, priority=:p, due_date=:due "
            "WHERE id=:j"), dict(n=job_number, pr=pid, t=title, d=description or None, p=priority,
                                 due=due_date, j=job_id))


# True while a prerequisite of the task (alias `tasks`) is not completed.
_WAITING = ("EXISTS (SELECT 1 FROM task_prerequisites p JOIN tasks pt ON pt.id = p.prerequisite_id "
            "WHERE p.task_id = tasks.id AND pt.status <> 'completed')")


def _set_prerequisites(conn, task_id: int, prereq_ids) -> None:
    """Replace a task's prerequisites. Only earlier tasks of the same job are accepted, which also rules out loops."""
    conn.execute(text("DELETE FROM task_prerequisites WHERE task_id = :t"), {"t": task_id})
    ids = sorted({int(i) for i in (prereq_ids or [])})
    if ids:
        conn.execute(text("""
            INSERT INTO task_prerequisites (task_id, prerequisite_id)
            SELECT :t, p.id FROM tasks p JOIN tasks me ON me.id = :t
            WHERE p.id = ANY(:ids) AND p.job_id = me.job_id AND p.sequence < me.sequence"""),
            {"t": task_id, "ids": ids})


def waiting_on(task_id: int) -> list[str]:
    """Names of the unfinished prerequisites that stop this task from starting."""
    d = db.df("""SELECT pt.name FROM task_prerequisites p JOIN tasks pt ON pt.id = p.prerequisite_id
                 WHERE p.task_id = :t AND pt.status <> 'completed' ORDER BY pt.sequence""", t=task_id)
    return d["name"].tolist()


def add_task(job_id, name, description, department_id, start_date, due_date,
             est_hours, employee_ids, materials, prereq_ids=(), station_id=None, scope_id=None) -> int:
    """materials: list of (material_id, qty_required). prereq_ids: tasks of this job that must be completed first."""
    with db.get_engine().begin() as conn:
        task_id = conn.execute(text("""
            INSERT INTO tasks (job_id, sequence, name, description, department_id,
                               start_date, due_date, estimated_hours, station_id, scope_id)
            VALUES (:j, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM tasks WHERE job_id = :j),
                    :n, :d, :dep, :s, :due, :h, :st, :sc) RETURNING id"""),
            dict(st=station_id, sc=scope_id, j=job_id, n=name, d=description or None, dep=department_id,
                 s=start_date, due=due_date, h=est_hours or None)).scalar()
        for eid in employee_ids:
            conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})
        for mid, qty in materials:
            conn.execute(text("INSERT INTO task_materials (task_id, material_id, qty_required) "
                              "VALUES (:t, :m, :q) ON CONFLICT (task_id, material_id, (COALESCE(added_by, 0))) "
                              "DO UPDATE SET qty_required = EXCLUDED.qty_required"),
                         {"t": task_id, "m": mid, "q": qty})
        _set_prerequisites(conn, task_id, prereq_ids)
        refresh_job_status(conn, job_id)
    return task_id


def set_assignments(task_id: int, employee_ids: list[int]) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM task_assignments WHERE task_id = :t"), {"t": task_id})
        for eid in employee_ids:
            conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})


def add_scope(job_id: int, name: str, description: str = "") -> int:
    return db.scalar("INSERT INTO scopes (job_id, sequence, name, description) "
                     "VALUES (:j, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM scopes WHERE job_id = :j), :n, :d) RETURNING id",
                     j=job_id, n=name, d=description or None)


def update_scope(scope_id: int, name: str, description: str = "") -> None:
    db.run("UPDATE scopes SET name = :n, description = :d WHERE id = :s", n=name, d=description or None, s=scope_id)


def delete_scope(scope_id: int) -> None:
    """The tasks of the scope are kept: they go back directly under the job."""
    db.run("DELETE FROM scopes WHERE id = :s", s=scope_id)


def delete_task(task_id: int, by: int | None = None) -> None:
    """Delete a task. If it was finished, the material it used goes back into stock (and the ledger says so)."""
    with db.get_engine().begin() as conn:
        info = conn.execute(text("SELECT t.name, t.status, j.job_number FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = :t"),
                            {"t": task_id}).first()
        restored = _restore_task_stock(conn, [task_id], "Task deleted", by) if info and info[1] == "completed" else 0
        job_id = conn.execute(text("DELETE FROM tasks WHERE id = :t RETURNING job_id"),
                              {"t": task_id}).scalar()
        if job_id:
            refresh_job_status(conn, job_id)
            audit.record("task.delete", "task", task_id, {"task": info[0], "job": info[2], "status": info[1], "materials_returned_to_stock": restored}, conn=conn)


def delete_job(job_id: int, by: int | None = None) -> None:
    """Delete a job with its tasks and scopes. Material used by its finished tasks goes back into stock."""
    with db.get_engine().begin() as conn:
        info = conn.execute(text("SELECT job_number, title FROM jobs WHERE id = :j"), {"j": job_id}).first()
        if info is None:
            return
        done = [r[0] for r in conn.execute(text("SELECT id FROM tasks WHERE job_id = :j AND status = 'completed'"), {"j": job_id})]
        restored = _restore_task_stock(conn, done, "Job deleted", by) if done else 0
        conn.execute(text("DELETE FROM jobs WHERE id = :j"), {"j": job_id})
        audit.record("job.delete", "job", job_id, {"job_number": info[0], "title": info[1], "materials_returned_to_stock": restored}, conn=conn)


def reopen_job(job_id: int) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'pending' WHERE id = :j"), {"j": job_id})
        refresh_job_status(conn, job_id)
        audit.record("job.reopen", "job", job_id, conn=conn)


def reopen_task(task_id: int, by: int | None = None) -> bool:
    """Undo 'Mark as done' (administrators): the task goes back to Paused with its time kept, and the material it used goes back into stock.
    Returns False if the task was not finished."""
    with db.get_engine().begin() as conn:
        row = conn.execute(text("""
            UPDATE tasks SET status = 'paused', completed_at = NULL, completed_by = NULL, run_started_at = NULL
            WHERE id = :t AND status = 'completed' RETURNING job_id, name"""), {"t": task_id}).first()
        if row is None:
            return False
        restored = _restore_task_stock(conn, [task_id], "Task reopened", by)
        refresh_job_status(conn, row[0])
        audit.record("task.reopen", "task", task_id, {"task": row[1], "materials_returned_to_stock": restored}, conn=conn)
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
               j.id AS job_id, j.job_number, j.title AS job, j.priority,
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
        WHERE j.status <> 'cancelled' AND ({where})
        ORDER BY CASE t.status WHEN 'in_progress' THEN 0 WHEN 'paused' THEN 1 WHEN 'blocked' THEN 2
                               WHEN 'pending' THEN 3 ELSE 4 END,
                 t.due_date NULLS LAST, j.id, t.sequence""", **params)


def claim_task(task_id: int, employee_id: int) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e) ON CONFLICT DO NOTHING"),
                     {"t": task_id, "e": employee_id})


def complete_task(task_id: int, usage: dict[int, float], by: int | None = None) -> Completion | None:
    """Mark done (by = the employee who finished it), record qty_used per task_materials.id and take it out of stock through the ledger.
    Stock may go below zero: the materials that did are listed in Completion.short so the person can be told. Returns None if the task
    was already completed (or still waits for a prerequisite)."""
    short = []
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
        for tm_id, qty in usage.items():
            mid = conn.execute(text(
                "UPDATE task_materials SET qty_used = :q WHERE id = :i AND task_id = :t "
                "RETURNING material_id"), {"q": qty, "i": tm_id, "t": task_id}).scalar()
            if mid is not None:
                now_qty = move_stock(conn, mid, -float(qty), "task_use", task_id=task_id, note="Task finished", by=by)
                if now_qty < 0:
                    name = conn.execute(text("SELECT name || ' (' || unit || ')' FROM raw_materials WHERE id = :m"), {"m": mid}).scalar()
                    short.append((name, now_qty))
        refresh_job_status(conn, job_id)
    return Completion(short=short)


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


def set_departments(assignments: dict[int, int | None]) -> None:
    """employee_id -> department_id (None clears it)."""
    with db.get_engine().begin() as conn:
        for emp_id, dept_id in assignments.items():
            conn.execute(text("UPDATE employees SET department_id = :d WHERE id = :e"), {"d": dept_id, "e": emp_id})
        audit.record("employee.departments", "account", None, {"changes": {str(k): v for k, v in assignments.items()}}, conn=conn)


def update_task(task_id: int, name: str, description: str, department_id: int, start_date, due_date,
                est_hours, materials: list[tuple[int, float]], prereq_ids=None, station_id=None, scope_id=None) -> bool:
    """Edit a task that is not finished yet. Replaces the *planned* materials; anything an operator
    added is left alone. Returns False if the task is already completed."""
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("""
            UPDATE tasks SET name = :n, description = :d, department_id = :dep, start_date = :s,
                             due_date = :due, estimated_hours = :h, station_id = :st, scope_id = :sc
            WHERE id = :t AND status <> 'completed' RETURNING job_id"""),
            dict(n=name, d=description or None, dep=department_id, s=start_date, due=due_date,
                 h=est_hours or None, t=task_id, st=station_id, sc=scope_id)).scalar()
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
    return True


# ---- barcode labels: the skids made from a finished task ----
def label_info(task_id: int) -> dict | None:
    """What goes on the label of a task by default: job number, project, title, scope (if any), task, department, who finished it and when."""
    r = db.df("""
        SELECT t.id AS task_id, j.id AS job_id, j.job_number, j.title, p.name AS project, c.name AS customer, t.name AS task,
               d.name AS department, e.full_name AS finished_by, t.completed_at, sc.name AS scope
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
        LEFT JOIN scopes sc ON sc.id = t.scope_id
        LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
        LEFT JOIN employees e ON e.id = t.completed_by
        WHERE t.id = :t""", t=task_id)
    return None if r.empty else {k: util.nn(v) for k, v in r.iloc[0].to_dict().items()}


def skids_for_task(task_id: int) -> list[dict]:
    r = db.df("SELECT id, code, part_numbers FROM skids WHERE task_id = :t ORDER BY id", t=task_id)
    return r.to_dict("records")


def save_skid(task_id: int, job_id: int, part_numbers: str, by: int, skid_id: int | None = None) -> dict:
    """The skid a label is for: a new one (gets its code, SK000123) or an existing one whose part numbers are updated (a reprint)."""
    if skid_id is not None:
        db.run("UPDATE skids SET part_numbers = :p WHERE id = :i", p=part_numbers, i=skid_id)
        return db.df("SELECT id, code FROM skids WHERE id = :i", i=skid_id).iloc[0].to_dict()
    with db.get_engine().begin() as conn:                                    # (db.df only reads: it would not keep the new row)
        row = conn.execute(text("""
            WITH n AS (SELECT nextval(pg_get_serial_sequence('skids', 'id')) AS id)
            INSERT INTO skids (id, code, job_id, task_id, part_numbers, created_by)
            SELECT id, 'SK' || lpad(id::text, 6, '0'), :j, :t, :p, :u FROM n RETURNING id, code"""),
            {"j": job_id, "t": task_id, "p": part_numbers, "u": by}).mappings().first()
    return dict(row)
