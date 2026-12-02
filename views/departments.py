import streamlit as st

from merp import db, services, ui, util

st.title("Departments")
st.caption("What is running in each department. Select one to see its tasks. Administrators add and rename departments in Setups.")

depts = db.df("""
    SELECT d.id, d.name, d.description, d.active,
           (SELECT COUNT(*) FROM employees e WHERE e.department_id = d.id AND e.active) AS employees,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'in_progress' AND j.status <> 'cancelled') AS running,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'paused' AND j.status <> 'cancelled') AS paused,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status <> 'completed' AND j.status <> 'cancelled') AS open_tasks
    FROM departments d ORDER BY d.name""")

dept_id, mode = ui.master_detail(
    "dept", depts[["name", "employees", "running", "paused", "open_tasks", "active"]], depts["id"],
    {}, empty="No departments yet. Add the first one.",
    column_config={"name": "Department", "employees": "Active employees", "running": "Running now", "paused": "Paused",
                   "open_tasks": "Open tasks", "active": st.column_config.CheckboxColumn("Active")})

if dept_id is not None:
    row = depts.set_index("id").loc[dept_id]
    ui.detail_header("dept", row["name"], util.nn(row["description"]), edit_area="Departments", item_id=dept_id)
    tab_run, tab_people = st.tabs(["Tasks in this department", "People"])

    open_rows = services.task_rows("t.department_id = :d AND t.status <> 'completed'", d=dept_id)
    with tab_run:
        active = open_rows[open_rows["status"].isin(["in_progress", "paused"])]
        waiting = open_rows[~open_rows["status"].isin(["in_progress", "paused"])]
        st.markdown(f"**Running or paused ({len(active)})**")
        if active.empty:
            st.caption("Nothing is running or paused in this department.")
        ui.task_list(active)
        st.markdown(f"**Waiting ({len(waiting)})**")
        if waiting.empty:
            st.caption("No other open tasks.")
        ui.task_list(waiting)

    with tab_people:
        people = db.df("""
            SELECT e.id, e.full_name, e.role FROM employees e
            WHERE e.department_id = :d AND e.active ORDER BY e.full_name""", d=dept_id)
        if people.empty:
            st.info("Nobody is in this department yet. An administrator can assign people in Setups.")
        mine_all = services.task_rows(
            "t.status <> 'completed' AND EXISTS (SELECT 1 FROM task_assignments a JOIN employees e ON e.id = a.employee_id "
            "WHERE a.task_id = t.id AND e.department_id = :d)", d=dept_id)
        for p in people.itertuples():
            mine = mine_all[mine_all["assignee_ids"].map(lambda ids: p.id in ids).astype(bool)]
            now = mine[mine["status"].isin(["in_progress", "paused"])]
            st.markdown(f"**{p.full_name}** · {len(now)} active, {len(mine) - len(now)} waiting")
            ui.task_list(now)
