import streamlit as st
from sqlalchemy import text

from merp import auth, db, services, ui, util

user = auth.current_user()
st.title("Jobs & tasks")
st.caption("Progress of every job. Select a job to assign operators, or cancel or reopen it. Create jobs and edit tasks in Setups.")

PRIORITIES = ["low", "normal", "high", "urgent"]
STATUS_ICON = {"pending": ":material/radio_button_unchecked:", "in_progress": ":material/timelapse:",
               "paused": ":material/pause_circle:", "blocked": ":material/block:",
               "completed": ":material/check_circle:", "cancelled": ":material/cancel:"}

depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
mats = db.df("SELECT id, sku, name, unit FROM raw_materials WHERE active ORDER BY name")
dept_name = dict(zip(depts["id"], depts["name"]))
mat_label = {r.id: f"{r.sku} – {r.name} ({r.unit})" for r in mats.itertuples()}

jobs = db.df("""
    SELECT j.id, j.job_number, j.title, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    GROUP BY j.id ORDER BY (j.status IN ('completed', 'cancelled')), j.created_at DESC""")
view = jobs.assign(
    status=jobs["status"].map(ui.STATUS_LABEL), priority=jobs["priority"].map(ui.PRIORITY_LABEL),
    percent=(100 * jobs["done"] / jobs["tasks"].where(jobs["tasks"] > 0, 1)).round(),
    progress=jobs["done"].astype(str) + "/" + jobs["tasks"].astype(str))
job_id, mode = ui.master_detail(
    "job", view[["job_number", "title", "status", "priority", "due_date", "percent", "progress"]], jobs["id"],
    {}, empty="No jobs yet. Create the first one.",
    column_config={
        "job_number": "Job", "title": "Title", "status": "Status", "priority": "Priority",
        "due_date": st.column_config.DateColumn("Due", format="MMM DD, YYYY"),
        "percent": st.column_config.ProgressColumn("Progress", min_value=0, max_value=100, format="%d%%"),
        "progress": "Tasks done"})

# ---------------------------------------------------------------- one job
if job_id is not None:
    job = jobs.set_index("id").loc[job_id]
    ui.detail_header("job", f"{job['job_number']}  {job['title']}", edit_area="Jobs & tasks", item_id=job_id)
    h1, h2 = st.columns([4, 1], vertical_alignment="center")
    h1.markdown(f"{ui.chip(job['status'])} &nbsp; {ui.PRIORITY_LABEL[job['priority']]} priority · "
                f"Due {util.nn(job['due_date']) or 'not set'}", unsafe_allow_html=True)
    with h2:
        if job["status"] == "cancelled":
            if st.button("Reopen job", width="stretch"):
                with db.get_engine().begin() as conn:
                    conn.execute(text("UPDATE jobs SET status='pending' WHERE id=:j"), {"j": job_id})
                    services.refresh_job_status(conn, job_id)
                st.rerun()
        elif st.button("Cancel job", width="stretch"):
            ui.confirm("Cancel this job?", "Its tasks disappear from operators' lists. You can reopen the job later.",
                       "Yes, cancel the job", lambda: services.cancel_job(int(job_id)),
                       keep_label="No, keep it")

    # ------------------------------------------------------------ tasks of the job
    st.subheader("Tasks")
    tasks = db.df("""
        SELECT t.*, d.name AS department,
               (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
               (t.run_started_at IS NOT NULL) AS running,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids
        FROM tasks t JOIN departments d ON d.id = t.department_id
        WHERE t.job_id = :j ORDER BY t.sequence""", j=job_id)
    emps = db.df("SELECT id, full_name, role, department_id FROM employees WHERE active ORDER BY full_name")
    emp_name = dict(zip(emps["id"], emps["full_name"]))
    emp_dept = dict(zip(emps["id"], emps["department_id"].map(dept_name)))
    any_dept = st.toggle("Allow employees from any department when assigning", key="any_dept",
                         help="By default only people in the task's department are listed.")

    def person(i):
        d = util.nn(emp_dept.get(i)) or "no department"
        return f"{emp_name.get(i, f'#{i} (inactive)')} ({d})"

    if tasks.empty:
        st.info("This job has no tasks yet. Add them in Setups.")
    for t in tasks.itertuples():
        with st.expander(f"**{t.sequence}.** {t.name}  ·  {t.department}  ·  {ui.STATUS_LABEL[t.status]}",
                         icon=STATUS_ICON[t.status]):
            st.write(util.nn(t.description) or "_No instructions_")
            st.caption(f"Start {util.nn(t.start_date) or 'not set'}, due {util.nn(t.due_date) or 'not set'}. "
                       f"Time allocated: {str(util.nn(t.estimated_hours)) + ' h' if util.nn(t.estimated_hours) else 'not set'}.")
            if t.status != "pending" or t.elapsed_seconds:
                ui.timer(t.elapsed_seconds, t.estimated_hours, t.status, bool(t.running))
            tm = db.df("""SELECT m.sku, m.name, m.unit, tm.qty_required, tm.qty_used,
                                 CASE WHEN tm.added_by IS NULL THEN 'Planned' ELSE 'Operator' END AS source
                          FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
                          WHERE tm.task_id = :t ORDER BY m.name""", t=t.id)
            if not tm.empty:
                st.dataframe(tm, hide_index=True, width="stretch", column_config={
                    "sku": "SKU", "name": "Material", "unit": "Unit",
                    "qty_required": "Required", "qty_used": "Used", "source": "Added by"})

            eligible = (emps["id"] if any_dept else emps[emps["department_id"] == t.department_id]["id"]).tolist()
            current = [int(e) for e in t.assignee_ids]
            options = list(dict.fromkeys(eligible + current))
            picked = st.multiselect("Assigned to", options, default=current, key=f"asg_{t.id}",
                                    format_func=person,
                                    help="Leave empty to put the task in the department queue.")
            if st.button("Save assignees", key=f"sv_{t.id}", type="primary"):
                services.set_assignments(t.id, picked)
                st.rerun()
