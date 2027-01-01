"""The Reports page: man-hours and material consumption."""
from merp import db, services


def man_hours_tasks():
    """One row per task with its clock hours and man-hours."""
    return db.df(f"""
    SELECT t.id, t.job_id, t.sequence, t.name AS task, t.status, t.estimated_hours,
           d.name AS department,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 / 3600 AS clock_h,
           {services.MAN_HOURS_SQL} AS man_h,
           COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name)
                     FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                     WHERE a.task_id = t.id), '') AS people
    FROM tasks t JOIN departments d ON d.id = t.department_id""")


def report_jobs():
    """The jobs of the hours report."""
    return db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.status
    FROM jobs j LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    ORDER BY j.created_at DESC""")


def job_people(job_id):
    """Who worked on a job and for how long."""
    return db.df("""
                SELECT COALESCE(p.full_name, 'Not named') AS who,
                       SUM(EXTRACT(EPOCH FROM COALESCE(e.ended_at, now()) - e.started_at))::float8 / 3600 AS h
                FROM time_entries e JOIN tasks t ON t.id = e.task_id LEFT JOIN employees p ON p.id = e.employee_id
                WHERE t.job_id = :j GROUP BY 1 ORDER BY h DESC""", j=int(job_id))


def material_consumption():
    """What each material was used for, in total."""
    return db.df("""
    SELECT m.id, m.name, m.unit,
           COALESCE(SUM(tm.qty_required) FILTER (WHERE tm.added_by IS NULL), 0)::float8 AS expected,
           COALESCE(SUM(tm.qty_used), 0)::float8 AS used,
           COALESCE(SUM(tm.qty_used) FILTER (WHERE tm.added_by IS NOT NULL), 0)::float8 AS extra,
           COUNT(DISTINCT tm.task_id) AS tasks
    FROM task_materials tm JOIN tasks t ON t.id = tm.task_id AND t.status = 'completed'
    JOIN raw_materials m ON m.id = tm.material_id
    GROUP BY m.id, m.name, m.unit ORDER BY m.name""")


def material_lines(mat_id):
    """The consumption lines of one material."""
    return db.df("""
            SELECT tm.id, j.job_number, p.name AS job, t.name AS task, tm.added_by IS NOT NULL AS added,
                   tm.qty_required::float8 AS planned, COALESCE(tm.qty_used, 0)::float8 AS used
            FROM task_materials tm JOIN tasks t ON t.id = tm.task_id AND t.status = 'completed'
            JOIN jobs j ON j.id = t.job_id LEFT JOIN projects p ON p.id = j.project_id
            WHERE tm.material_id = :m ORDER BY t.completed_at DESC, tm.id""", m=int(mat_id))

