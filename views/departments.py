import streamlit as st

from merp import db, util

st.title("Departments")
st.caption("Each task goes to one department. Operators see their department's unassigned tasks.")

depts = db.df("""
    SELECT d.id, d.name, d.description, d.active,
           (SELECT COUNT(*) FROM employees e WHERE e.department_id = d.id AND e.active) AS employees
    FROM departments d ORDER BY d.name""")
st.dataframe(depts.drop(columns="id"), hide_index=True, width="stretch", column_config={
    "name": "Department", "description": "Description", "active": st.column_config.CheckboxColumn("Active"),
    "employees": "Active employees"})

tab_add, tab_edit = st.tabs(["Add department", "Edit department"])
with tab_add:
    with st.form("add_dept", clear_on_submit=True):
        name = st.text_input("Name")
        desc = st.text_input("Description")
        if st.form_submit_button("Add department", type="primary"):
            if not name.strip():
                st.error("Enter a department name.")
            elif name.strip().lower() in depts["name"].str.lower().tolist():
                st.error("A department with that name already exists.")
            else:
                db.run("INSERT INTO departments (name, description) VALUES (:n, :d)",
                       n=name.strip(), d=desc.strip() or None)
                st.rerun()
with tab_edit:
    if depts.empty:
        st.caption("Add a department first, then edit it here.")
    else:
        sel = st.selectbox("Department", depts["id"], format_func=lambda i: depts.set_index("id").loc[i, "name"])
        row = depts.set_index("id").loc[sel]
        with st.form("edit_dept"):
            name = st.text_input("Name", row["name"])
            desc = st.text_input("Description", util.nn(row["description"]) or "")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    db.run("UPDATE departments SET name=:n, description=:d, active=:a WHERE id=:i",
                           n=name.strip(), d=desc.strip() or None, a=active, i=int(sel))
                    st.rerun()
                except Exception:
                    st.error("Could not save (duplicate name?).")
