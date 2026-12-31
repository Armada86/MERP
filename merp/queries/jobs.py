"""The Jobs page: jobs, scopes, tasks and their materials."""
from merp import db


def job_list():
    """Every job with its task counts (the Jobs page list), open ones first."""
    return db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    GROUP BY j.id, p.name, c.name
    ORDER BY (j.status IN ('completed', 'cancelled')),
             CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             j.due_date NULLS LAST, j.created_at DESC""")


def job_number_taken(number, job_id):
    """1 when another job already has this job number (ignoring case), else None. job_id is the job being edited, or None for a new one."""
    return db.scalar("SELECT 1 FROM jobs WHERE lower(job_number) = lower(:n) AND id IS DISTINCT FROM :j",
                      n=number, j=job_id)


def job_description(job_id):
    """The description of a job, as a one-row table."""
    return db.df("SELECT description FROM jobs WHERE id = :j", j=int(job_id))


def scopes_of_job(job_id):
    """The scopes of a job in order (id, number, title)."""
    return db.df("SELECT id, number, title FROM scopes WHERE job_id = :j ORDER BY sequence", j=int(job_id))


def scope_job_id(scope_id):
    """The id of the job a scope belongs to."""
    return db.scalar("SELECT job_id FROM scopes WHERE id = :s", s=int(scope_id))


def task_names_of_job(job_id):
    """The tasks of a job in order (id, sequence, name), for the Prerequisites box."""
    return db.df("SELECT id, sequence, name FROM tasks WHERE job_id = :j ORDER BY sequence", j=int(job_id))


def planned_task_materials(task_id):
    """The materials the office planned for a task (not the ones an operator added)."""
    return db.df("SELECT material_id, qty_required FROM task_materials WHERE task_id = :t AND added_by IS NULL", t=task_id)


def task_has_counts(task_id):
    """True when pieces were counted on the task."""
    return db.scalar("SELECT EXISTS (SELECT 1 FROM item_movements WHERE task_id = :t)", t=int(task_id))


def tree_tasks():
    """Every task of every job, with assignees, prerequisites and what it waits on (one query for the whole tree)."""
    return db.df("""
        SELECT t.id, t.job_id, t.sequence, t.name, t.status, t.step, t.due_date, d.name AS department,
               t.scope_id,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids,
               COALESCE((SELECT array_agg(p.prerequisite_id) FROM task_prerequisites p WHERE p.task_id = t.id), '{}') AS prereq_ids,
               COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                         JOIN tasks pt ON pt.id = p.prerequisite_id
                         WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
        FROM tasks t JOIN departments d ON d.id = t.department_id ORDER BY t.job_id, t.sequence""")


def all_scopes():
    """Every scope of every job, in order."""
    return db.df("SELECT id, job_id, number, title, description FROM scopes ORDER BY job_id, sequence")


def tasks_of_job(job_id):
    """The tasks of a job with their clock, assignees, prerequisites and what each waits on."""
    return db.df("""
    SELECT t.*, d.name AS department,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
           (t.run_started_at IS NOT NULL) AS running,
           COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids,
           COALESCE((SELECT array_agg(p.prerequisite_id) FROM task_prerequisites p WHERE p.task_id = t.id), '{}') AS prereq_ids,
           COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                     JOIN tasks pt ON pt.id = p.prerequisite_id
                     WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
    FROM tasks t JOIN departments d ON d.id = t.department_id
    WHERE t.job_id = :j ORDER BY t.sequence""", j=int(job_id))


def task_materials_of_job(job_id):
    """The materials of every task of a job, with the stock now."""
    return db.df("""
    SELECT tm.id AS tm_id, tm.task_id, tm.material_id, m.name, m.unit, m.stock_qty, tm.qty_required, tm.added_by IS NOT NULL AS by_operator
    FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
    WHERE tm.task_id IN (SELECT id FROM tasks WHERE job_id = :j) ORDER BY m.name""", j=int(job_id))


def scopes_with_description(job_id):
    """The scopes of a job in order (id, number, title, description)."""
    return db.df("SELECT id, number, title, description FROM scopes WHERE job_id = :j ORDER BY sequence", j=int(job_id))

