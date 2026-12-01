import streamlit as st

from merp import db

st.title("📊 Overview")

jobs = db.df("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")
tasks = db.df("""
    SELECT d.name AS department, t.status, COUNT(*) AS n
    FROM tasks t JOIN departments d ON d.id = t.department_id GROUP BY d.name, t.status""")
overdue = db.df("""
    SELECT j.job_number, t.name AS task, d.name AS department, t.due_date, t.status
    FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled' AND t.due_date < CURRENT_DATE
    ORDER BY t.due_date""")
low = db.scalar("SELECT COUNT(*) FROM raw_materials WHERE active AND stock_qty <= reorder_level")

n = lambda s: int(jobs.loc[jobs["status"] == s, "n"].sum())
c = st.columns(5)
c[0].metric("Pending jobs", n("pending"))
c[1].metric("In progress", n("in_progress"))
c[2].metric("Completed", n("completed"))
c[3].metric("Overdue tasks", len(overdue))
c[4].metric("Low-stock materials", low)

st.subheader("Open tasks by department")
open_tasks = tasks[tasks["status"] != "completed"]
if open_tasks.empty:
    st.caption("No open tasks.")
else:
    st.bar_chart(open_tasks.pivot_table(index="department", columns="status", values="n", aggfunc="sum").fillna(0))

st.subheader("Overdue tasks")
if overdue.empty:
    st.caption("Nothing overdue 🎉")
else:
    st.dataframe(overdue, hide_index=True, width="stretch")
