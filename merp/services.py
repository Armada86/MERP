"""Business logic shared by the views."""
from sqlalchemy import text

from . import db

TASK_STATUSES = ["pending", "in_progress", "blocked", "completed"]


def refresh_job_status(conn, job_id: int) -> None:
    """Derive a job's status from its tasks (cancelled jobs are left alone)."""
    conn.execute(text("""
        UPDATE jobs SET status = CASE
            WHEN (SELECT COUNT(*) FROM tasks WHERE job_id = :j) > 0
                 AND (SELECT COUNT(*) FROM tasks WHERE job_id = :j AND status <> 'completed') = 0
                THEN 'completed'
            WHEN EXISTS (SELECT 1 FROM tasks WHERE job_id = :j AND status IN ('in_progress', 'completed', 'blocked'))
                THEN 'in_progress'
            ELSE 'pending' END
        WHERE id = :j AND status <> 'cancelled'
    """), {"j": job_id})


def create_job(title, description, priority, due_date, created_by) -> int:
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text(
            "INSERT INTO jobs (title, description, priority, due_date, created_by) "
            "VALUES (:t, :d, :p, :due, :by) RETURNING id"),
            dict(t=title, d=description or None, p=priority,
                 due=due_date, by=created_by)).scalar()
        conn.execute(text("UPDATE jobs SET job_number = 'J-' || lpad(id::text, 4, '0') WHERE id = :i"),
                     {"i": job_id})
    return job_id


def add_task(job_id, name, description, department_id, start_date, due_date,
             est_hours, employee_ids, materials) -> int:
    """materials: list of (material_id, qty_required)."""
    with db.get_engine().begin() as conn:
        task_id = conn.execute(text("""
            INSERT INTO tasks (job_id, sequence, name, description, department_id,
                               start_date, due_date, estimated_hours)
            VALUES (:j, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM tasks WHERE job_id = :j),
                    :n, :d, :dep, :s, :due, :h) RETURNING id"""),
            dict(j=job_id, n=name, d=description or None, dep=department_id,
                 s=start_date, due=due_date, h=est_hours or None)).scalar()
        for eid in employee_ids:
            conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})
        for mid, qty in materials:
            conn.execute(text("INSERT INTO task_materials (task_id, material_id, qty_required) "
                              "VALUES (:t, :m, :q) ON CONFLICT (task_id, material_id) "
                              "DO UPDATE SET qty_required = EXCLUDED.qty_required"),
                         {"t": task_id, "m": mid, "q": qty})
        refresh_job_status(conn, job_id)
    return task_id


def set_assignments(task_id: int, employee_ids: list[int]) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("DELETE FROM task_assignments WHERE task_id = :t"), {"t": task_id})
        for eid in employee_ids:
            conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e)"), {"t": task_id, "e": eid})


def delete_task(task_id: int) -> None:
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("DELETE FROM tasks WHERE id = :t RETURNING job_id"),
                              {"t": task_id}).scalar()
        if job_id:
            refresh_job_status(conn, job_id)


def set_task_status(task_id: int, status: str) -> None:
    """Start / block / reopen. Use complete_task() for completion (handles stock)."""
    assert status in ("pending", "in_progress", "blocked")
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("""
            UPDATE tasks SET status = :s,
                started_at = CASE WHEN :s = 'in_progress' THEN COALESCE(started_at, now()) ELSE started_at END,
                completed_at = NULL
            WHERE id = :t AND status <> 'completed' RETURNING job_id"""),
            {"s": status, "t": task_id}).scalar()
        if job_id:
            refresh_job_status(conn, job_id)


def claim_task(task_id: int, employee_id: int) -> None:
    with db.get_engine().begin() as conn:
        conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e) ON CONFLICT DO NOTHING"),
                     {"t": task_id, "e": employee_id})


def complete_task(task_id: int, usage: dict[int, float]) -> bool:
    """Mark done, record qty_used per task_materials.id and deduct raw-material stock.
    Returns False if the task was already completed."""
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("""
            UPDATE tasks SET status = 'completed', completed_at = now(),
                             started_at = COALESCE(started_at, now())
            WHERE id = :t AND status <> 'completed' RETURNING job_id"""), {"t": task_id}).scalar()
        if job_id is None:
            return False
        for tm_id, qty in usage.items():
            mid = conn.execute(text(
                "UPDATE task_materials SET qty_used = :q WHERE id = :i AND task_id = :t "
                "RETURNING material_id"), {"q": qty, "i": tm_id, "t": task_id}).scalar()
            if mid is not None:
                conn.execute(text("UPDATE raw_materials SET stock_qty = stock_qty - :q WHERE id = :m"),
                             {"q": qty, "m": mid})
        refresh_job_status(conn, job_id)
    return True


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
    return added, skipped


def set_departments(assignments: dict[int, int | None]) -> None:
    """employee_id -> department_id (None clears it)."""
    with db.get_engine().begin() as conn:
        for emp_id, dept_id in assignments.items():
            conn.execute(text("UPDATE employees SET department_id = :d WHERE id = :e"), {"d": dept_id, "e": emp_id})
