import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import auth, db, items, items_ui, label_ui, live, reopen_ui, services, shop_layout_ui, steps, ui, util

user = auth.current_user()
is_admin = user["role"] == "admin"
st.title("Jobs & tasks")
st.caption("Tap a job card to open it: its task cards are under it, where you can add tasks or assign operators.")
label_ui.offer("jobs")
if ss_flash := st.session_state.pop("_flash_err", None):          # set by the "Count pieces" buttons and other callbacks
    st.error(ss_flash)
if ss_flash := st.session_state.pop("_flash_warn", None):
    st.warning(ss_flash)
if ss_flash := st.session_state.pop("_flash_ok", None):
    st.success(ss_flash)

PRIORITIES = ["low", "normal", "high", "urgent"]
ss = st.session_state

depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
mats = db.df("SELECT id, name, unit FROM raw_materials ORDER BY name")
dept_name = dict(zip(depts["id"], depts["name"]))
step_names = steps.names()
mat_label = {r.id: f"{r.name} ({r.unit})" for r in mats.itertuples()}
label_to_mat = {v: k for k, v in mat_label.items()}
emps = db.df(f"SELECT e.id, e.full_name, e.role, {steps.EMP_DEPT_IDS} AS department_ids, {steps.EMP_DEPT_NAMES} AS departments "
             "FROM employees e WHERE e.active AND e.shop_floor ORDER BY e.full_name")
emp_name = dict(zip(emps["id"], emps["full_name"]))
emp_dept = dict(zip(emps["id"], emps["departments"]))                              # the departments of a person's steps, as words
in_dept = lambda dep: emps[emps["department_ids"].map(lambda ids: dep in ids)]     # noqa: E731  the people who work in a department
crews = steps.step_crews()


def pool_for(dep, step):
    """(the people a task can be given to, True when they are the people chosen for its step). Those chosen for the step in Setups > Assignment; the whole
    department when the task has no step or nobody is chosen for it yet (so a shop that has not set this up can still assign)."""
    ids = crews.get((int(dep), step)) if step else None
    if ids:
        return emps[emps["id"].isin(ids)], True
    return in_dept(dep), False

jobs = db.df("""
    SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.status, j.priority, j.due_date,
           COUNT(t.id) AS tasks, COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done
    FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id
    LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
    GROUP BY j.id, p.name, c.name
    ORDER BY (j.status IN ('completed', 'cancelled')),
             CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             j.due_date NULLS LAST, j.created_at DESC""")

all_customers = db.df("SELECT name FROM customers ORDER BY name")["name"].tolist()
all_projects = db.df("SELECT p.name, c.name AS customer FROM projects p JOIN customers c ON c.id = p.customer_id ORDER BY p.name")
project_customer = dict(zip(all_projects["name"], all_projects["customer"]))


# ------------------------------------------------------------------------------ shared form pieces
def job_fields(d: dict | None = None):
    """Job number first; project and customer side by side (a project has one customer). A job has no title of its own."""
    d = d or {}
    tag = d.get("id", "new")
    number = st.text_input("Job number", d.get("job_number", ""), help="Your own job number. It must be unique.")
    c1, c2 = st.columns(2)
    names = all_projects["name"].tolist()
    project = c1.selectbox("Project", names, accept_new_options=True, placeholder="Pick one or type a new project",
                           index=names.index(d["project"]) if d.get("project") in names else None, key=f"jf_project_{tag}")
    customer = c2.selectbox("Customer", all_customers, accept_new_options=True,
                            placeholder="Pick one or type a new customer",
                            index=all_customers.index(d["customer"]) if d.get("customer") in all_customers else None,
                            key=f"jf_customer_{tag}",
                            help="A customer can have many projects, but a project belongs to one customer. "
                                 "Leave this empty to use an existing project's customer.")
    return number.strip(), (project or "").strip(), (customer or "").strip()


def job_error(number, project, customer, job_id=None):
    if not number:
        return "Enter a job number."
    if not project:
        return "Choose or enter a project."
    if project not in project_customer and not customer:
        return "Enter the customer for this new project."
    taken = db.scalar("SELECT 1 FROM jobs WHERE lower(job_number) = lower(:n) AND id IS DISTINCT FROM :j",
                      n=number, j=job_id)
    return "That job number is already used." if taken else None


def need_from(editor_df) -> list[tuple[int, float]]:
    need: dict[int, float] = {}
    for r in editor_df.dropna().itertuples():
        if r.material in label_to_mat and r.qty and r.qty > 0:
            mid = int(label_to_mat[r.material])
            need[mid] = need.get(mid, 0) + float(r.qty)
    return list(need.items())


def mat_editor(key, initial: pd.DataFrame):
    return st.data_editor(
        initial, num_rows="dynamic", width="stretch", key=key,
        column_config={"material": st.column_config.SelectboxColumn("Material", options=list(mat_label.values()), required=True),
                       "qty": st.column_config.NumberColumn("Quantity", min_value=0.001, required=True, format="%.3f")})


EMPTY_MATS = lambda: pd.DataFrame({"material": pd.Series(dtype="object"), "qty": pd.Series(dtype="float")})


# ------------------------------------------------------------------------------ dialogs
@st.dialog("Add job", width="large")
def new_job_dialog():
    with st.form("new_job"):
        number, project, customer = job_fields()
        c1, c2 = st.columns(2)
        priority = c1.selectbox("Priority", PRIORITIES, index=1, format_func=ui.PRIORITY_LABEL.get)
        due = c2.date_input("Due date", value=None)
        desc = st.text_area("Description / drawing refs")
        if st.form_submit_button("Add job", type="primary"):
            err = job_error(number, project, customer)
            if err:
                st.error(err)
                return
            try:
                ui.open_item("job", services.create_job(number, project, customer, desc.strip(), priority, due, user["id"]))
                live.release()
                st.rerun()
            except ValueError as ex:
                st.error(str(ex))


@st.dialog("Edit job", width="large")
def edit_job_dialog(job):
    full = db.df("SELECT description FROM jobs WHERE id = :j", j=int(job["id"])).iloc[0]
    with st.form(f"edit_job_{job['id']}"):
        number, project, customer = job_fields(
            {"id": int(job["id"]), "job_number": job["job_number"], "project": util.nn(job["project"]),
             "customer": util.nn(job["customer"])})
        c1, c2 = st.columns(2)
        priority = c1.selectbox("Priority", PRIORITIES, index=PRIORITIES.index(job["priority"]), format_func=ui.PRIORITY_LABEL.get)
        due = c2.date_input("Due date", value=util.nn(job["due_date"]))
        desc = st.text_area("Description", util.nn(full["description"]) or "")
        if st.form_submit_button("Save changes", type="primary"):
            err = job_error(number, project, customer, int(job["id"]))
            if err:
                st.error(err)
                return
            try:
                services.update_job(int(job["id"]), number, project, customer, desc.strip(), priority, due)
                live.release()
                st.rerun()
            except ValueError as ex:
                st.error(str(ex))


def step_pick(dep, current, key, locked=False):
    """The manufacturing step of the task (a letter; the label made at the task prints it). Starts from the department when its name fits a step
    (Laser -> L). Kept outside the form so it follows the department. Locked once pieces are counted on the task."""
    sdf = steps.steps_df(active_only=False)
    opts = {r.letter: f"{r.letter} · {r.name}" for r in sdf.itertuples() if r.active or r.letter == current}
    start = current or (steps.suggest(dept_name.get(dep)) if current is None and not locked else None)
    ids = [None] + list(opts)
    return st.selectbox("Step", ids, index=ids.index(start) if start in opts else 0, key=key, disabled=locked,
                        format_func=lambda i: "No step" if i is None else opts[i],
                        help="Which manufacturing step this task is (J water jet, L laser, M machining ...). The label made at this task prints the letter big. "
                             + ("Pieces are counted on this task, so its step cannot change." if locked else
                                "Pieces counted before the last step of a part's route are 'through step', not 'made' yet."))


def station_pick(dep, current, key):
    """The station of the department (a shape of the shop plan) the task is done at; shown only when the department has
    stations in the plan. Kept outside the form so it follows the department without reloading the page."""
    opts = shop_layout_ui.stations(dep)
    if not opts:
        return None
    ids = [None] + list(opts)
    return st.selectbox("Station", ids, index=ids.index(current) if current in opts else 0, key=key,
                        format_func=lambda i: "Any station" if i is None else opts[i],
                        help="Which station of the department the task goes to. The plan on the Overview page lights only that station.")


def scope_pick(job_id, current, key):
    """The scope (part of the big job) a task belongs to; shown only when the job has scopes."""
    rows = db.df("SELECT id, number, title FROM scopes WHERE job_id = :j ORDER BY sequence", j=int(job_id))
    if rows.empty:
        return None
    names = {i: ui.scope_name(n, t) for i, n, t in zip(rows["id"], rows["number"], rows["title"])}
    ids = [None] + list(names)
    return st.selectbox("Scope", ids, index=ids.index(current) if current in names else 0, key=key,
                        format_func=lambda i: "No scope (directly under the job)" if i is None else names[i])


def scope_fields(d: dict | None = None):
    """The scope number (typed by the office, unique within the job) and the scope title."""
    d = d or {}
    c1, c2 = st.columns([1, 3])
    number = c1.text_input("Scope number", d.get("number", ""), max_chars=20, placeholder="01")
    title = c2.text_input("Scope title", d.get("title", ""), max_chars=100, placeholder="Structural steel")
    return number.strip(), title.strip()


def scope_error(job_id, number, title, scope_id=None):
    if not number:
        return "Enter a scope number."
    if not title:
        return "Enter a scope title."
    if services.scope_number_taken(int(job_id), number, scope_id):
        return f"This job already has a scope numbered {number}."
    return None


@st.dialog("Add scope", width="large")
def add_scope_dialog(job_id: int):
    with st.form(f"new_scope_{job_id}"):
        number, title = scope_fields()
        desc = st.text_area("Description", height=80)
        if st.form_submit_button("Add scope", type="primary"):
            err = scope_error(job_id, number, title)
            if err:
                st.error(err)
                return
            try:
                services.add_scope(int(job_id), number, title, desc.strip())
            except IntegrityError:                        # somebody else added the same number a moment ago
                st.error(f"This job already has a scope numbered {number}.")
                return
            live.release()
            st.rerun()


@st.dialog("Edit scope", width="large")
def edit_scope_dialog(sc):
    job_id = int(db.scalar("SELECT job_id FROM scopes WHERE id = :s", s=int(sc["id"])))
    with st.form(f"edit_scope_{sc['id']}"):
        number, title = scope_fields({"number": sc["number"], "title": sc["title"]})
        desc = st.text_area("Description", util.nn(sc["description"]) or "", height=80)
        if st.form_submit_button("Save scope", type="primary"):
            err = scope_error(job_id, number, title, int(sc["id"]))
            if err:
                st.error(err)
                return
            try:
                services.update_scope(int(sc["id"]), number, title, desc.strip())
            except IntegrityError:
                st.error(f"This job already has a scope numbered {number}.")
                return
            live.release()
            st.rerun()


@st.dialog("Add task", width="large")
def add_task_dialog(job_id: int):
    if depts.empty:
        st.warning("Add a department in Setups before adding tasks.")
        return
    dep = st.selectbox("Department", depts["id"].tolist(), format_func=dept_name.get, key=f"nt_dept_{job_id}")
    scp = scope_pick(job_id, st.session_state.pop("_new_task_scope", None), f"nt_scope_{job_id}")
    stn = station_pick(dep, None, f"nt_stn_{job_id}_{dep}")
    stp = step_pick(dep, None, f"nt_step_{job_id}_{dep}")
    io = items_ui.task_items_editor(scp, f"nt{job_id}")                      # what it makes and uses (only when the task is in a scope)
    items_ui.route_check(stp, io)
    any_dept = st.toggle("Show employees from every department", key=f"nt_any_{job_id}")
    pool, chosen = (emps, False) if any_dept else pool_for(dep, stp)
    if stp and not any_dept:
        st.caption(f"Offered: the people chosen for step {stp} (Setups > Assignment)." if chosen else
                   f"Nobody is chosen for step {stp} yet (Setups > Assignment), so the people of the department are offered.")
    with st.form(f"new_task_{job_id}"):
        name = st.text_input("Task name", placeholder="Laser cutting")
        desc = st.text_area("Instructions", height=80)
        c1, c2, c3 = st.columns(3)
        start = c1.date_input("Start date", value=None)
        due_t = c2.date_input("Due date", value=None)
        hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5,
                                help="Drives the progress bar that operators and supervisors see.")
        ops = st.multiselect("Assign operators", pool["id"].tolist(),
                             format_func=lambda i: f"{emp_name[i]} ({util.nn(emp_dept.get(i)) or 'no department'})",
                             help="Optional. Unassigned tasks appear in the department queue.")
        existing = db.df("SELECT id, sequence, name FROM tasks WHERE job_id = :j ORDER BY sequence", j=int(job_id))
        prereqs = st.multiselect("Prerequisites", existing["id"].tolist(),
                                 format_func={r.id: f"{r.sequence}. {r.name}" for r in existing.itertuples()}.get,
                                 key=f"nt_pre_{job_id}", disabled=existing.empty,
                                 help="Optional. This task cannot be started until every task chosen here is completed.")
        st.caption("Materials needed")
        mat_rows = mat_editor(f"nt_mats_{job_id}", EMPTY_MATS())
        if st.form_submit_button("Add task", type="primary"):
            if not name.strip():
                st.error("Enter a task name.")
            elif start and due_t and due_t < start:
                st.error("The due date is before the start date.")
            else:
                try:
                    services.add_task(job_id, name.strip(), desc.strip(), int(dep), start, due_t, hours,
                                      [int(o) for o in ops], need_from(mat_rows), prereq_ids=prereqs, station_id=stn, scope_id=scp,
                                      inputs=io[0] if io else None, outputs=io[1] if io else None, step=stp)
                except ValueError as ex:
                    st.error(str(ex))
                    return
                live.release()
                st.rerun()


@st.dialog("Edit task", width="large")
def edit_task_dialog(t):
    planned = db.df("SELECT material_id, qty_required FROM task_materials WHERE task_id = :t AND added_by IS NULL", t=t["id"])
    init = pd.DataFrame({"material": planned["material_id"].map(mat_label), "qty": planned["qty_required"].astype(float)})
    d_ids = depts["id"].tolist()
    dep = st.selectbox("Department", d_ids, index=d_ids.index(t["department_id"]) if t["department_id"] in d_ids else 0,
                       format_func=dept_name.get, key=f"et_dept_{t['id']}")
    scp = scope_pick(t["job_id"], util.nn(t["scope_id"]) and int(t["scope_id"]), f"et_scope_{t['id']}")
    stn = station_pick(dep, util.nn(t["station_id"]), f"et_stn_{t['id']}_{dep}")
    counted = bool(db.scalar("SELECT EXISTS (SELECT 1 FROM item_movements WHERE task_id = :t)", t=int(t["id"])))
    stp = step_pick(dep, util.nn(t["step"]), f"et_step_{t['id']}_{dep}", locked=counted) if (util.nn(t["step"]) or not counted) else None
    io = items_ui.task_items_editor(scp, f"et{t['id']}", int(t["id"]))
    items_ui.route_check(stp, io)
    with st.form(f"edit_task_{t['id']}"):
        name = st.text_input("Task name", t["name"])
        desc = st.text_area("Instructions", util.nn(t["description"]) or "", height=80)
        c1, c2, c3 = st.columns(3)
        start = c1.date_input("Start date", value=util.nn(t["start_date"]))
        due_t = c2.date_input("Due date", value=util.nn(t["due_date"]))
        hours = c3.number_input("Time allocated (hours)", min_value=0.0, step=0.5, value=float(util.nn(t["estimated_hours"]) or 0))
        earlier = services.possible_prerequisites(int(t["id"]))
        prereqs = st.multiselect("Prerequisites", earlier["id"].tolist(),
                                 default=[int(i) for i in t["prereq_ids"] if int(i) in set(earlier["id"])],
                                 format_func={r.id: f"{r.sequence}. {r.name}" for r in earlier.itertuples()}.get,
                                 disabled=earlier.empty,
                                 help="This task cannot be started until every task chosen here is completed. Any other task of this job can be chosen, "
                                      "also one added after this one. A task that already waits for this one is not offered (that would make a loop).")
        st.caption("Planned materials")
        mats_ed = mat_editor(f"edit_tm_{t['id']}", init)
        if st.form_submit_button("Save task", type="primary"):
            if not name.strip():
                st.error("Enter a task name.")
            elif start and due_t and due_t < start:
                st.error("The due date is before the start date.")
            else:
                try:
                    services.update_task(int(t["id"]), name.strip(), desc.strip(), int(dep), start, due_t, hours, need_from(mats_ed),
                                         prereq_ids=prereqs, station_id=stn, scope_id=scp,
                                         inputs=io[0] if io else None, outputs=io[1] if io else None, step=stp if (util.nn(t["step"]) or not counted) else util.nn(t["step"]))
                except ValueError as ex:
                    st.error(str(ex))
                    return
                live.release()
                st.rerun()


# ------------------------------------------------------------------------------ list
def tree_node(t, kids, by_id) -> str:
    """One task as a tree line, followed by the tasks that wait for it."""
    people = ", ".join(emp_name.get(int(i), "inactive employee") for i in t["assignee_ids"]) or "Unassigned"
    due_t = util.nn(t["due_date"])
    meta = " · ".join([ui.e(t["department"]), ui.e(people)] + ([f"Due {due_t:%b %d}"] if due_t else []))
    waiting = list(t["waiting_on"]) if t["status"] != "completed" else []
    extra = [by_id[i]["name"] for i in t["prereq_ids"] if i in by_id and i != t["parent"]]
    html = (f'<li><div class="tr-node tr-go s-{t["status"]}{" waits" if waiting else ""}" data-tt="{int(t["id"])}" role="link" tabindex="0" title="Open this task" '
            f'style="border-left-color:{ui.state_colour(ui.task_state(t["status"], due_t))}">'
            f'<span class="tr-name">{ui.step_badge(util.nn(t["step"]), step_names.get(util.nn(t["step"])))}{ui.e(t["name"])}</span><span class="serial">{util.task_code(t["id"])}</span>{ui.chip(t["status"])}'
            f'<span class="tr-meta">{meta}</span>'
            + (f'<span class="tr-wait">Waiting for: {ui.e(", ".join(waiting))}</span>' if waiting else "")
            + (f'<span class="tr-also">Also after: {ui.e(", ".join(extra))}</span>' if extra else "")
            + "</div>")
    if kids.get(t["id"]):
        html += "<ul>" + "".join(tree_node(k, kids, by_id) for k in kids[t["id"]]) + "</ul>"
    return html + "</li>"


# Actions run as button callbacks (before the page runs again), so a tap runs the page once; work done after the click followed by
# st.rerun() ran the whole page twice (two blinks, seconds on a slow database).
def _finish_task(task_id: int, tm_ids: list, label: str, item_keys: dict) -> None:
    used = {i: ss[f"jused_{task_id}_{i}"] for i in tm_ids}
    try:
        done = services.complete_task(task_id, used, by=user["id"], item_final=items_ui.item_final(item_keys), extra_outputs=items_ui.item_extra(item_keys))
    except ValueError as ex:
        ss["_flash_warn"] = str(ex)
        return
    if done:
        ss["label_offer"] = {"task_id": int(task_id), "name": label}
        notes = ([ui.short_stock_message(done.short)] if done.short else []) + (
            ["More were used than were made of " + ", ".join(f"{n} ({-q} short)" for n, q in done.item_short) + ". Tell a supervisor so the counts are checked."]
            if done.item_short else [])
        if notes:
            ss["_flash_warn"] = " ".join(notes)


def _save_assignees(task_id: int) -> None:
    services.set_assignments(task_id, ss[f"asg_{task_id}"])


def _reopen_job(job_id: int) -> None:
    services.reopen_job(job_id)


def open_task(job_id: int, task_id: int) -> None:
    """From a task of the Tree: open its job (the task cards) and scroll to the task."""
    ss["job_forced"] = int(job_id)
    ss["job_mode"] = None
    ss["_focus_task"] = int(task_id)


# No less-than sign in the script (Streamlit cuts a script at it). A tap on a task of the tree presses that task's hidden button, so
# it is a normal move inside the app and not a reload.
TREE_CLICK_JS = ("<script>if(!window.__treeGo){window.__treeGo=1;function go(n){var b=document.querySelector('.st-key-tt-'+n.getAttribute('data-tt')+' button');if(b){b.click();}}"
                 "document.addEventListener('click',function(ev){var n=ev.target.closest&&ev.target.closest('.tr-go');if(n)go(n);});"
                 "document.addEventListener('keydown',function(ev){if(ev.key!=='Enter')return;var n=ev.target.closest&&ev.target.closest('.tr-go');if(n){ev.preventDefault();go(n);}});}</script>")


def tree_view():
    """Every job as a collapsed title; open one to see its tasks, nested under the tasks they wait for."""
    if st.button("Add job", key="tree_add_job", icon=":material/add:", type="primary"):
        ui.show_dialog(new_job_dialog)
    if jobs.empty:
        ui.empty_state("No jobs yet", "Add the first job to get started.")
        return
    all_tasks = db.df("""
        SELECT t.id, t.job_id, t.sequence, t.name, t.status, t.step, t.due_date, d.name AS department,
               t.scope_id,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids,
               COALESCE((SELECT array_agg(p.prerequisite_id) FROM task_prerequisites p WHERE p.task_id = t.id), '{}') AS prereq_ids,
               COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                         JOIN tasks pt ON pt.id = p.prerequisite_id
                         WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
        FROM tasks t JOIN departments d ON d.id = t.department_id ORDER BY t.job_id, t.sequence""")
    st.html(TREE_CLICK_JS, unsafe_allow_javascript=True)
    all_scopes = db.df("SELECT id, job_id, number, title, description FROM scopes ORDER BY job_id, sequence")      # one query, not one per job
    for j in jobs.to_dict("records"):
        title = " · ".join(x for x in [j["job_number"], util.nn(j["project"])] if x)
        with st.expander(title, icon=":material/account_tree:", key=f"treejob-{j['id']}"):
            jt = all_tasks[all_tasks["job_id"] == j["id"]].to_dict("records")
            head = [ui.chip("empty" if not jt and j["status"] == "pending" else j["status"]), ui.prio_html(j["priority"]),
                    f"{int(j['done'])} of {int(j['tasks'])} tasks done"]
            st.html(" &nbsp; ".join(head))
            if not jt:
                st.caption("No tasks yet.")
            else:
                by_id = {t["id"]: t for t in jt}
                scs = all_scopes[all_scopes["job_id"] == j["id"]][["id", "number", "title", "description"]].to_dict("records")
                known = {sc["id"] for sc in scs}
                groups = [(sc, [t for t in jt if t["scope_id"] == sc["id"]]) for sc in scs]
                loose = [t for t in jt if not (util.nn(t["scope_id"]) and t["scope_id"] in known)]
                if scs and loose:
                    groups.append(({"id": None, "number": "", "title": "No scope"}, loose))
                if not scs:
                    groups = [(None, jt)]
                parts = []
                for sc, gt in groups:
                    # the tasks of a group are nested under the task they wait for, as before (a prerequisite in another scope is only "Also after")
                    ids = {t["id"] for t in gt}
                    kids: dict = {}
                    roots = []
                    for t in gt:
                        pres = [i for i in t["prereq_ids"] if i in ids]
                        t["parent"] = max(pres, key=lambda i: by_id[i]["sequence"]) if pres else None
                        (kids.setdefault(t["parent"], []) if t["parent"] else roots).append(t)
                    urg = lambda t: (ui.urgency(t["status"], util.nn(t["due_date"])), t["sequence"])     # most urgent first, done last
                    roots.sort(key=urg)
                    for lst in kids.values():
                        lst.sort(key=urg)
                    body = "".join(tree_node(t, kids, by_id) for t in roots)
                    if sc is None:
                        parts.append(body)
                    else:
                        done = sum(t["status"] == "completed" for t in gt)
                        parts.append(f'<li><details class="tr-scope"><summary class="tr-node" style="border-left-color:{ui.scope_colour([(t["status"], util.nn(t["due_date"])) for t in gt])}">'
                                     f'<span class="tr-name">{"Scope " if sc["id"] else ""}{ui.e(ui.scope_name(sc["number"], sc["title"]) if sc["id"] else sc["title"])}</span>'
                                     + (f'<span class="tr-desc">{ui.e(util.nn(sc.get("description")))}</span>' if util.nn(sc.get("description")) else "")
                                     + f'<span class="tr-meta">{done} of {len(gt)} tasks done</span></summary>'
                                     + (f"<ul>{body}</ul>" if gt else '<div class="tr-meta" style="padding:.3rem .6rem">No tasks in this scope yet.</div>')
                                     + "</details></li>")
                st.html('<ul class="tree">' + "".join(parts) + "</ul>")
                for t in jt:
                    st.button("Open task", key=f"tt-{int(t['id'])}", on_click=open_task, args=(int(j["id"]), int(t["id"])))   # hidden (CSS); pressed by TREE_CLICK_JS
            st.button("Open job", key=f"tree_open_{j['id']}", icon=":material/open_in_new:", on_click=ui.open_item, args=("job", int(j["id"])))


at_list = ss.get("job_forced") is None and ss.get("job_mode") is None
if at_list:
    # The widget disappears while a job is open, so the choice is remembered separately.
    saved = "Cards" if ss.get("_job_view", "Cards") in ("Cards", "Blocks") else "Tree"      # (it was called Blocks before)
    view = st.segmented_control("View", ["Cards", "Tree"], default=saved, key="job_view",
                                label_visibility="collapsed") or "Cards"
    ss["_job_view"] = view
    if view == "Tree":
        tree_view()
        st.stop()

job_id, mode = ui.master_detail(
    "job", jobs, jobs["id"], ui.job_columns(),
    actions={"add": ("Add job", lambda: ui.show_dialog(new_job_dialog))},
    empty=("No jobs yet", "Add the first job to get started."), back="All jobs", priority=jobs["priority"])

if job_id is None:
    st.stop()

# ------------------------------------------------------------------------------ one job
job = jobs.set_index("id").loc[job_id].to_dict() | {"id": job_id}
head = (f'<span class="numchip job">{ui.e(job["job_number"])}</span>' if job["job_number"] else "") \
    + "".join(f" · {ui.e(x)}" for x in [util.nn(job["project"]), util.nn(job["customer"])] if x)          # the number in navy, the rest as before
due = util.nn(job["due_date"])
status_chip = ui.chip("empty" if job["tasks"] == 0 and job["status"] == "pending" else job["status"])
st.html(f'<p class="detail-title">{head}</p>'
        f'{status_chip} &nbsp; {ui.prio_html(job["priority"])} · '
        f'<span class="il-sub">{"Due " + format(due, "%b %d, %Y") if due else "No due date"}</span>')

cancelled = job["status"] == "cancelled"
with st.container(key="jobactions"):         # two columns on a phone (CSS in ui.py)
    a0, a1, a2, a3 = st.columns(4) if is_admin else (*st.columns(3), None)
    if a0.button("Add scope", key=f"addscope_{job_id}", icon=":material/add:", width="stretch",
                 help="A scope is a part of a big job. Tasks can be put under a scope."):
        ui.show_dialog(add_scope_dialog, int(job_id))
    if a1.button("Add task", key=f"addtask_{job_id}", icon=":material/add:", type="primary", width="stretch"):
        ui.show_dialog(add_task_dialog, int(job_id))
    if a2.button("Edit job", key=f"editjob_{job_id}", icon=":material/edit:", width="stretch"):
        ui.show_dialog(edit_job_dialog, job)
    if is_admin:
        with a3.popover("More", icon=":material/more_horiz:", width="stretch"):
            if cancelled:
                st.button("Reopen job", key=f"reopen_{job_id}", icon=":material/undo:", width="stretch", on_click=_reopen_job, args=(int(job_id),))
            elif st.button("Cancel job", key=f"danger-cancel-{job_id}", icon=":material/block:", width="stretch"):
                ui.confirm("Cancel this job?", "Its tasks disappear from operators' lists. You can reopen the job later.",
                           "Yes, cancel the job", lambda: services.cancel_job(int(job_id)), keep_label="No, keep it")

            def _delete():
                services.delete_job(int(job_id), by=user["id"])
                ss["job_forced"] = ss["job_mode"] = None
            if st.button("Delete job", key=f"danger-delete-{job_id}", icon=":material/delete:", width="stretch"):
                ui.confirm("Delete this job?", "The job and all of its tasks are permanently removed. This cannot be undone. "
                           "Material that its finished tasks took out of stock is put back.",
                           "Yes, delete the job", _delete, keep_label="No, keep it")
if cancelled and not is_admin:
    st.caption("This job is cancelled. Only an administrator can reopen it.")

# ------------------------------------------------------------------------------ tasks
tasks = db.df("""
    SELECT t.*, d.name AS department,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
           (t.run_started_at IS NOT NULL) AS running,
           COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids,
           COALESCE((SELECT array_agg(p.prerequisite_id) FROM task_prerequisites p WHERE p.task_id = t.id), '{}') AS prereq_ids,
           COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                     JOIN tasks pt ON pt.id = p.prerequisite_id
                     WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
    FROM tasks t JOIN departments d ON d.id = t.department_id
    WHERE t.job_id = :j ORDER BY t.sequence""", j=int(job_id))
task_mats = db.df("""
    SELECT tm.id AS tm_id, tm.task_id, tm.material_id, m.name, m.unit, m.stock_qty, tm.qty_required, tm.added_by IS NOT NULL AS by_operator
    FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
    WHERE tm.task_id IN (SELECT id FROM tasks WHERE job_id = :j) ORDER BY m.name""", j=int(job_id))

task_io = items.task_items_df(tasks["id"].tolist())        # what each task makes and uses (one query for the whole job)
item_counts = items.counts_df(tasks["id"].tolist())       # what each task has counted so far (made / scrap / used)
item_tot = items.item_totals(task_io["item_id"].tolist())  # made / used of those items over all tasks (for "available")
clock = services.on_the_clock(tasks["id"].tolist())       # who is on each task's clock (one query for the whole job)
draws_all = services.lot_draws(tasks["id"].tolist())      # what the tasks took from lots (their labels were scanned)
st.html(f'<p class="sec">Tasks ({len(tasks)})</p>')
if tasks.empty:
    ui.empty_state("No tasks yet", "Use Add task to split this job into steps.")


def person(i):
    return f"{emp_name.get(i, f'#{i} (inactive)')} ({util.nn(emp_dept.get(i)) or 'no department'})"


def task_card(t):
    people = ", ".join(emp_name.get(int(i), "inactive employee") for i in t["assignee_ids"]) or "Unassigned"
    tdue = util.nn(t["due_date"])
    meta = [ui.e(t["department"]), ui.e(people)]
    if tdue:
        meta.append(f"Due {tdue:%b %d}")
    hrs = util.nn(t["estimated_hours"])
    if hrs:
        meta.append(f"{float(hrs):g} h allocated")
    waiting = list(t["waiting_on"]) if t["status"] != "completed" else []
    if clock.get(int(t["id"])):
        meta.append("On the clock: " + ui.e(", ".join(clock[int(t["id"])])))
    mine = task_mats[task_mats["task_id"] == t["id"]]
    my_draws = draws_all[draws_all["task_id"] == t["id"]]
    mat_line = "; ".join(f'{float(r.qty_required):g} {ui.e(r.unit)} {ui.e(r.name)}' + (" (operator)" if r.by_operator else "")
                         for r in mine.itertuples())
    desc = util.nn(t["description"])
    if t["status"] == "pending" and not len(item_counts[item_counts["task_id"] == t["id"]]):
        makes, uses = items.io_text(task_io, int(t["id"]), "output"), items.io_text(task_io, int(t["id"]), "input")
    else:                                                          # started: show how far each line has come (6 of 10)
        makes, uses = items.io_progress(task_io, item_counts, int(t["id"]), "output"), items.io_progress(task_io, item_counts, int(t["id"]), "input")
    with st.container(key=f"jt-{ui.task_state(t['status'], tdue)}-{t['id']}"):
        st.html(f'<span id="task-{int(t["id"])}"></span><div class="jt-head"><span class="jt-name">{ui.step_badge(util.nn(t["step"]), step_names.get(util.nn(t["step"])))}{ui.e(t["name"])}</span><span class="serial">{util.task_code(t["id"])}</span>{ui.chip(t["status"])}</div>'
                f'<div class="jt-meta">{" · ".join(meta)}</div>'
                + (f'<div class="jt-meta">{ui.e(desc)}</div>' if desc else "")
                + (f'<div class="jt-meta"><b>Waiting for:</b> {ui.e(", ".join(waiting))}</div>' if waiting else "")
                + (f'<div class="jt-meta"><b>Materials:</b> {mat_line}</div>' if mat_line else "")
                + (f'<div class="jt-meta"><b>Uses:</b> {ui.e(uses)}</div>' if uses else "")
                + (f'<div class="jt-meta"><b>Makes:</b> {ui.e(makes)}</div>' if makes else "")
                + (f'<div class="jt-meta"><b>Taken from lots:</b> {ui.e(", ".join(f"{r.code} ({float(r.qty):g} {r.unit})" for r in my_draws.itertuples()))}</div>'
                   if len(my_draws) else ""))
        if t["status"] != "pending" or t["elapsed_seconds"]:
            ui.timer(t["elapsed_seconds"], t["estimated_hours"], t["status"], bool(t["running"]))
        if t["status"] != "completed" and not cancelled:
            if t["status"] in ("in_progress", "paused"):
                items_ui.count_panel(int(t["id"]), f"j{t['id']}", task_io, item_counts, item_tot, user["id"])
            c1, c2 = st.columns(2)
            if t["status"] == "in_progress":
                c1.button("Pause", key=f"jpause_{t['id']}", icon=":material/pause:", width="stretch",
                          on_click=services.set_task_status, args=(int(t["id"]), "paused"))
            else:
                c1.button("Resume" if t["status"] == "paused" else "Start", key=f"jstart_{t['id']}", type="primary",
                          icon=":material/play_arrow:", width="stretch", disabled=bool(waiting),
                          help=f"Waiting for: {', '.join(waiting)}" if waiting else "Puts the people assigned to the task on its clock.",
                          on_click=services.set_task_status, args=(int(t["id"]), "in_progress"), kwargs={"crew": True})
            with c2.popover("Finish task", icon=":material/stop_circle:", width="stretch", key=f"jfin-pop-{t['id']}",
                            disabled=bool(waiting) and t["status"] == "pending"):
                st.caption("Stops the timer and marks the task done. Confirm the material actually used. What was taken from lots is already out of stock; the rest is taken out now.")
                used = {}
                start, covered = services.finish_defaults([(int(r.tm_id), int(r.material_id), r.qty_required) for r in mine.itertuples()],
                                                          {int(m): float(q) for m, q in my_draws.groupby("material_id")["qty"].sum().items()})
                for r in mine.itertuples():
                    used[int(r.tm_id)] = st.number_input(f"{r.name} ({r.unit})", min_value=0.0, value=start[int(r.tm_id)],
                                                         step=1.0, format="%.3f", key=f"jused_{t['id']}_{r.tm_id}")
                    if used[int(r.tm_id)] - covered[int(r.tm_id)] > float(r.stock_qty):
                        st.warning(f"The system shows only {float(r.stock_qty):g} {r.unit} of {r.name} in stock. You can still finish; "
                                   "stock will show below zero until the count is checked.")
                if mine.empty:
                    st.caption("No materials recorded for this task.")
                item_keys = items_ui.finish_inputs(int(t["id"]), f"j{t['id']}", task_io, item_counts, item_tot,
                                                   int(t["scope_id"]) if util.nn(t["scope_id"]) is not None else None)
                st.button("Mark as done", key=f"jdone_{t['id']}", type="primary", width="stretch", on_click=_finish_task,
                          args=(int(t["id"]), list(used), f"{t['name']} ({job['job_number']})", item_keys))
        elif t["status"] == "completed":
            if st.button("Print barcode", key=f"jlbl_{t['id']}", icon=":material/qr_code_2:", width="stretch",
                         help="The label of a skid of the parts this task made."):
                label_ui.open_label(int(t["id"]))
        b1, b2 = st.columns(2)
        with b1.popover("Assign operators", icon=":material/person_add:", width="stretch", key=f"asg-pop-{t['id']}"):
            everyone = st.toggle("Show everyone", key=f"anyd_{t['id']}",
                                 help="By default only the people chosen for the task's step are listed (the people of its department when none is chosen yet).")
            eligible = (emps["id"] if everyone else pool_for(t["department_id"], util.nn(t["step"]))[0]["id"]).tolist()
            current = [int(e) for e in t["assignee_ids"]]
            st.multiselect("Assigned to", list(dict.fromkeys(eligible + current)), default=current,
                                    key=f"asg_{t['id']}", format_func=person,
                                    help="Leave empty to put the task in the department queue.")
            st.button("Save assignees", key=f"sv_{t['id']}", type="primary", width="stretch", on_click=_save_assignees, args=(int(t["id"]),))
        with b2.popover("More", icon=":material/more_horiz:", width="stretch", key=f"more-pop-{t['id']}"):
            if t["status"] == "completed":
                st.caption("Finished tasks can't be edited.")
                if is_admin and st.button("Reopen task", key=f"danger-reopen-{t['id']}", icon=":material/undo:", width="stretch"):
                    reopen_ui.open_reopen(t, user["id"])            # asks what happens to the parts it counted and the labels it made
            elif st.button("Edit task", key=f"edtask_{t['id']}", icon=":material/edit:", width="stretch"):
                ui.show_dialog(edit_task_dialog, t)
            if st.button("Delete task", key=f"danger-deltask-{t['id']}", icon=":material/delete:", width="stretch"):
                reopen_ui.open_delete(t, user["id"])          # asks what happens to the parts it counted and the labels it made


# a job with scopes lists its tasks under each scope (tasks without a scope last); a job without scopes is the flat list as before
scopes = db.df("SELECT id, number, title, description FROM scopes WHERE job_id = :j ORDER BY sequence", j=int(job_id))
if scopes.empty:
    for t in tasks.to_dict("records"):
        task_card(t)
else:
    groups = [(sc, tasks[tasks["scope_id"] == sc["id"]]) for sc in scopes.to_dict("records")]
    all_items = items.items_df(scopes["id"].tolist())                  # the parts of every scope of the job, one query
    all_links = items.links_df(scopes["id"].tolist())                  # what goes into what
    loose = tasks[tasks["scope_id"].isna()]
    for sc, grp in groups + ([(None, loose)] if not loose.empty else []):
        done = int((grp["status"] == "completed").sum())
        title = (f'Scope <span class="numchip scope">{ui.e(sc["number"])}</span>' + (f' {ui.e(util.nn(sc["title"]))}' if util.nn(sc["title"]) else "")) if sc else "No scope"
        with st.container(key=f"scope-head-{sc['id'] if sc else 0}"):   # stays one row on a phone (CSS in ui.py)
            h1, h2 = st.columns([5, 1], vertical_alignment="center")
            h1.html(f'<p class="sec" style="margin:.8rem 0 .1rem;border-left:8px solid {ui.scope_colour([(r.status, util.nn(r.due_date)) for r in grp.itertuples()]) if sc else "#8A949B"};padding-left:.6rem">{title} <span class="il-sub">· {done} of {len(grp)} tasks done</span></p>'
                    + (f'<div class="jt-meta">{ui.e(util.nn(sc["description"]))}</div>' if sc and util.nn(sc["description"]) else ""))
            if sc:
                with h2.popover("", icon=":material/more_horiz:", key=f"scope-pop-{sc['id']}"):
                    if st.button("Add task here", key=f"sc_add_{sc['id']}", icon=":material/add:", width="stretch"):
                        ss["_new_task_scope"] = int(sc["id"])
                        ui.show_dialog(add_task_dialog, int(job_id))
                    if st.button("Edit scope", key=f"sc_edit_{sc['id']}", icon=":material/edit:", width="stretch"):
                        ui.show_dialog(edit_scope_dialog, sc)
                    if st.button("Delete scope", key=f"danger-delscope-{sc['id']}", icon=":material/delete:", width="stretch"):
                        ui.confirm("Delete this scope?", f"“{ui.scope_name(sc['number'], sc['title'])}” is removed with its list of parts and assemblies; its tasks are kept and go directly under the job.",
                                   "Yes, delete the scope", lambda i=int(sc["id"]): services.delete_scope(i), keep_label="No, keep it")
        if sc:
            items_ui.items_section(sc, all_items[all_items["scope_id"] == sc["id"]], all_links[all_links["scope_id"] == sc["id"]])
        if grp.empty:
            st.caption("No tasks in this scope yet.")
        for t in sorted(grp.to_dict("records"), key=lambda t: (ui.urgency(t["status"], util.nn(t["due_date"])), t["sequence"])):
            task_card(t)

focus = ss.pop("_focus_task", None)
if focus is not None:      # arrived from the Tree: bring that task into view and outline it for a moment
    st.html("<script>setTimeout(function(){var x=document.getElementById('task-" + str(int(focus)) + "');if(x){x.scrollIntoView({block:'center'});"
            "var c=x.closest('[class*=\"st-key-jt-\"]');if(c){c.style.outline='3px solid #2C5A7E';setTimeout(function(){c.style.outline='';},2500);}}},500);</script>",
            unsafe_allow_javascript=True)
