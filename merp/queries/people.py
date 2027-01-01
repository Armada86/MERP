"""Employees, accounts and departments."""
from merp import db, steps


def department_cards():
    """The departments with their stations and open tasks."""
    return db.df("""
    SELECT d.id, d.name, d.description, d.active,
           (SELECT COUNT(*) FROM employees e JOIN employee_departments ed ON ed.employee_id = e.id WHERE ed.department_id = d.id AND e.active) AS employees,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'in_progress' AND j.status <> 'cancelled') AS running,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'paused' AND j.status <> 'cancelled') AS paused,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status <> 'completed' AND j.status <> 'cancelled') AS open_tasks
    FROM departments d ORDER BY d.active DESC, d.name""")


def department_people(dept_id):
    """The people of one department."""
    return db.df("""
            SELECT e.id, e.full_name, e.role FROM employees e
            WHERE e.id IN (SELECT ed.employee_id FROM employee_departments ed WHERE ed.department_id = :d) AND e.active ORDER BY e.full_name""", d=dept_id)


def employee_list():
    """The employees list with their departments."""
    return db.df(f"""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, {steps.EMP_DEPT_NAMES} AS department, e.active
    FROM employees e
    WHERE e.shop_floor
    ORDER BY e.active DESC, e.full_name""")


def employee_busy():
    """How many open tasks each employee has."""
    return db.df("""
    SELECT a.employee_id AS id, COUNT(*) FILTER (WHERE t.status = 'in_progress') AS running,
           COUNT(*) FILTER (WHERE t.status = 'paused') AS paused,
           COUNT(*) FILTER (WHERE t.status NOT IN ('in_progress', 'paused', 'completed')) AS waiting,
           string_agg(t.name, ', ' ORDER BY t.name) FILTER (WHERE t.status = 'in_progress') AS working_on
    FROM task_assignments a JOIN tasks t ON t.id = a.task_id JOIN jobs j ON j.id = t.job_id
    WHERE j.status <> 'cancelled' GROUP BY a.employee_id""")


def accounts_list():
    """The accounts (people with a sign-in) for the Accounts page."""
    return db.df(f"""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, {steps.EMP_DEPT_NAMES} AS department, e.active, e.email, e.designation, e.shop_floor,
           e.must_change, (e.locked_until > now()) AS locked, e.last_login, e.created_at,
           (SELECT count(*) FROM task_assignments a WHERE a.employee_id = e.id) AS tasks
    FROM employees e
    ORDER BY lower(e.username)""")


def username_taken(username):
    """True when a person already has this username (ignoring case)."""
    return db.scalar("SELECT EXISTS (SELECT 1 FROM employees WHERE lower(username) = :u)", u=username)


def email_taken(email, exclude_id):
    """True when another person already has this e-mail address."""
    return db.scalar("SELECT EXISTS (SELECT 1 FROM employees WHERE lower(email) = :e AND id IS DISTINCT FROM :i)", e=email, i=exclude_id)


def setup_employees():
    """The employees list of Setups > Employees."""
    return db.df(f"""
        SELECT e.id, e.employee_no, e.full_name, e.username, e.role, {steps.EMP_DEPT_NAMES} AS department, e.active
        FROM employees e
        WHERE e.shop_floor          -- office accounts are on the Accounts page
        ORDER BY e.active DESC, e.full_name""")


def departments_all():
    """Every department with its description and whether it is active."""
    return db.df("SELECT id, name, description, active FROM departments ORDER BY active DESC, name")

