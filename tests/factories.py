"""Small helpers that put rows in the test database."""
from merp import auth, db, services


def employee(username="op1", role="operator", name=None, dept=None, password="correct horse", active=True, shop_floor=True) -> int:
    return db.scalar("INSERT INTO employees (full_name, username, password_hash, role, department_id, active, shop_floor) "
                     "VALUES (:n, :u, :p, :r, :d, :a, :s) RETURNING id",
                     n=name or username.title(), u=username, p=auth.hash_password(password), r=role, d=dept, a=active, s=shop_floor)


def department(name="Welding") -> int:
    return db.scalar("INSERT INTO departments (name) VALUES (:n) RETURNING id", n=name)


def material(name="Steel plate", unit="sheet", stock=10.0, reorder=2.0) -> int:
    return services.create_material(name, unit, stock, reorder, None, None, None, None, None, None)


def job(number="J-1", title="Frame", project="P1", customer="Acme") -> int:
    return services.create_job(number, project, customer, title, "", "normal", None, None)


def task(job_id, dept_id, name="Cut", materials=(), prereqs=(), assignees=()) -> int:
    """materials: [(material_id, qty_required)]"""
    return services.add_task(job_id, name, "", dept_id, None, None, None, list(assignees), list(materials), prereq_ids=list(prereqs))


def task_material_ids(task_id) -> dict[int, int]:
    """material_id -> task_materials.id of a task."""
    d = db.df_fresh("SELECT id, material_id FROM task_materials WHERE task_id = :t", t=task_id)
    return {int(r.material_id): int(r.id) for r in d.itertuples()}


def stock(material_id) -> float:
    return float(db.scalar("SELECT stock_qty FROM raw_materials WHERE id = :m", m=material_id))


def start(task_id) -> None:
    assert services.set_task_status(task_id, "in_progress")
