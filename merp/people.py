"""Employees, accounts and departments: the saves behind the Accounts page and Setups > Employees and Departments. Each one is guarded (merp/permissions.py), so a
page that forgets to hide a button still cannot let the wrong role change an account. The audit entries are the ones the pages wrote before this moved."""
from merp import audit, auth, db, permissions, services, steps


def _own_id(by: int | None) -> int | None:
    who = permissions.actor(by)
    return None if who is None else who["id"]


def _employee(employee_id: int) -> dict:
    row = db.df_fresh("SELECT id, username, full_name, role, email FROM employees WHERE id = :i", i=int(employee_id))
    if row.empty:
        raise ValueError("That account does not exist any more.")
    return row.iloc[0].to_dict()


# ----------------------------------------------------------------------------------------------------------------------------------- the Accounts page
@permissions.guard("account.manage")
def add_account(name: str, username: str, email: str, designation: str, password: str, role: str, must_change: bool, by: int | None = None) -> int:
    """An office account (no department, not on the shop floor). The checks of the details (account_problems) are the caller's."""
    new_id = db.scalar(
        "INSERT INTO employees (full_name, username, email, designation, password_hash, role, shop_floor, must_change) "
        "VALUES (:n, :u, :e, :d, :p, :r, FALSE, :m) RETURNING id",
        n=name, u=username, e=email, d=designation.strip(), p=auth.hash_password(password), r=role, m=must_change)
    audit.record("account.add", "account", int(new_id), {"username": username, "role": role, "must_change": must_change})
    return int(new_id)


@permissions.guard("account.manage")
def unlock_account(employee_id: int, by: int | None = None) -> None:
    who = _employee(employee_id)
    db.run("UPDATE employees SET locked_until = NULL, failed_attempts = 0 WHERE id = :i", i=int(employee_id))
    audit.record("account.unlock", "account", int(employee_id), {"username": who["username"]})


@permissions.guard("account.manage")
def switch_account_off(employee_id: int, by: int | None = None) -> None:
    """It cannot sign in any more; it is signed out everywhere and its clock stops. Its tasks and history stay. Nobody can switch themselves off."""
    if _own_id(by) == int(employee_id):
        raise ValueError("You cannot switch yourself off.")
    who = _employee(employee_id)
    db.run("UPDATE employees SET active = FALSE WHERE id = :i", i=int(employee_id))
    auth.revoke_sessions(int(employee_id))
    services.stop_work_of(int(employee_id))
    audit.record("account.switch_off", "account", int(employee_id), {"username": who["username"]})


@permissions.guard("account.manage")
def activate_account(employee_id: int, by: int | None = None) -> None:
    who = _employee(employee_id)
    db.run("UPDATE employees SET active = TRUE WHERE id = :i", i=int(employee_id))
    audit.record("account.activate", "account", int(employee_id), {"username": who["username"]})


@permissions.guard("account.manage")
def edit_account(employee_id: int, name: str, role: str, email: str, designation: str, by: int | None = None) -> None:
    """Nobody can change their own role (the role given is ignored for the signed-in person's own account)."""
    before = _employee(employee_id)
    if _own_id(by) == int(employee_id):
        role = before["role"]
    db.run("UPDATE employees SET full_name = :n, role = :r, email = :e, designation = :g WHERE id = :i",
           n=name.strip(), r=role, e=email.strip(), g=designation.strip(), i=int(employee_id))
    audit.record("account.edit", "account", int(employee_id), {"username": before["username"], "before": {
        "name": before["full_name"], "role": before["role"], "email": before["email"]},
        "after": {"name": name.strip(), "role": role, "email": email.strip()}})


@permissions.guard("account.manage")
def delete_account(employee_id: int, by: int | None = None) -> int:
    """The account and its task assignments are removed for good. Returns how many assignments went. Nobody can delete themselves."""
    if _own_id(by) == int(employee_id):
        raise ValueError("You cannot delete your own account.")
    who = _employee(employee_id)
    n = int(db.scalar("SELECT COUNT(*) FROM task_assignments WHERE employee_id = :i", i=int(employee_id)) or 0)
    services.stop_work_of(int(employee_id))
    db.run("DELETE FROM employees WHERE id = :i", i=int(employee_id))
    audit.record("account.delete", "account", int(employee_id), {"username": who["username"], "name": who["full_name"], "assignments": n})
    return n


# ----------------------------------------------------------------------------------------------------------------------------------- Setups > Employees
@permissions.guard("setup.people")
def add_employee(name: str, username: str, password: str, role: str, department_ids: list[int], by: int | None = None) -> int:
    new_id = db.scalar("INSERT INTO employees (full_name, username, password_hash, role) VALUES (:n, :u, :p, :r) RETURNING id",
                       n=name.strip(), u=username, p=auth.hash_password(password), r=role)
    audit.record("employee.add", "account", new_id, {"username": username, "role": role, "departments": sorted(department_ids)})
    if department_ids:
        steps.set_employee_departments(new_id, department_ids)
    return int(new_id)


@permissions.guard("setup.people")
def save_employee(employee_id: int, name: str, role: str, by: int | None = None) -> None:
    """The name and the role of a person (their departments are set with steps.set_employee_departments). Nobody can take their own administrator role away."""
    before = _employee(employee_id)
    if _own_id(by) == int(employee_id) and role != "admin":
        raise ValueError("You cannot change your own role.")
    db.run("UPDATE employees SET full_name=:n, role=:r WHERE id=:i", n=name.strip(), r=role, i=int(employee_id))
    audit.record("employee.edit", "account", int(employee_id), {"username": before["username"], "before": {
        "name": before["full_name"], "role": before["role"]}, "after": {"name": name.strip(), "role": role}})


# ----------------------------------------------------------------------------------------------------------------------------------- Setups > Departments
@permissions.guard("setup.people")
def add_department(name: str, description: str, by: int | None = None) -> int:
    new_id = db.scalar("INSERT INTO departments (name, description) VALUES (:n, :d) RETURNING id", n=name.strip(), d=description.strip() or None)
    audit.record("department.add", "department", new_id, {"name": name.strip()})
    return int(new_id)


@permissions.guard("setup.people")
def save_department(dept_id: int, name: str, description: str, active: bool, by: int | None = None) -> None:
    """Raises the database's error when another department already has the name."""
    before = db.df_fresh("SELECT name, active FROM departments WHERE id = :i", i=int(dept_id))
    if before.empty:
        raise ValueError("That department does not exist any more.")
    db.run("UPDATE departments SET name=:n, description=:d, active=:a WHERE id=:i", n=name.strip(), d=description.strip() or None, a=active, i=int(dept_id))
    audit.record("department.edit", "department", int(dept_id), {"before": {"name": before.iloc[0]["name"], "active": bool(before.iloc[0]["active"])},
                                                                 "after": {"name": name.strip(), "active": active}})
