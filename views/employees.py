import pandas as pd
import streamlit as st

from merp import auth, db, services, ui, util

st.title("Employees")
st.caption("Who is working on what. Select an employee to see their tasks. Administrators add and change people in Setups.")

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
    "emp", table, emps["id"], {},
    empty="No employees yet. Add the first one.",
    column_config={"employee_no": "Emp. no.", "full_name": "Name", "role": "Role", "department": "Department",
                   "running": "Running", "paused": "Paused", "waiting": "Waiting", "active": st.column_config.CheckboxColumn("Active")})

# ------------------------------------------------------------------ one employee
if emp_id is not None:
    row = emps.set_index("id").loc[emp_id]
    cur_dept = util.nn(row["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    ui.detail_header("emp", row["full_name"],
                     f"{row['role'].capitalize()} · {dept_name.get(cur_dept, 'No department')}"
                     + ("" if row["active"] else " · Inactive"),
                     edit_area="Employees", item_id=emp_id)
    if True:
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
