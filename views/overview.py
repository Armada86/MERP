from datetime import date

import streamlit as st

from merp import db, services, ui

st.title("Overview")
st.caption("Where every open job stands today.")

jobs = db.df("""
    SELECT j.id, j.job_number, j.title, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    GROUP BY j.id
    ORDER BY CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             j.due_date NULLS LAST, j.id""")
tasks = db.df("""
    SELECT d.name AS department, t.status, COUNT(*) AS n
    FROM tasks t JOIN departments d ON d.id = t.department_id
    JOIN jobs j ON j.id = t.job_id
    WHERE j.status <> 'cancelled' GROUP BY d.name, t.status""")
overdue = db.df("""
    SELECT j.job_number AS job, t.name AS task, d.name AS department, t.due_date AS due, t.status
    FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled' AND t.due_date < CURRENT_DATE
    ORDER BY t.due_date""")
low = db.df("SELECT name, stock_qty, unit FROM raw_materials WHERE active AND stock_qty <= reorder_level ORDER BY name")

count = lambda s: int((jobs["status"] == s).sum())
open_jobs = count("pending") + count("in_progress")
open_tasks = int(tasks.loc[tasks["status"] != "completed", "n"].sum()) if not tasks.empty else 0
n_materials = int(db.scalar("SELECT COUNT(*) FROM raw_materials WHERE active") or 0)
ui.gauge_row([
    ("Not started", count("pending"), open_jobs, "var(--steel)"),       # share of open jobs
    ("In progress", count("in_progress"), open_jobs, "var(--bronze)"),  # share of open jobs
    ("Late tasks", len(overdue), open_tasks, "var(--oxide)"),           # share of open tasks
    ("Low stock", len(low), n_materials, "var(--purple)"),              # share of active materials
])

st.subheader("On the floor now")
floor = services.task_rows("t.status IN ('in_progress', 'paused')")
if floor.empty:
    st.caption("No task is running or paused right now.")
else:
    ui.task_list(floor)

st.subheader("Open jobs")
active = jobs[jobs["status"].isin(["pending", "in_progress"])]
if active.empty:
    st.info("No open jobs. Create one on the Jobs & tasks page.")
else:
    today = date.today()
    rows = []
    for j in active.itertuples():
        late = j.due_date is not None and str(j.due_date) != "NaT" and j.due_date < today
        due = "No due date" if j.due_date is None or str(j.due_date) == "NaT" else f"Due {j.due_date:%b %d}"
        prio = f' <span class="prio">· {ui.PRIORITY_LABEL[j.priority]}</span>' if j.priority in ("high", "urgent") else ""
        rows.append(
            f'<div class="board-row{" is-urgent" if j.priority == "urgent" else ""}">'
            f'<div class="board-no">{ui.e(j.job_number)}</div>'
            f'<div><div class="board-title">{ui.e(j.title)}</div>'
            f'<div class="board-sub"><span class="board-due{" late" if late else ""}">{due}</span>{prio}</div></div>'
            f'<div>{ui.chip(j.status)}</div>'
            f'<div>{ui.temper_bar(int(j.done), int(j.tasks))}'
            f'<div class="board-sub">{int(j.done)} of {int(j.tasks)} task{"" if int(j.tasks) == 1 else "s"} done</div></div>'
            f'</div>')
    st.markdown(f'<div class="board">{"".join(rows)}</div>', unsafe_allow_html=True)

left, right = st.columns(2, gap="large")
with left:
    st.subheader("Open tasks by department")
    open_tasks = tasks[tasks["status"] != "completed"]
    if open_tasks.empty:
        st.caption("No open tasks.")
    else:
        biggest = open_tasks.groupby("department")["n"].sum().max()
        rows = []
        for dept, g in open_tasks.groupby("department"):
            segs = "".join(
                f'<b class="s-{s}" style="flex:{int(n)} 0 0" title="{ui.STATUS_LABEL[s]}: {int(n)}">{int(n)}</b>'
                for s in ("blocked", "in_progress", "paused", "pending") for n in g.loc[g["status"] == s, "n"])
            width = round(100 * g["n"].sum() / biggest)
            rows.append(f'<div class="dept-row"><div>{ui.e(dept)}</div><div class="stack" style="width:{width}%">{segs}</div></div>')
        st.markdown("".join(rows) + '<div class="legend">' + "".join(ui.chip(s) for s in ("pending", "in_progress", "paused", "blocked")) + "</div>",
                    unsafe_allow_html=True)
with right:
    st.subheader("Late tasks")
    if overdue.empty:
        st.caption("Nothing is past its due date.")
    else:
        st.dataframe(overdue.assign(status=overdue["status"].map(ui.STATUS_LABEL)), hide_index=True, width="stretch",
                     column_config={"job": "Job", "task": "Task", "department": "Department", "status": "Status",
                                    "due": st.column_config.DateColumn("Due", format="MMM DD")})
    if not low.empty:
        st.subheader("Low stock")
        st.dataframe(low, hide_index=True, width="stretch",
                     column_config={"name": "Material", "stock_qty": "In stock", "unit": "Unit"})
