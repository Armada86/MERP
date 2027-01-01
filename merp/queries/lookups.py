"""Small lists several pages need: departments, materials, people, customers and projects."""
from merp import db, steps


def active_departments():
    """Active departments, by name (id, name)."""
    return db.df("SELECT id, name FROM departments WHERE active ORDER BY name")


def raw_materials():
    """Every raw material, by name (id, name, unit)."""
    return db.df("SELECT id, name, unit FROM raw_materials ORDER BY name")


def shop_floor_employees():
    """Active shop-floor people with their departments (id, full_name, role, department_ids, departments)."""
    return db.df(f"SELECT e.id, e.full_name, e.role, {steps.EMP_DEPT_IDS} AS department_ids, {steps.EMP_DEPT_NAMES} AS departments "
             "FROM employees e WHERE e.active AND e.shop_floor ORDER BY e.full_name")


def customer_names():
    """The names of the customers, by name."""
    return db.df("SELECT name FROM customers ORDER BY name")


def projects_with_customer():
    """Every project with its customer (name, customer)."""
    return db.df("SELECT p.name, c.name AS customer FROM projects p JOIN customers c ON c.id = p.customer_id ORDER BY p.name")


def department_name(dept_id):
    """The name of a department."""
    return db.scalar("SELECT name FROM departments WHERE id = :d", d=dept_id)

