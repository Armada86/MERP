"""Small helpers that put rows in the test database."""
from merp import auth, db, items, services


def employee(username="op1", role="operator", name=None, dept=None, password="correct horse", active=True, shop_floor=True) -> int:
    """(`dept` is a department id, or a list of them: the person works in each of them.)"""
    emp = db.scalar("INSERT INTO employees (full_name, username, password_hash, role, active, shop_floor) VALUES (:n, :u, :p, :r, :a, :s) RETURNING id",
                    n=name or username.title(), u=username, p=auth.hash_password(password), r=role, a=active, s=shop_floor)
    for d in ([] if dept is None else dept if isinstance(dept, (list, tuple)) else [dept]):
        db.run("INSERT INTO employee_departments (employee_id, department_id) VALUES (:e, :d)", e=emp, d=int(d))
    return emp


def department(name="Welding") -> int:
    return db.scalar("INSERT INTO departments (name) VALUES (:n) RETURNING id", n=name)


def material(name="Steel plate", unit="sheet", stock=10.0, reorder=2.0) -> int:
    return services.create_material(name, unit, stock, reorder, None, None, None, None, None, None)


def job(number="J-1", project="P1", customer="Acme") -> int:
    return services.create_job(number, project, customer, "", "normal", None, None)


def task(job_id, dept_id, name="Cut", materials=(), prereqs=(), assignees=(), scope=None, inputs=None, outputs=None) -> int:
    """materials: [(material_id, qty_required)]. inputs / outputs: {item id: qty} of the scope's items."""
    return services.add_task(job_id, name, "", dept_id, None, None, None, list(assignees), list(materials), prereq_ids=list(prereqs),
                             scope_id=scope, inputs=inputs, outputs=outputs)


def scope(job_id, number="1", title="Frame") -> int:
    return services.add_scope(job_id, number, title, "")


def item(scope_id, number, qty=10, level="part", description="") -> int:
    items.add_items(scope_id, level, [(number, qty, description)])
    return int(db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND part_number = :n", s=scope_id, n=number))


def task_material_ids(task_id) -> dict[int, int]:
    """material_id -> task_materials.id of a task."""
    d = db.df_fresh("SELECT id, material_id FROM task_materials WHERE task_id = :t", t=task_id)
    return {int(r.material_id): int(r.id) for r in d.itertuples()}


def stock(material_id) -> float:
    return float(db.scalar("SELECT stock_qty FROM raw_materials WHERE id = :m", m=material_id))


def start(task_id) -> None:
    assert services.set_task_status(task_id, "in_progress")
