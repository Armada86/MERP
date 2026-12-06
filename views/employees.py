import pandas as pd
import streamlit as st

from merp import db, services, ui, util

st.title("Employees")
st.caption("Who is working on what. Tap a person to see their tasks.")

emps = db.df("""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id,
           d.name AS department, e.active
    FROM employees e LEFT JOIN departments d ON d.id = e.department_id
    WHERE e.shop_floor
    ORDER BY e.active DESC, e.full_name""")
dept_name = dict(zip(*[db.df("SELECT id, name FROM departments")[c] for c in ("id", "name")])) | {None: "No department"}

busy = db.df("""
    SELECT a.employee_id AS id, COUNT(*) FILTER (WHERE t.status = 'in_progress') AS running,
           COUNT(*) FILTER (WHERE t.status = 'paused') AS paused,
           COUNT(*) FILTER (WHERE t.status NOT IN ('in_progress', 'paused', 'completed')) AS waiting,
           string_agg(t.name, ', ' ORDER BY t.name) FILTER (WHERE t.status = 'in_progress') AS working_on
    FROM task_assignments a JOIN tasks t ON t.id = a.task_id JOIN jobs j ON j.id = t.job_id
    WHERE j.status <> 'cancelled' GROUP BY a.employee_id""").set_index("id")
table = emps.assign(
    role_label=emps["role"].str.capitalize(),
    working_on=emps["id"].map(busy["working_on"]),
    running=emps["id"].map(busy["running"]).fillna(0).astype(int),
    paused=emps["id"].map(busy["paused"]).fillna(0).astype(int),
    waiting=emps["id"].map(busy["waiting"]).fillna(0).astype(int),
    state=emps["active"].map({True: "Active", False: "Inactive"}))


def working(r):
    w = util.nn(r["working_on"])
    return ui.e(w) if w else '<span class="il-sub">Not running anything</span>'


def counts(r):
    return (f'{r["running"]} running · {r["paused"]} paused · {r["waiting"]} waiting')


emp_id, mode = ui.master_detail(
    "emp", table, emps["id"],
    [ui.Col("Name", "full_name", width="1.3fr"), ui.Col("Role", "role_label", width=".8fr"),
     ui.Col("Department", "department", width="1fr"),
     ui.Col("Working on", kind="html", fmt=working, width="1.6fr", wide=True),
     ui.Col("Tasks", kind="html", fmt=counts, width="1.5fr", mobile=False),
     ui.Col("Status", "state", width=".7fr", mobile=False)],
    empty=("No employees yet", "An administrator adds people in Setups."), back="All employees")

if emp_id is not None:
    row = emps.set_index("id").loc[emp_id]
    cur_dept = util.nn(row["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    ui.detail_header("emp", row["full_name"],
                     f"{row['role'].capitalize()} · {dept_name.get(cur_dept, 'No department')}"
                     + ("" if row["active"] else " · Inactive"),
                     edit_area="Employees", item_id=emp_id)
    rows = services.task_rows("t.id IN (SELECT task_id FROM task_assignments WHERE employee_id = :e)", e=emp_id)
    open_rows, done = rows[rows["status"] != "completed"], rows[rows["status"] == "completed"]
    n_run, n_pause = (open_rows["status"] == "in_progress").sum(), (open_rows["status"] == "paused").sum()
    st.markdown(f"**{n_run} running · {n_pause} paused · {len(open_rows) - n_run - n_pause} waiting · {len(done)} done**")
    if open_rows.empty:
        ui.empty_state("No open tasks", "Assign this person to a task on the Jobs & tasks page.")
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
