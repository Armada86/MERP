import pandas as pd
import streamlit as st

from merp import db, services, ui, util

st.title("Reports")
st.caption("Numbers taken from the task clocks. More reports will be added here.")

tab_hours, tab_mat = st.tabs(["Man-hours per job", "Material consumption"])

# One row per task: the clock of a task runs while it is In progress, so a running task is counted up to this moment.
# Man-hours = the time each person was on the task's clock (a task started from the Jobs page with nobody assigned counts as one person).
tasks = db.df(f"""
    SELECT t.id, t.job_id, t.sequence, t.name AS task, t.status, t.estimated_hours,
           d.name AS department,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 / 3600 AS clock_h,
           {services.MAN_HOURS_SQL} AS man_h,
           COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name)
                     FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                     WHERE a.task_id = t.id), '') AS people
    FROM tasks t JOIN departments d ON d.id = t.department_id""")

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
                   "**Clock hours** are the time the task clocks have run. **Man-hours** add up the time each person was on a task's clock "
                   "(two people for an hour are two man-hours). Time counted before people clocked themselves is kept as it was: clock hours times the "
                   "people assigned. Tasks that are running now are counted up to this moment. Tap a job to see its tasks and who worked on them.")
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
    if job_id is None and not jobs.empty:
        ui.export_buttons(pd.DataFrame({
            "Job number": jobs["job_number"], "Project": jobs["project"], "Customer": jobs["customer"], "Title": jobs["title"],
            "Status": jobs["status"].map(ui.STATUS_LABEL), "Tasks": jobs["tasks"].astype(int), "Man-hours": jobs["man_h"].round(2),
            "Clock hours": jobs["clock_h"].round(2), "Estimated hours": jobs["est_h"].round(2)}), "man-hours-per-job", "exp_jobs", "Man-hours per job")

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
            st.markdown("**Who worked on it**")
            who = db.df("""
                SELECT COALESCE(p.full_name, 'Not named') AS who,
                       SUM(EXTRACT(EPOCH FROM COALESCE(e.ended_at, now()) - e.started_at))::float8 / 3600 AS h
                FROM time_entries e JOIN tasks t ON t.id = e.task_id LEFT JOIN employees p ON p.id = e.employee_id
                WHERE t.job_id = :j GROUP BY 1 ORDER BY h DESC""", j=int(job_id))
            legacy = float(mine["man_h"].sum()) - float(who["h"].sum())        # what is not in the per-person rows: time counted before people clocked themselves
            if legacy > 0.005:
                who = pd.concat([who, pd.DataFrame({"who": ["Before people clocked themselves (estimate)"], "h": [legacy]})], ignore_index=True)
            if who.empty:
                st.caption("No time recorded yet.")
            else:
                ui.item_list(f"{key}_who", who.assign(id=lambda d: d.index), pd.Series(range(len(who))),
                             [ui.Col("Person", "who", width="2fr"), ui.Col("Hours", "h", kind="html", fmt=lambda r: hours(r["h"]), width="1fr")],
                             ("", ""), search=False)
            st.markdown("**Tasks**")
            ui.item_list(f"{key}_tasks", mine, mine["id"],
                         [ui.Col("Task", "task", width="1.6fr"), ui.Col("Department", "department", width="1.2fr"),
                          ui.Col("Status", "status", kind="chip", width="0.9fr"),
                          ui.Col("People", "people", width="1.4fr", mobile=False),
                          ui.Col("Clock hours", "clock_h", kind="html", fmt=lambda r: hours(r["clock_h"]), width="1fr", mobile=False),
                          ui.Col("Man-hours", "man_h", kind="html", fmt=lambda r: f'<b>{hours(r["man_h"])}</b>', width="1fr")],
                         ("", ""), search=False)
            ui.export_buttons(pd.DataFrame({
                "Task": mine["task"], "Department": mine["department"], "Status": mine["status"].map(ui.STATUS_LABEL), "People assigned": mine["people"],
                "Clock hours": mine["clock_h"].round(2), "Man-hours": mine["man_h"].round(2), "Estimated hours": mine["estimated_hours"].astype(float).round(2)}),
                f"job-{row['job_number'] or job_id}-tasks", "exp_job_tasks", "Tasks")


# ------------------------------------------------------------------------------ material consumption
# Expected = the quantity planned on the task (rows nobody added by hand). Used = what the operator wrote down when finishing the task,
# planned and added materials together. Only finished tasks count: the "used" figure does not exist before that.
mats = db.df("""
    SELECT m.id, m.name, m.unit,
           COALESCE(SUM(tm.qty_required) FILTER (WHERE tm.added_by IS NULL), 0)::float8 AS expected,
           COALESCE(SUM(tm.qty_used), 0)::float8 AS used,
           COALESCE(SUM(tm.qty_used) FILTER (WHERE tm.added_by IS NOT NULL), 0)::float8 AS extra,
           COUNT(DISTINCT tm.task_id) AS tasks
    FROM task_materials tm JOIN tasks t ON t.id = tm.task_id AND t.status = 'completed'
    JOIN raw_materials m ON m.id = tm.material_id
    GROUP BY m.id, m.name, m.unit ORDER BY m.name""")
mats["over"] = mats["used"] - mats["expected"]
mats["ratio"] = mats["used"] / mats["expected"].where(mats["expected"] > 0)


def qty(v: float, unit: str) -> str:
    return f"{v:,.2f} {unit}"


with tab_mat:
    mkey = "rep_mat"
    if not ui.in_detail(mkey):
        n_over = int((mats["over"] > 1e-9).sum())
        ui.tile_row([("Materials used", len(mats), "finished tasks", "var(--bronze)", "var(--muted)"),
                     ("Over expected", n_over, "Check" if n_over else "None", "var(--oxide)" if n_over else "var(--line)",
                      "var(--oxide)" if n_over else "var(--muted)")])
        st.caption("**Expected** is the quantity planned on the tasks. **Used** is what was written down when each task was finished, including "
                   "material an operator added that was not planned. Only finished tasks count. The bar is full at 150% of the expected "
                   "quantity and the tick is 100%: green while within it, orange close to it, red over it. Tap a material to see the tasks.")
    if not ui.in_detail(mkey) and not mats.empty:
        ui.export_buttons(pd.DataFrame({"Material": mats["name"], "Unit": mats["unit"], "Expected": mats["expected"].round(3), "Used": mats["used"].round(3),
                                        "Over / under": mats["over"].round(3), "Finished tasks": mats["tasks"].astype(int)}),
                          "material-consumption", "exp_mats", "Material consumption")
    mat_id, _ = ui.master_detail(
        mkey, mats, mats["id"],
        [ui.Col("Material", "name", width="1.4fr"),
         ui.Col("Expected", kind="html", fmt=lambda r: qty(r["expected"], r["unit"]), width="1fr"),
         ui.Col("Used", kind="html", fmt=lambda r: f'<b>{qty(r["used"], r["unit"])}</b>', width="1fr"),
         ui.Col("Over / under", kind="html", fmt=lambda r: f'{r["over"]:+,.2f} {r["unit"]}', width="1fr", mobile=False),
         ui.Col("Used vs expected", kind="html", fmt=lambda r: ui.ratio_bar(r["used"], r["expected"]), width="1.3fr", wide=True)],
        empty=("No material used yet", "Material consumption shows up here once tasks with materials are finished."), back="All materials")

    if mat_id is not None:
        row = mats.set_index("id").loc[mat_id]
        ui.detail_header(mkey, f'{row["name"]}', f'Unit: {row["unit"]}')
        ui.gauge_row([("Used", float(row["used"]), float(row["expected"]))], unit=row["unit"])
        lines = db.df("""
            SELECT tm.id, j.job_number, j.title AS job, t.name AS task, tm.added_by IS NOT NULL AS added,
                   tm.qty_required::float8 AS planned, COALESCE(tm.qty_used, 0)::float8 AS used
            FROM task_materials tm JOIN tasks t ON t.id = tm.task_id AND t.status = 'completed'
            JOIN jobs j ON j.id = t.job_id
            WHERE tm.material_id = :m ORDER BY t.completed_at DESC, tm.id""", m=int(mat_id))
        unit = row["unit"]
        ui.item_list(f"{mkey}_lines", lines, lines["id"],
                     [ui.Col("Job", "job_number", width="0.9fr"), ui.Col("Task", "task", width="1.2fr"),
                      ui.Col("Expected", kind="html", fmt=lambda r: "added by operator" if r["added"] else qty(r["planned"], unit), width="1fr"),
                      ui.Col("Used", kind="html", fmt=lambda r: f'<b>{qty(r["used"], unit)}</b>', width="1fr")],
                     ("No finished tasks", ""), search=False)
