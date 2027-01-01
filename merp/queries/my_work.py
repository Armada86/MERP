"""The My work page: a person's tasks and their department queue."""
from merp import db


def department_queue(user_id, department_ids):
    """The tasks of the signed-in person and of their departments' queues."""
    return db.df("""
    SELECT t.id, t.step, t.scope_id, j.job_number, pr.name AS job, j.priority, t.sequence, t.name, t.description,
           d.name AS department, t.status, t.start_date, t.due_date, t.estimated_hours,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
           (t.run_started_at IS NOT NULL) AS running,
           EXISTS (SELECT 1 FROM time_entries e WHERE e.task_id = t.id AND e.employee_id = :uid AND e.ended_at IS NULL) AS me_on,
           EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid) AS mine,
           (SELECT string_agg(e.full_name, ', ') FROM task_assignments a
              JOIN employees e ON e.id = a.employee_id WHERE a.task_id = t.id) AS team,
           COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                     JOIN tasks pt ON pt.id = p.prerequisite_id
                     WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
    FROM tasks t
    JOIN jobs j ON j.id = t.job_id
    LEFT JOIN projects pr ON pr.id = j.project_id
    JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled'
      AND (EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid)
           OR (t.department_id = ANY(:depts)
               AND NOT EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id)))
    ORDER BY CASE t.status WHEN 'in_progress' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
             CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             t.due_date NULLS LAST, j.id, t.sequence""",
    uid=user_id, depts=list(department_ids))


def active_materials():
    """Active materials with the stock now (id, name, unit, stock_qty)."""
    return db.df("SELECT id, name, unit, stock_qty FROM raw_materials WHERE active ORDER BY name")


def materials_of_tasks(task_ids):
    """The materials of the given tasks."""
    return db.df("""SELECT tm.task_id, tm.id, tm.material_id, m.name, m.unit, tm.qty_required, m.stock_qty, tm.added_by
                  FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
                  WHERE tm.task_id = ANY(:ids) ORDER BY m.name""", ids=task_ids)

