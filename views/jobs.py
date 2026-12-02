import pandas as pd
import streamlit as st
from sqlalchemy import text

from merp import auth, db, services, ui, util

user = auth.current_user()
st.title("Jobs & tasks")
st.caption("A job is split into tasks. Select a job to edit it, add tasks and assign operators.")

PRIORITIES = ["low", "normal", "high", "urgent"]
STATUS_ICON = {"pending": ":material/radio_button_unchecked:", "in_progress": ":material/timelapse:",
               "paused": ":material/pause_circle:", "blocked": ":material/block:",
               "completed": ":material/check_circle:", "cancelled": ":material/cancel:"}

depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
mats = db.df("SELECT id, sku, name, unit FROM raw_materials ORDER BY name")
dept_name = dict(zip(depts["id"], depts["name"]))
mat_label = {r.id: f"{r.sku} – {r.name} ({r.unit})" for r in mats.itertuples()}

jobs = db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.title, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    GROUP BY j.id, p.name, c.name ORDER BY (j.status IN ('completed', 'cancelled')), j.created_at DESC""")
view = jobs.assign(
    status=jobs["status"].map(ui.STATUS_LABEL), priority=jobs["priority"].map(ui.PRIORITY_LABEL),
    percent=(100 * jobs["done"] / jobs["tasks"].where(jobs["tasks"] > 0, 1)).round(),
    progress=jobs["done"].astype(str) + "/" + jobs["tasks"].astype(str))
job_id, mode = ui.master_detail(
    "job", view[["job_number", "project", "customer", "title", "status", "priority", "due_date", "percent", "progress"]], jobs["id"],
    {"new": "New job"}, empty="No jobs yet. Create the first one.",
    column_config={
        "job_number": "Job number", "project": "Project", "customer": "Customer", "title": "Title (scope)", "status": "Status", "priority": "Priority",
        "due_date": st.column_config.DateColumn("Due", format="MMM DD, YYYY"),
        "percent": st.column_config.ProgressColumn("Progress", min_value=0, max_value=100, format="%d%%"),
        "progress": "Tasks done"})

all_customers = db.df("SELECT name FROM customers ORDER BY name")["name"].tolist()
all_projects = db.df("SELECT p.name, c.name AS customer FROM projects p JOIN customers c ON c.id = p.customer_id "
                     "ORDER BY p.name")
project_customer = dict(zip(all_projects["name"], all_projects["customer"]))


def job_fields(d: dict | None = None):
    """Job number first; project and customer side by side (a project has one customer); then the scope."""
    d = d or {}
    number = st.text_input("Job number", d.get("job_number", ""), help="Your own job number. It must be unique.")
    c1, c2 = st.columns(2)
    names = all_projects["name"].tolist()
    project = c1.selectbox("Project", names, accept_new_options=True, placeholder="Pick one or type a new project",
                           index=names.index(d["project"]) if d.get("project") in names else None,
                           key=f"jf_project_{d.get('id', 'new')}")
    customer = c2.selectbox("Customer", all_customers, accept_new_options=True, placeholder="Pick one or type a new customer",
                            index=all_customers.index(d["customer"]) if d.get("customer") in all_customers else None,
                            key=f"jf_customer_{d.get('id', 'new')}",
                            help="A customer can have many projects, but a project belongs to one customer. "
                                 "Leave this empty to use the existing project's customer.")
    title = st.text_input("Title", d.get("title", ""), help="The scope of work within the project.")
    return number.strip(), (project or "").strip(), (customer or "").strip(), title.strip()


def check_project(project: str, customer: str) -> str | None:
    if not project:
        return "Choose or enter a project."
    if project not in project_customer and not customer:
        return "Enter the customer for this new project."
    return None


# ---------------------------------------------------------------- new job
if mode == "new":
    ui.detail_header("job", "New job")
    with st.form("new_job", clear_on_submit=True):
        number, project, customer, title = job_fields()
        c1, c2 = st.columns(2)
        priority = c1.selectbox("Priority", PRIORITIES, index=1, format_func=ui.PRIORITY_LABEL.get)
        due = c2.date_input("Due date", value=None)
        desc = st.text_area("Description / drawing refs")
        if st.form_submit_button("Create job", type="primary"):
            err = ("Enter a job number." if not number else "Enter a title (the scope of work)." if not title
                   else check_project(project, customer))
            if not err and number.lower() in jobs["job_number"].astype(str).str.lower().tolist():
                err = "That job number is already used."
            if err:
                st.error(err)
            else:
                try:
                    ui.open_item("job", services.create_job(number, project, customer, title, desc.strip(),
                                                            priority, due, user["id"]))
                    st.toast("Job created. Add its tasks below.")
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))

# ---------------------------------------------------------------- one job
elif job_id is not None:
    job = jobs.set_index("id").loc[job_id]
    ui.detail_header("job", f"{job['job_number']}  {job['title']}")
    h1, h2 = st.columns([4, 1], vertical_alignment="center")
    extra = " · ".join(x for x in [util.nn(job["project"]), util.nn(job["customer"])] if x)
    h1.markdown(f"{ui.chip(job['status'])} &nbsp; {ui.PRIORITY_LABEL[job['priority']]} priority · "
                f"Due {util.nn(job['due_date']) or 'not set'}" + (f" · {ui.e(extra)}" if extra else ""),
                unsafe_allow_html=True)
    with h2:
        if user["role"] != "admin":
            if job["status"] == "cancelled":
                st.caption("Cancelled. Only an administrator can reopen it.")
        elif job["status"] == "cancelled":
            if st.button("Reopen job", width="stretch"):
                with db.get_engine().begin() as conn:
                    conn.execute(text("UPDATE jobs SET status='pending' WHERE id=:j"), {"j": job_id})
                    services.refresh_job_status(conn, job_id)
                st.rerun()
        elif st.button("Cancel job", width="stretch"):
            ui.confirm("Cancel this job?", "Its tasks disappear from operators' lists. You can reopen the job later.",
                       "Yes, cancel the job", lambda: services.cancel_job(int(job_id)),
                       keep_label="No, keep it")

    with st.expander("Edit job details"):
        with st.form(f"edit_job_{job_id}"):
            full = db.df("SELECT description, due_date FROM jobs WHERE id=:j", j=int(job_id)).iloc[0]
            number, project, customer, title = job_fields(
                {"id": int(job_id), "job_number": job["job_number"], "project": util.nn(job["project"]),
                 "customer": util.nn(job["customer"]), "title": job["title"]})
            c1, c2 = st.columns(2)
            priority = c1.selectbox("Priority", PRIORITIES, index=PRIORITIES.index(job["priority"]),
                                    format_func=ui.PRIORITY_LABEL.get)
            due = c2.date_input("Due date", value=None if pd.isna(full["due_date"]) else full["due_date"])
            desc = st.text_area("Description", util.nn(full["description"]) or "")
            if st.form_submit_button("Save changes", type="primary"):
                taken = db.scalar("SELECT 1 FROM jobs WHERE lower(job_number)=lower(:n) AND id<>:j",
                                  n=number, j=int(job_id))
                err = ("Enter a job number." if not number else "Enter a title (the scope of work)." if not title
                       else check_project(project, customer))
                if not err and taken:
                    err = "That job number is already used."
                if err:
                    st.error(err)
                else:
                    try:
                        services.update_job(int(job_id), number, project, customer, title, desc.strip(), priority, due)
                        st.rerun()
                    except ValueError as ex:
                        st.error(str(ex))
        if user["role"] == "admin":
            if st.button("Delete this job", icon=":material/delete:", key=f"deljob_{job_id}"):
                def _delete():
                    db.run("DELETE FROM jobs WHERE id=:j", j=int(job_id))
                    ss = st.session_state
                    ss["job_forced"] = ss["job_mode"] = None
                    ss["job_n"] = ss.get("job_n", 0) + 1
                ui.confirm("Delete this job?", "The job and all of its tasks are permanently removed. "
                           "This cannot be undone.", "Yes, delete the job", _delete, keep_label="No, keep it")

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
        st.info("This job has no tasks yet. Add the first one below.")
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
            b1, b2, _ = st.columns([1, 1, 3])
            if b1.button("Save assignees", key=f"sv_{t.id}", type="primary"):
                services.set_assignments(t.id, picked)
                st.rerun()
            if b2.button("Delete task", key=f"dl_{t.id}", icon=":material/delete:"):
                ui.confirm("Delete this task?", f"“{t.name}” and its timer are permanently removed.",
                           "Yes, delete the task", lambda tid=t.id: services.delete_task(int(tid)),
                           keep_label="No, keep it")
            if t.status == "completed":
                st.caption("This task is finished, so its details can no longer be edited.")
            elif st.toggle("Edit task details", key=f"edt_{t.id}"):
                planned = db.df("SELECT material_id, qty_required FROM task_materials "
                                "WHERE task_id=:t AND added_by IS NULL", t=t.id)
                init = pd.DataFrame({"material": planned["material_id"].map(mat_label),
                                     "qty": planned["qty_required"].astype(float)})
                with st.form(f"edit_task_{t.id}"):
                    name = st.text_input("Task name", t.name)
                    desc = st.text_area("Instructions", util.nn(t.description) or "", height=80)
                    d_ids = depts["id"].tolist()
                    c0, c1, c2, c3 = st.columns(4)
                    dep = c0.selectbox("Department", d_ids, index=d_ids.index(t.department_id) if t.department_id in d_ids else 0,
                                       format_func=dept_name.get)
                    start = c1.date_input("Start date", value=util.nn(t.start_date))
                    due_t = c2.date_input("Due date", value=util.nn(t.due_date))
                    hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5,
                                            value=float(util.nn(t.estimated_hours) or 0))
                    st.caption("Planned materials")
                    mats_ed = st.data_editor(
                        init, num_rows="dynamic", width="stretch", key=f"edit_tm_{t.id}",
                        column_config={"material": st.column_config.SelectboxColumn("Material", options=list(mat_label.values()), required=True),
                                       "qty": st.column_config.NumberColumn("Quantity", min_value=0.001, required=True, format="%.3f")})
                    if st.form_submit_button("Save task", type="primary"):
                        if not name.strip():
                            st.error("Enter a task name.")
                        elif start and due_t and due_t < start:
                            st.error("The due date is before the start date.")
                        else:
                            lt = {v: k for k, v in mat_label.items()}
                            need: dict[int, float] = {}
                            for r in mats_ed.dropna().itertuples():
                                if r.material in lt and r.qty and r.qty > 0:
                                    need[int(lt[r.material])] = need.get(int(lt[r.material]), 0) + float(r.qty)
                            services.update_task(t.id, name.strip(), desc.strip(), int(dep), start, due_t, hours, list(need.items()))
                            st.rerun()

    # ------------------------------------------------------------ add task
    open_key = f"addtask_open_{job_id}"
    if not st.session_state.get(open_key):
        if st.button("Add a task", icon=":material/add:", key=f"addtask_btn_{job_id}"):
            st.session_state[open_key] = True
            st.rerun()
        st.stop()
    t1, t2 = st.columns([5, 1], vertical_alignment="center")
    t1.subheader("Add a task")
    if t2.button("Close", icon=":material/close:", key=f"addtask_close_{job_id}", width="stretch"):
        st.session_state[open_key] = False
        st.rerun()
    n = st.session_state.setdefault("task_form_n", 0)
    if depts.empty:
        st.warning("Add a department on the Departments page before adding tasks.")
        st.stop()
    dept_id = st.selectbox("Department", depts["id"], format_func=dept_name.get, key=f"nt_dept_{n}")
    dept_emps = emps if any_dept else emps[emps["department_id"] == dept_id]
    if dept_emps.empty:
        st.info(f"Nobody is in {dept_name[dept_id]} yet, so there is no one to assign. "
                "Set departments on the Employees page, or turn on 'Allow employees from any department' above. "
                "You can also leave the task unassigned and it will appear in the department queue.")
    with st.form(f"new_task_{n}"):
        name = st.text_input("Task / sub-task name (e.g. Laser cutting)")
        desc = st.text_area("Instructions", height=80)
        c1, c2, c3 = st.columns(3)
        start = c1.date_input("Start date", value=None)
        due_t = c2.date_input("Due date", value=None)
        hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5,
                                help="Drives the progress bar that operators and supervisors see.")
        ops = st.multiselect("Assign operators", dept_emps["id"].tolist(), format_func=person,
                             help="Optional. Unassigned tasks appear in the department queue.")
        st.caption("Materials needed")
        mat_rows = st.data_editor(
            pd.DataFrame({"material": pd.Series(dtype="object"), "qty": pd.Series(dtype="float")}),
            num_rows="dynamic", width="stretch", key=f"nt_mats_{n}",
            column_config={
                "material": st.column_config.SelectboxColumn("Material", options=list(mat_label.values()), required=True),
                "qty": st.column_config.NumberColumn("Quantity", min_value=0.001, required=True, format="%.3f"),
            })
        if st.form_submit_button("Add task", type="primary"):
            if not name.strip():
                st.error("Enter a task name.")
            elif start and due_t and due_t < start:
                st.error("The due date is before the start date.")
            else:
                label_to_id = {v: k for k, v in mat_label.items()}
                need: dict[int, float] = {}
                for r in mat_rows.dropna().itertuples():
                    if r.material in label_to_id and r.qty and r.qty > 0:
                        mid = int(label_to_id[r.material])
                        need[mid] = need.get(mid, 0) + float(r.qty)
                services.add_task(job_id, name.strip(), desc.strip(), int(dept_id), start, due_t,
                                  hours, [int(o) for o in ops], list(need.items()))
                st.session_state["task_form_n"] = n + 1
                st.session_state[open_key] = False
                st.toast("Task added.")
                st.rerun()
