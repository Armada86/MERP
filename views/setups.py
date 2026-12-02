"""Setups: where employees, departments, materials, jobs and tasks are created and changed.
The other pages show status and handle day-to-day actions."""
import pandas as pd
import streamlit as st

from merp import auth, db, services, ui, util

user = auth.current_user()
st.title("Setups")
st.caption("Create and change employees, departments, materials, jobs and tasks. "
           "Live status and day-to-day actions are on the other pages.")

PRIORITIES = ["low", "normal", "high", "urgent"]
areas = ui.SETUP_AREAS[user["role"]]
ss = st.session_state
pref = ss.pop("_setups_area_pref", None)          # set by "Edit in Setups" on the status pages
if pref in areas:
    ss["setups_area"] = pref
area = st.segmented_control("Area", areas, default=None if "setups_area" in ss else areas[0],
                            key="setups_area", label_visibility="collapsed") or areas[0]


# =============================================================================== Employees
def employees_area():
    emps = db.df("""
        SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id,
               d.name AS department, e.active
        FROM employees e LEFT JOIN departments d ON d.id = e.department_id
        ORDER BY e.active DESC, e.full_name""")
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    dept_ids = [None] + depts["id"].tolist()
    dept_name = dict(zip(depts["id"], depts["name"])) | {None: "No department"}
    dept_ids_by_name = dict(zip(depts["name"], depts["id"]))

    emp_id, mode = ui.master_detail(
        "su_emp", emps[["employee_no", "full_name", "username", "role", "department", "active"]], emps["id"],
        {"add": "Add employee", "bulk": "Bulk tools"}, empty="No employees yet. Add the first one.",
        column_config={"employee_no": "Emp. no.", "full_name": "Name", "username": "Username", "role": "Role",
                       "department": "Department", "active": st.column_config.CheckboxColumn("Active")})

    if mode == "add":
        ui.detail_header("su_emp", "New employee")
        with st.form("add_emp", clear_on_submit=True):
            a, b = st.columns(2)
            name = a.text_input("Full name")
            username = b.text_input("Username")
            pw = a.text_input("Initial password (at least 8 characters)", type="password")
            role = b.selectbox("Role", auth.ROLES, index=2, format_func=str.capitalize)
            dept = a.selectbox("Department", dept_ids, format_func=dept_name.get)
            if st.form_submit_button("Add employee", type="primary"):
                u = username.strip().lower()
                if not (name.strip() and u):
                    st.error("Enter a full name and a username.")
                elif len(pw) < 8:
                    st.error("The password must be at least 8 characters.")
                elif u in emps["username"].tolist():
                    st.error("That username is already taken.")
                else:
                    new_id = db.scalar(
                        "INSERT INTO employees (full_name, username, password_hash, role, department_id) "
                        "VALUES (:n, :u, :p, :r, :d) RETURNING id",
                        n=name.strip(), u=u, p=auth.hash_password(pw), r=role, d=dept)
                    ui.open_item("su_emp", new_id)
                    st.rerun()

    elif mode == "bulk":
        ui.detail_header("su_emp", "Bulk tools")
        tab_depts, tab_import = st.tabs(["Set departments", "Import from Excel"])
        with tab_depts:
            st.caption("Choose a department for each person, then save. Operators need a department to see "
                       "their department queue.")
            if depts.empty:
                st.info("Add departments first (Departments section).")
            else:
                current = pd.DataFrame({
                    "id": emps["id"], "Name": emps["full_name"], "Role": emps["role"].str.capitalize(),
                    "Department": emps["department"].astype(object).where(emps["department"].notna(), None)})
                edited = st.data_editor(current, hide_index=True, width="stretch", key="dept_editor",
                                        disabled=["id", "Name", "Role"],
                                        column_config={"id": None, "Department": st.column_config.SelectboxColumn(
                                            "Department", options=depts["name"].tolist())})
                changed = {int(r.id): (None if util.nn(r.Department) is None else r.Department)
                           for r, o in zip(edited.itertuples(), current.itertuples())
                           if util.nn(r.Department) != util.nn(o.Department)}
                if st.button(f"Save {len(changed)} change{'s' if len(changed) != 1 else ''}", type="primary",
                             disabled=not changed):
                    services.set_departments({i: (None if n is None else int(dept_ids_by_name[n]))
                                              for i, n in changed.items()})
                    st.success("Departments updated.")
                    st.rerun()
        with tab_import:
            st.caption("Reads only column A (employee number) and column B (name). A header row is skipped. "
                       "Employees are added as operators, username = employee number; existing numbers are skipped. "
                       "Set each person's password afterwards by opening them in this list.")
            up = st.file_uploader("Excel file (.xlsx)", type="xlsx")
            if up:
                raw = pd.read_excel(up, header=None, usecols=[0, 1], dtype=str).dropna(how="all")
                raw.columns = ["employee_no", "full_name"]
                raw = raw.dropna().apply(lambda c: c.str.strip())
                raw = raw[(raw["employee_no"] != "") & (raw["full_name"] != "")
                          & (raw["full_name"].str.lower() != "name")].drop_duplicates("employee_no")
                st.dataframe(raw, hide_index=True, width="stretch")
                if st.button(f"Import {len(raw)} employees", type="primary"):
                    added, skipped = services.import_employees(list(raw.itertuples(index=False, name=None)))
                    st.success(f"Added {added}." + (f" Skipped {len(skipped)} already present: {', '.join(skipped)}"
                                                    if skipped else ""))

    elif emp_id is not None:
        row = emps.set_index("id").loc[emp_id]
        cur_dept = util.nn(row["department_id"])
        cur_dept = None if cur_dept is None else int(cur_dept)
        ui.detail_header("su_emp", row["full_name"], f"Username {row['username']}")
        with st.form(f"edit_emp_{emp_id}"):
            a, b = st.columns(2)
            name = a.text_input("Full name", row["full_name"])
            role = b.selectbox("Role", auth.ROLES, index=auth.ROLES.index(row["role"]), format_func=str.capitalize)
            dept = a.selectbox("Department", dept_ids, index=dept_ids.index(cur_dept) if cur_dept in dept_ids else 0,
                               format_func=dept_name.get)
            new_pw = b.text_input("New password (leave blank to keep the current one)", type="password")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                if emp_id == user["id"] and (role != "admin" or not active):
                    st.error("You cannot change your own role or deactivate your own account.")
                elif new_pw and len(new_pw) < 8:
                    st.error("The password must be at least 8 characters.")
                else:
                    db.run("UPDATE employees SET full_name=:n, role=:r, department_id=:d, active=:a WHERE id=:i",
                           n=name.strip(), r=role, d=dept, a=active, i=int(emp_id))
                    if new_pw:
                        db.run("UPDATE employees SET password_hash=:p WHERE id=:i",
                               p=auth.hash_password(new_pw), i=int(emp_id))
                    if new_pw or not active:
                        auth.revoke_sessions(int(emp_id))      # sign them out on every device
                    st.rerun()


# =============================================================================== Departments
def departments_area():
    depts = db.df("SELECT id, name, description, active FROM departments ORDER BY name")
    dept_id, mode = ui.master_detail(
        "su_dept", depts[["name", "description", "active"]], depts["id"], {"add": "Add department"},
        empty="No departments yet. Add the first one.",
        column_config={"name": "Department", "description": "Description", "active": st.column_config.CheckboxColumn("Active")})
    if mode == "add":
        ui.detail_header("su_dept", "New department")
        with st.form("add_dept", clear_on_submit=True):
            name = st.text_input("Name")
            desc = st.text_input("Description")
            if st.form_submit_button("Add department", type="primary"):
                if not name.strip():
                    st.error("Enter a department name.")
                elif name.strip().lower() in depts["name"].str.lower().tolist():
                    st.error("A department with that name already exists.")
                else:
                    ui.open_item("su_dept", db.scalar(
                        "INSERT INTO departments (name, description) VALUES (:n, :d) RETURNING id",
                        n=name.strip(), d=desc.strip() or None))
                    st.rerun()
    elif dept_id is not None:
        row = depts.set_index("id").loc[dept_id]
        ui.detail_header("su_dept", row["name"])
        with st.form(f"edit_dept_{dept_id}"):
            name = st.text_input("Name", row["name"])
            desc = st.text_input("Description", util.nn(row["description"]) or "")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    db.run("UPDATE departments SET name=:n, description=:d, active=:a WHERE id=:i",
                           n=name.strip(), d=desc.strip() or None, a=active, i=int(dept_id))
                    st.rerun()
                except Exception:
                    st.error("Could not save. Another department may already use that name.")


# =============================================================================== Materials
def materials_area():
    mats = db.df("SELECT id, sku, name, unit, stock_qty, reorder_level, active FROM raw_materials "
                 "ORDER BY active DESC, name")
    mat_id, mode = ui.master_detail(
        "su_mat", mats.drop(columns="id"), mats["id"], {"add": "Add material"},
        empty="No materials yet. Add the first one.",
        column_config={"sku": "SKU", "name": "Material", "unit": "Unit",
                       "stock_qty": st.column_config.NumberColumn("In stock", format="%.3f"),
                       "reorder_level": st.column_config.NumberColumn("Reorder at", format="%.3f"),
                       "active": st.column_config.CheckboxColumn("Active")})
    if mode == "add":
        ui.detail_header("su_mat", "New material")
        with st.form("add_mat", clear_on_submit=True):
            a, b = st.columns(2)
            sku = a.text_input("SKU")
            name = b.text_input("Name", placeholder="Mild steel plate 10 mm")
            unit = a.text_input("Unit", "pcs", help="For example kg, m, sheet or pcs.")
            stock = b.number_input("Opening stock", min_value=0.0, step=1.0, format="%.3f")
            reorder = a.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f",
                                     help="You get a low-stock warning at or below this amount.")
            if st.form_submit_button("Add material", type="primary"):
                if not (sku.strip() and name.strip()):
                    st.error("Enter a SKU and a name.")
                elif sku.strip().lower() in mats["sku"].str.lower().tolist():
                    st.error("That SKU already exists.")
                else:
                    ui.open_item("su_mat", db.scalar(
                        "INSERT INTO raw_materials (sku, name, unit, stock_qty, reorder_level) "
                        "VALUES (:s, :n, :u, :q, :r) RETURNING id",
                        s=sku.strip(), n=name.strip(), u=unit.strip() or "pcs", q=stock, r=reorder))
                    st.rerun()
    elif mat_id is not None:
        row = mats.set_index("id").loc[mat_id]
        ui.detail_header("su_mat", row["name"], f"{row['sku']}. Receive or issue stock on the Materials page.")
        with st.form(f"edit_mat_{mat_id}"):
            a, b = st.columns(2)
            name = a.text_input("Name", row["name"])
            unit = b.text_input("Unit", row["unit"])
            reorder = a.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                     step=1.0, format="%.3f")
            active = b.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, i=int(mat_id))
                st.rerun()


# =============================================================================== Jobs & tasks
def jobs_area():
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    all_mats = db.df("SELECT id, sku, name, unit FROM raw_materials ORDER BY name")
    dept_name = dict(zip(depts["id"], depts["name"]))
    mat_label = {r.id: f"{r.sku} – {r.name} ({r.unit})" for r in all_mats.itertuples()}
    label_to_id = {v: k for k, v in mat_label.items()}

    jobs = db.df("""
        SELECT j.id, j.job_number, j.title, j.status, j.priority, j.due_date, COUNT(t.id) AS tasks
        FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
        GROUP BY j.id ORDER BY (j.status IN ('completed', 'cancelled')), j.created_at DESC""")
    view = jobs.assign(status=jobs["status"].map(ui.STATUS_LABEL), priority=jobs["priority"].map(ui.PRIORITY_LABEL))
    job_id, mode = ui.master_detail(
        "su_job", view[["job_number", "title", "status", "priority", "due_date", "tasks"]], jobs["id"],
        {"new": "New job"}, empty="No jobs yet. Create the first one.",
        column_config={"job_number": "Job", "title": "Title", "status": "Status", "priority": "Priority",
                       "due_date": st.column_config.DateColumn("Due", format="MMM DD, YYYY"), "tasks": "Tasks"})

    def need_from(editor_df) -> list[tuple[int, float]]:
        need: dict[int, float] = {}
        for r in editor_df.dropna().itertuples():
            if r.material in label_to_id and r.qty and r.qty > 0:
                need[int(label_to_id[r.material])] = need.get(int(label_to_id[r.material]), 0) + float(r.qty)
        return list(need.items())

    def mat_editor(key, initial: pd.DataFrame):
        return st.data_editor(
            initial, num_rows="dynamic", width="stretch", key=key,
            column_config={"material": st.column_config.SelectboxColumn("Material", options=list(mat_label.values()), required=True),
                           "qty": st.column_config.NumberColumn("Quantity", min_value=0.001, required=True, format="%.3f")})

    empty_mats = lambda: pd.DataFrame({"material": pd.Series(dtype="object"), "qty": pd.Series(dtype="float")})

    if mode == "new":
        ui.detail_header("su_job", "New job")
        with st.form("new_job", clear_on_submit=True):
            title = st.text_input("Job title")
            c1, c2 = st.columns(2)
            priority = c1.selectbox("Priority", PRIORITIES, index=1, format_func=ui.PRIORITY_LABEL.get)
            due = c2.date_input("Due date", value=None)
            desc = st.text_area("Description / drawing refs")
            if st.form_submit_button("Create job", type="primary"):
                if not title.strip():
                    st.error("Enter a job title.")
                else:
                    ui.open_item("su_job", services.create_job(title.strip(), desc.strip(), priority, due, user["id"]))
                    st.toast("Job created. Add its tasks below.")
                    st.rerun()

    elif job_id is not None:
        job = jobs.set_index("id").loc[job_id]
        ui.detail_header("su_job", f"{job['job_number']}  {job['title']}",
                         "Assign operators and cancel or reopen the job on the Jobs & tasks page.")
        with st.expander("Job details", expanded=True):
            with st.form(f"edit_job_{job_id}"):
                full = db.df("SELECT title, description, priority, due_date FROM jobs WHERE id=:j", j=int(job_id)).iloc[0]
                title = st.text_input("Title", full["title"])
                c1, c2 = st.columns(2)
                priority = c1.selectbox("Priority", PRIORITIES, index=PRIORITIES.index(full["priority"]),
                                        format_func=ui.PRIORITY_LABEL.get)
                due = c2.date_input("Due date", value=None if pd.isna(full["due_date"]) else full["due_date"])
                desc = st.text_area("Description", util.nn(full["description"]) or "")
                if st.form_submit_button("Save changes", type="primary") and title.strip():
                    db.run("UPDATE jobs SET title=:t, priority=:p, due_date=:d, description=:x WHERE id=:j",
                           t=title.strip(), p=priority, d=due, x=desc.strip() or None, j=int(job_id))
                    st.rerun()
            if user["role"] == "admin" and st.button("Delete this job", icon=":material/delete:", key=f"deljob_{job_id}"):
                def _delete():
                    db.run("DELETE FROM jobs WHERE id=:j", j=int(job_id))
                    ss["su_job_forced"] = ss["su_job_mode"] = None
                    ss["su_job_n"] = ss.get("su_job_n", 0) + 1
                ui.confirm("Delete this job?", "The job and all of its tasks are permanently removed. "
                           "This cannot be undone.", "Yes, delete the job", _delete, keep_label="No, keep it")

        # ---- tasks
        st.subheader("Tasks")
        tasks = db.df("SELECT * FROM tasks WHERE job_id = :j ORDER BY sequence", j=int(job_id))
        if tasks.empty:
            st.info("This job has no tasks yet. Add the first one below.")
        for t in tasks.itertuples():
            done = t.status == "completed"
            with st.expander(f"**{t.sequence}.** {t.name}  ·  {dept_name.get(t.department_id, '')}  ·  {ui.STATUS_LABEL[t.status]}"):
                if done:
                    st.caption("This task is finished, so it can no longer be edited.")
                planned = db.df("SELECT material_id, qty_required FROM task_materials WHERE task_id=:t AND added_by IS NULL",
                                t=t.id)
                init = pd.DataFrame({"material": planned["material_id"].map(mat_label), "qty": planned["qty_required"].astype(float)})
                with st.form(f"edit_task_{t.id}"):
                    name = st.text_input("Task name", t.name, disabled=done)
                    desc = st.text_area("Instructions", util.nn(t.description) or "", height=80, disabled=done)
                    dept_ids = depts["id"].tolist()
                    c0, c1, c2, c3 = st.columns(4)
                    dep = c0.selectbox("Department", dept_ids, index=dept_ids.index(t.department_id) if t.department_id in dept_ids else 0,
                                       format_func=dept_name.get, disabled=done)
                    start = c1.date_input("Start date", value=util.nn(t.start_date), disabled=done)
                    due_t = c2.date_input("Due date", value=util.nn(t.due_date), disabled=done)
                    hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5,
                                            value=float(util.nn(t.estimated_hours) or 0), disabled=done)
                    st.caption("Planned materials")
                    mats_ed = mat_editor(f"edit_tm_{t.id}", init)
                    if st.form_submit_button("Save task", type="primary", disabled=done):
                        if not name.strip():
                            st.error("Enter a task name.")
                        elif start and due_t and due_t < start:
                            st.error("The due date is before the start date.")
                        else:
                            services.update_task(t.id, name.strip(), desc.strip(), int(dep), start, due_t, hours,
                                                 need_from(mats_ed))
                            st.rerun()
                if st.button("Delete task", key=f"dl_{t.id}", icon=":material/delete:"):
                    ui.confirm("Delete this task?", f"“{t.name}” and its timer are permanently removed.",
                               "Yes, delete the task", lambda tid=t.id: services.delete_task(int(tid)),
                               keep_label="No, keep it")

        st.subheader("Add a task")
        if depts.empty:
            st.warning("Add a department first (Departments section).")
            return
        n = ss.setdefault("task_form_n", 0)
        with st.form(f"new_task_{n}"):
            name = st.text_input("Task name", placeholder="Laser cutting")
            desc = st.text_area("Instructions", height=80)
            c0, c1, c2, c3 = st.columns(4)
            dep = c0.selectbox("Department", depts["id"].tolist(), format_func=dept_name.get)
            start = c1.date_input("Start date", value=None)
            due_t = c2.date_input("Due date", value=None)
            hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5,
                                    help="Drives the progress bar that operators and supervisors see.")
            st.caption("Materials needed")
            mats_ed = mat_editor(f"nt_mats_{n}", empty_mats())
            if st.form_submit_button("Add task", type="primary"):
                if not name.strip():
                    st.error("Enter a task name.")
                elif start and due_t and due_t < start:
                    st.error("The due date is before the start date.")
                else:
                    services.add_task(int(job_id), name.strip(), desc.strip(), int(dep), start, due_t, hours, [],
                                      need_from(mats_ed))
                    ss["task_form_n"] = n + 1
                    st.toast("Task added. Assign operators on the Jobs & tasks page.")
                    st.rerun()


{"Employees": employees_area, "Departments": departments_area,
 "Materials": materials_area, "Jobs & tasks": jobs_area}[area]()
