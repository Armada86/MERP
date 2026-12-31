import streamlit as st

from merp import db, services, util
from screens import ui

st.title("Departments")
st.caption("What is running in each department. Tap one to see its tasks and people.")

depts = db.df("""
    SELECT d.id, d.name, d.description, d.active,
           (SELECT COUNT(*) FROM employees e JOIN employee_departments ed ON ed.employee_id = e.id WHERE ed.department_id = d.id AND e.active) AS employees,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'in_progress' AND j.status <> 'cancelled') AS running,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status = 'paused' AND j.status <> 'cancelled') AS paused,
           (SELECT COUNT(*) FROM tasks t JOIN jobs j ON j.id = t.job_id
             WHERE t.department_id = d.id AND t.status <> 'completed' AND j.status <> 'cancelled') AS open_tasks
    FROM departments d ORDER BY d.active DESC, d.name""")
depts = depts.assign(state=depts["active"].map({True: "Active", False: "Inactive"}))

dept_id, mode = ui.master_detail(
    "dept", depts, depts["id"],
    [ui.Col("Department", "name", width="1.4fr"),
     ui.Col("Running now", "running", kind="num", fmt="{:.0f}", width="1fr"),
     ui.Col("Paused", "paused", kind="num", fmt="{:.0f}", width=".8fr"),
     ui.Col("Open tasks", "open_tasks", kind="num", fmt="{:.0f}", width="1fr"),
     ui.Col("People", "employees", kind="num", fmt="{:.0f}", width=".8fr"),
     ui.Col("Status", "state", width=".8fr", mobile=False)],
    empty=("No departments yet", "An administrator adds departments in Setups."), back="All departments")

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
            WHERE e.id IN (SELECT ed.employee_id FROM employee_departments ed WHERE ed.department_id = :d) AND e.active ORDER BY e.full_name""", d=dept_id)
        if people.empty:
            ui.empty_state("Nobody is in this department", "An administrator chooses the departments of each person in Setups > Employees.")
        mine_all = services.task_rows(
            "t.status <> 'completed' AND EXISTS (SELECT 1 FROM task_assignments a JOIN employees e ON e.id = a.employee_id "
            "WHERE a.task_id = t.id AND e.id IN (SELECT ed.employee_id FROM employee_departments ed WHERE ed.department_id = :d))", d=dept_id)
        for p in people.itertuples():
            mine = mine_all[mine_all["assignee_ids"].map(lambda ids: p.id in ids).astype(bool)]
            now = mine[mine["status"].isin(["in_progress", "paused"])]
            st.markdown(f"**{p.full_name}** · {len(now)} active, {len(mine) - len(now)} waiting")
            ui.task_list(now)
