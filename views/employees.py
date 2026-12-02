import pandas as pd
import streamlit as st

from merp import auth, db, services, util

st.title("Employees")
st.caption("Everyone who can sign in. Operators see only their own tasks.")

emps = db.df("""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id, d.name AS department, e.active
    FROM employees e LEFT JOIN departments d ON d.id = e.department_id
    ORDER BY e.active DESC, e.full_name""")
depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
dept_ids = [None] + depts["id"].tolist()
dept_name = dict(zip(depts["id"], depts["name"])) | {None: "No department"}
dept_ids_by_name = dict(zip(depts["name"], depts["id"]))

st.dataframe(emps[["employee_no", "full_name", "username", "role", "department", "active"]],
             hide_index=True, width="stretch", column_config={
                 "employee_no": "Emp. no.", "full_name": "Name", "username": "Username", "role": "Role",
                 "department": "Department", "active": st.column_config.CheckboxColumn("Active")})

tab_add, tab_edit, tab_depts, tab_import = st.tabs(
    ["Add employee", "Edit employee", "Set departments", "Import from Excel"])
with tab_depts:
    st.caption("Choose a department for each person, then save. Operators need a department to see their department queue, "
               "and tasks list people by department.")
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
            services.set_departments({i: (None if n is None else int(dept_ids_by_name[n])) for i, n in changed.items()})
            st.success("Departments updated.")
            st.rerun()

with tab_import:
    st.caption("Reads only column A (employee number) and column B (name). A header row is skipped. "
               "Employees are added as operators, username = employee number; existing numbers are skipped. "
               "Set each person's password afterwards on the Edit employee tab.")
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
            st.success(f"Added {added}." + (f" Skipped {len(skipped)} already present: {', '.join(skipped)}" if skipped else ""))

with tab_add:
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
                db.run("INSERT INTO employees (full_name, username, password_hash, role, department_id) "
                       "VALUES (:n, :u, :p, :r, :d)",
                       n=name.strip(), u=u, p=auth.hash_password(pw), r=role, d=dept)
                st.rerun()
with tab_edit:
    by_id = emps.set_index("id")
    sel = st.selectbox("Employee", emps["id"], format_func=lambda i: f"{by_id.loc[i, 'full_name']} ({by_id.loc[i, 'username']})")
    row = by_id.loc[sel]
    cur_dept = util.nn(row["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    with st.form("edit_emp"):
        a, b = st.columns(2)
        name = a.text_input("Full name", row["full_name"])
        role = b.selectbox("Role", auth.ROLES, index=auth.ROLES.index(row["role"]), format_func=str.capitalize)
        dept = a.selectbox("Department", dept_ids, index=dept_ids.index(cur_dept) if cur_dept in dept_ids else 0,
                           format_func=dept_name.get)
        new_pw = b.text_input("New password (leave blank to keep the current one)", type="password")
        active = st.checkbox("Active", bool(row["active"]))
        if st.form_submit_button("Save changes", type="primary"):
            me = auth.current_user()["id"]
            if sel == me and (role != "admin" or not active):
                st.error("You cannot change your own role or deactivate your own account.")
            elif new_pw and len(new_pw) < 8:
                st.error("The password must be at least 8 characters.")
            else:
                db.run("UPDATE employees SET full_name=:n, role=:r, department_id=:d, active=:a WHERE id=:i",
                       n=name.strip(), r=role, d=dept, a=active, i=int(sel))
                if new_pw:
                    db.run("UPDATE employees SET password_hash=:p WHERE id=:i",
                           p=auth.hash_password(new_pw), i=int(sel))
                st.rerun()
