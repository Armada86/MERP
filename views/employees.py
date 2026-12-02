import pandas as pd
import streamlit as st

from merp import auth, db, services, util

st.title("👷 Employees")

emps = db.df("""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id, d.name AS department, e.active
    FROM employees e LEFT JOIN departments d ON d.id = e.department_id
    ORDER BY e.active DESC, e.full_name""")
depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
dept_ids = [None] + depts["id"].tolist()
dept_name = dict(zip(depts["id"], depts["name"])) | {None: "— none —"}

st.dataframe(emps[["employee_no", "full_name", "username", "role", "department", "active"]],
             hide_index=True, width="stretch")

with st.expander("📥 Import employees from Excel"):
    st.caption("Reads only column A (employee number) and column B (name). A header row is skipped. "
               "Employees are added as operators, username = employee number; existing numbers are skipped. "
               "Set each person's password afterwards with **Edit employee**.")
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

c1, c2 = st.columns(2)
with c1:
    st.subheader("Add employee")
    with st.form("add_emp", clear_on_submit=True):
        name = st.text_input("Full name")
        username = st.text_input("Username")
        pw = st.text_input("Initial password (min 8)", type="password")
        role = st.selectbox("Role", auth.ROLES, index=2)
        dept = st.selectbox("Department", dept_ids, format_func=dept_name.get)
        if st.form_submit_button("Add", type="primary"):
            u = username.strip().lower()
            if not (name.strip() and u):
                st.error("Name and username are required.")
            elif len(pw) < 8:
                st.error("Password must be at least 8 characters.")
            elif u in emps["username"].tolist():
                st.error("Username already taken.")
            else:
                db.run("INSERT INTO employees (full_name, username, password_hash, role, department_id) "
                       "VALUES (:n, :u, :p, :r, :d)",
                       n=name.strip(), u=u, p=auth.hash_password(pw), r=role, d=dept)
                st.rerun()
with c2:
    st.subheader("Edit employee")
    by_id = emps.set_index("id")
    sel = st.selectbox("Employee", emps["id"], format_func=lambda i: f"{by_id.loc[i, 'full_name']} ({by_id.loc[i, 'username']})")
    row = by_id.loc[sel]
    cur_dept = util.nn(row["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    with st.form("edit_emp"):
        name = st.text_input("Full name", row["full_name"])
        role = st.selectbox("Role", auth.ROLES, index=auth.ROLES.index(row["role"]))
        dept = st.selectbox("Department", dept_ids, index=dept_ids.index(cur_dept) if cur_dept in dept_ids else 0,
                            format_func=dept_name.get)
        active = st.checkbox("Active", bool(row["active"]))
        new_pw = st.text_input("Reset password (leave blank to keep)", type="password")
        if st.form_submit_button("Save"):
            me = auth.current_user()["id"]
            if sel == me and (role != "admin" or not active):
                st.error("You can't demote or deactivate your own account.")
            elif new_pw and len(new_pw) < 8:
                st.error("Password must be at least 8 characters.")
            else:
                db.run("UPDATE employees SET full_name=:n, role=:r, department_id=:d, active=:a WHERE id=:i",
                       n=name.strip(), r=role, d=dept, a=active, i=int(sel))
                if new_pw:
                    db.run("UPDATE employees SET password_hash=:p WHERE id=:i",
                           p=auth.hash_password(new_pw), i=int(sel))
                st.rerun()
