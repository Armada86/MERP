import pandas as pd
import streamlit as st

from merp import auth, db, services, ui, util

st.title("Employees")
st.caption("Select an employee to see their tasks or edit their details.")

emps = db.df("""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id,
           d.name AS department, e.active
    FROM employees e LEFT JOIN departments d ON d.id = e.department_id
    ORDER BY e.active DESC, e.full_name""")
depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
dept_ids = [None] + depts["id"].tolist()
dept_name = dict(zip(depts["id"], depts["name"])) | {None: "No department"}
dept_ids_by_name = dict(zip(depts["name"], depts["id"]))

busy = db.df("""
    SELECT a.employee_id AS id, COUNT(*) FILTER (WHERE t.status = 'in_progress') AS running,
           COUNT(*) FILTER (WHERE t.status = 'paused') AS paused,
           COUNT(*) FILTER (WHERE t.status NOT IN ('in_progress', 'paused', 'completed')) AS waiting
    FROM task_assignments a JOIN tasks t ON t.id = a.task_id JOIN jobs j ON j.id = t.job_id
    WHERE j.status <> 'cancelled' GROUP BY a.employee_id""").set_index("id")
table = emps.assign(
    running=emps["id"].map(busy["running"]).fillna(0).astype(int),
    paused=emps["id"].map(busy["paused"]).fillna(0).astype(int),
    waiting=emps["id"].map(busy["waiting"]).fillna(0).astype(int),
)[["employee_no", "full_name", "role", "department", "running", "paused", "waiting", "active"]]

emp_id, mode = ui.master_detail(
    "emp", table, emps["id"], {"add": "Add employee", "bulk": "Bulk tools"},
    empty="No employees yet. Add the first one.",
    column_config={"employee_no": "Emp. no.", "full_name": "Name", "role": "Role", "department": "Department",
                   "running": "Running", "paused": "Paused", "waiting": "Waiting", "active": st.column_config.CheckboxColumn("Active")})

# ------------------------------------------------------------------ add
if mode == "add":
    ui.detail_header("emp", "New employee")
    with st.form("add_emp", clear_on_submit=True):
        a, b = st.columns(2)
        name = a.text_input("Full name")
        username = b.text_input("Username")
        pw = a.text_input("Initial password (at least 8 characters)", type="password")
        role = b.selectbox("Role", auth.ROLES, index=2, format_func=str.capitalize)
        dept = a.selectbox("Department", dept_ids, format_func=dept_name.get)
        if st.form_submit_button("Add employee", type="primary"):
            u = username.strip().lower()
            if not (name.strip() and u):
                st.error("Enter a full name and a username.")
            elif len(pw) < 8:
                st.error("The password must be at least 8 characters.")
            elif u in emps["username"].tolist():
                st.error("That username is already taken.")
            else:
                new_id = db.scalar(
                    "INSERT INTO employees (full_name, username, password_hash, role, department_id) "
                    "VALUES (:n, :u, :p, :r, :d) RETURNING id",
                    n=name.strip(), u=u, p=auth.hash_password(pw), r=role, d=dept)
                ui.open_item("emp", new_id)
                st.rerun()

# ------------------------------------------------------------------ bulk tools
elif mode == "bulk":
    ui.detail_header("emp", "Bulk tools")
    tab_depts, tab_import = st.tabs(["Set departments", "Import from Excel"])
    with tab_depts:
        st.caption("Choose a department for each person, then save. Operators need a department to see their "
                   "department queue, and tasks list people by department.")
        if depts.empty:
            st.info("Add departments first on the Departments page.")
        else:
            current = pd.DataFrame({
                "id": emps["id"], "Name": emps["full_name"], "Role": emps["role"].str.capitalize(),
                "Department": emps["department"].astype(object).where(emps["department"].notna(), None)})
            edited = st.data_editor(current, hide_index=True, width="stretch", key="dept_editor",
                                    disabled=["id", "Name", "Role"],
                                    column_config={"id": None, "Department": st.column_config.SelectboxColumn(
                                        "Department", options=depts["name"].tolist())})
            changed = {int(r.id): (None if util.nn(r.Department) is None else r.Department)
                       for r, o in zip(edited.itertuples(), current.itertuples())
                       if util.nn(r.Department) != util.nn(o.Department)}
            if st.button(f"Save {len(changed)} change{'s' if len(changed) != 1 else ''}", type="primary",
                         disabled=not changed):
                services.set_departments({i: (None if n is None else int(dept_ids_by_name[n]))
                                          for i, n in changed.items()})
                st.success("Departments updated.")
                st.rerun()
    with tab_import:
        st.caption("Reads only column A (employee number) and column B (name). A header row is skipped. "
                   "Employees are added as operators, username = employee number; existing numbers are skipped. "
                   "Set each person's password afterwards on their Edit tab.")
        up = st.file_uploader("Excel file (.xlsx)", type="xlsx")
        if up:
            raw = pd.read_excel(up, header=None, usecols=[0, 1], dtype=str).dropna(how="all")
            raw.columns = ["employee_no", "full_name"]
            raw = raw.dropna().apply(lambda c: c.str.strip())
            raw = raw[(raw["employee_no"] != "") & (raw["full_name"] != "")
                      & (raw["full_name"].str.lower() != "name")].drop_duplicates("employee_no")
            st.dataframe(raw, hide_index=True, width="stretch")
            if st.button(f"Import {len(raw)} employees", type="primary"):
                added, skipped = services.import_employees(list(raw.itertuples(index=False, name=None)))
                st.success(f"Added {added}." + (f" Skipped {len(skipped)} already present: {', '.join(skipped)}"
                                                if skipped else ""))

# ------------------------------------------------------------------ one employee
elif emp_id is not None:
    row = emps.set_index("id").loc[emp_id]
    cur_dept = util.nn(row["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    ui.detail_header("emp", row["full_name"],
                     f"{row['role'].capitalize()} · {dept_name.get(cur_dept, 'No department')}"
                     + ("" if row["active"] else " · Inactive"))
    tab_tasks, tab_edit = st.tabs(["Tasks", "Edit details"])

    with tab_tasks:
        rows = services.task_rows("t.id IN (SELECT task_id FROM task_assignments WHERE employee_id = :e)", e=emp_id)
        open_rows, done = rows[rows["status"] != "completed"], rows[rows["status"] == "completed"]
        n_run, n_pause = (open_rows["status"] == "in_progress").sum(), (open_rows["status"] == "paused").sum()
        st.markdown(f"**{n_run} running · {n_pause} paused · {len(open_rows) - n_run - n_pause} waiting · {len(done)} done**")
        if open_rows.empty:
            st.info("No open tasks. Assign this person to a task on the Jobs & tasks page.")
        ui.task_list(open_rows)
        if not done.empty:
            with st.expander(f"Completed ({len(done)})"):
                st.dataframe(
                    done.assign(took=done["elapsed_seconds"].map(ui.fmt_clock),
                                allocated=done["estimated_hours"].map(
                                    lambda h: "" if pd.isna(h) else ui.fmt_clock(h * 3600)))[
                        ["job_number", "task", "department", "took", "allocated"]],
                    hide_index=True, width="stretch",
                    column_config={"job_number": "Job", "task": "Task", "department": "Department",
                                   "took": "Time taken", "allocated": "Time allocated"})

    with tab_edit:
        with st.form(f"edit_emp_{emp_id}"):
            a, b = st.columns(2)
            name = a.text_input("Full name", row["full_name"])
            role = b.selectbox("Role", auth.ROLES, index=auth.ROLES.index(row["role"]), format_func=str.capitalize)
            dept = a.selectbox("Department", dept_ids, index=dept_ids.index(cur_dept) if cur_dept in dept_ids else 0,
                               format_func=dept_name.get)
            new_pw = b.text_input("New password (leave blank to keep the current one)", type="password")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                me = auth.current_user()["id"]
                if emp_id == me and (role != "admin" or not active):
                    st.error("You cannot change your own role or deactivate your own account.")
                elif new_pw and len(new_pw) < 8:
                    st.error("The password must be at least 8 characters.")
                else:
                    db.run("UPDATE employees SET full_name=:n, role=:r, department_id=:d, active=:a WHERE id=:i",
                           n=name.strip(), r=role, d=dept, a=active, i=int(emp_id))
                    if new_pw:
                        db.run("UPDATE employees SET password_hash=:p WHERE id=:i",
                               p=auth.hash_password(new_pw), i=int(emp_id))
                    if new_pw or not active:
                        auth.revoke_sessions(int(emp_id))      # sign them out on every device
                    st.rerun()
