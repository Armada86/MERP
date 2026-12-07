import pandas as pd
import streamlit as st

from merp import db, ui, util

st.title("Reports")
st.caption("Numbers taken from the task clocks. More reports will be added here.")

tab_hours, = st.tabs(["Man-hours per job"])

# One row per task: the clock of a task runs while it is In progress, so a running task is counted up to this moment.
# Man-hours = clock hours x the people assigned to the task (a task nobody is assigned to counts as one person).
tasks = db.df("""
    SELECT t.id, t.job_id, t.sequence, t.name AS task, t.status, t.estimated_hours,
           d.name AS department,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 / 3600 AS clock_h,
           (SELECT COUNT(*) FROM task_assignments a WHERE a.task_id = t.id) AS people_n,
           COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name)
                     FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                     WHERE a.task_id = t.id), '') AS people
    FROM tasks t JOIN departments d ON d.id = t.department_id""")
tasks["man_h"] = tasks["clock_h"] * tasks["people_n"].clip(lower=1)

jobs = db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.title, j.status
    FROM jobs j LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    ORDER BY j.created_at DESC""")
per_job = tasks.groupby("job_id").agg(tasks=("id", "count"), clock_h=("clock_h", "sum"), man_h=("man_h", "sum"),
                                      est_h=("estimated_hours", lambda s: s.astype(float).sum()))
jobs = jobs.join(per_job, on="id")
jobs[["tasks", "clock_h", "man_h", "est_h"]] = jobs[["tasks", "clock_h", "man_h", "est_h"]].fillna(0)
jobs = jobs.sort_values(["man_h", "id"], ascending=[False, False]).reset_index(drop=True)


def hours(v: float) -> str:
    return f"{v:,.2f} h"


with tab_hours:
    key = "rep_hours"
    if not ui.in_detail(key):
        exp = float(jobs["est_h"].sum())
        ui.gauge_row([("Man-hours, all jobs", float(jobs["man_h"].sum()), exp), ("Clock hours, all jobs", float(jobs["clock_h"].sum()), exp)])
        st.caption("The dials compare the hours worked with the **expected hours**, which are the hours given to the tasks. The needle is in the green "
                   "while the work is within them, turns orange as it gets close, and ends in the red when it goes over (the tick is 100%). "
                   "**Clock hours** are the time the task clocks have run. **Man-hours** are the clock hours times the people assigned to "
                   "the task (a task with nobody assigned counts as one person). Tasks that are running now are counted up to this moment. "
                   "Tap a job to see its tasks.")
    job_id, _ = ui.master_detail(
        key, jobs, jobs["id"],
        [ui.Col("Job number", "job_number", width="0.9fr"), ui.Col("Project", "project", width="1.2fr"),
         ui.Col("Title", "title", width="1.4fr"),
         ui.Col("Status", "status", kind="chip", width="0.95fr"),
         ui.Col("Tasks", "tasks", kind="num", fmt="{:.0f}", width="0.6fr", mobile=False),
         ui.Col("Man-hours", "man_h", kind="html", fmt=lambda r: f'<b>{hours(r["man_h"])}</b>', width="1fr"),
         ui.Col("Clock hours", "clock_h", kind="html", fmt=lambda r: hours(r["clock_h"]), width="1fr", mobile=False),
         ui.Col("Estimated", "est_h", kind="html", fmt=lambda r: hours(r["est_h"]) if r["est_h"] else "", width="1fr", mobile=False)],
        empty=("No jobs yet", "Jobs show up here when they are added on the Jobs & tasks page."), back="All jobs")

    if job_id is not None:
        row = jobs.set_index("id").loc[job_id]
        ui.detail_header(key, f'{row["job_number"] or "Job"} · {row["title"]}', util.nn(row["project"]))
        mine = tasks[tasks["job_id"] == job_id].sort_values("sequence")
        ui.gauge_row([("Man-hours", float(row["man_h"]), float(row["est_h"])), ("Clock hours", float(row["clock_h"]), float(row["est_h"]))])
        if mine.empty:
            ui.empty_state("No tasks in this job", "Add tasks on the Jobs & tasks page.")
        else:
            by_dept = mine.groupby("department")["man_h"].sum().sort_values(ascending=False)
            st.markdown("**By department**")
            ui.item_list(f"{key}_dept", by_dept.rename("man_h").reset_index().assign(id=lambda d: d.index),
                         pd.Series(range(len(by_dept))),
                         [ui.Col("Department", "department", width="2fr"),
                          ui.Col("Man-hours", "man_h", kind="html", fmt=lambda r: hours(r["man_h"]), width="1fr")],
                         ("", ""), search=False)
            st.markdown("**Tasks**")
            ui.item_list(f"{key}_tasks", mine, mine["id"],
                         [ui.Col("Task", "task", width="1.6fr"), ui.Col("Department", "department", width="1.2fr"),
                          ui.Col("Status", "status", kind="chip", width="0.9fr"),
                          ui.Col("People", "people", width="1.4fr", mobile=False),
                          ui.Col("Clock hours", "clock_h", kind="html", fmt=lambda r: hours(r["clock_h"]), width="1fr", mobile=False),
                          ui.Col("Man-hours", "man_h", kind="html", fmt=lambda r: f'<b>{hours(r["man_h"])}</b>', width="1fr")],
                         ("", ""), search=False)
