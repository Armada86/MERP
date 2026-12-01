import streamlit as st

from merp import db

st.title("🏢 Departments")

depts = db.df("""
    SELECT d.id, d.name, d.description, d.active,
           (SELECT COUNT(*) FROM employees e WHERE e.department_id = d.id AND e.active) AS employees
    FROM departments d ORDER BY d.name""")
st.dataframe(depts.drop(columns="id"), hide_index=True, width="stretch")

c1, c2 = st.columns(2)
with c1:
    st.subheader("Add department")
    with st.form("add_dept", clear_on_submit=True):
        name = st.text_input("Name")
        desc = st.text_input("Description")
        if st.form_submit_button("Add", type="primary"):
            if not name.strip():
                st.error("Name is required.")
            elif name.strip().lower() in depts["name"].str.lower().tolist():
                st.error("A department with that name exists.")
            else:
                db.run("INSERT INTO departments (name, description) VALUES (:n, :d)",
                       n=name.strip(), d=desc.strip() or None)
                st.rerun()
with c2:
    st.subheader("Edit department")
    if depts.empty:
        st.caption("Nothing to edit yet.")
    else:
        sel = st.selectbox("Department", depts["id"], format_func=lambda i: depts.set_index("id").loc[i, "name"])
        row = depts.set_index("id").loc[sel]
        with st.form("edit_dept"):
            name = st.text_input("Name", row["name"])
            desc = st.text_input("Description", row["description"] or "")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save"):
                try:
                    db.run("UPDATE departments SET name=:n, description=:d, active=:a WHERE id=:i",
                           n=name.strip(), d=desc.strip() or None, a=active, i=int(sel))
                    st.rerun()
                except Exception:
                    st.error("Could not save (duplicate name?).")
