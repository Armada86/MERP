"""The Overview page."""
from merp import db, util


def jobs_summary():
    """Every job with its task counts, most urgent first."""
    return db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    GROUP BY j.id, p.name, c.name
    ORDER BY CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             j.due_date NULLS LAST, j.id""")


def task_states():
    """The department and state of every task of a job that is not cancelled."""
    return db.df("""
    SELECT d.name AS department, t.status, COALESCE(t.due_date < :today, false) AS late
    FROM tasks t JOIN departments d ON d.id = t.department_id
    JOIN jobs j ON j.id = t.job_id
    WHERE j.status <> 'cancelled'""", today=util.today())


def overdue_tasks():
    """Open tasks past their due date."""
    return db.df("""
    SELECT t.id, j.id AS job_id, j.job_number, t.name AS task, d.name AS department, t.due_date, t.status
    FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled' AND t.due_date < :today
    ORDER BY t.due_date""", today=util.today())


def unassigned_tasks():
    """Open tasks nobody is assigned to."""
    return db.df("""
    SELECT t.id, j.id AS job_id, j.job_number, t.name AS task, d.name AS department, t.due_date, t.status
    FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled'
      AND NOT EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id)
    ORDER BY t.due_date NULLS LAST, j.id, t.sequence""")


def low_stock():
    """Active materials at or below their reorder level."""
    return db.df("SELECT id, name, stock_qty, reorder_level, unit FROM raw_materials "
            "WHERE active AND stock_qty <= reorder_level ORDER BY name")

