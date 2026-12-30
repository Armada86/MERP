"""Setups: where employees, departments and materials are created and changed (administrators only).
The other pages show status; jobs and tasks are managed on the Jobs & tasks page."""
import pandas as pd
import streamlit as st

from merp import audit, auth, catalog, db, live, services, ui, util
from merp import generate
from merp import steps as steps_mod
from merp import shop_layout_ui
from merp.shop_layout_ui import shop_layout_area

user = auth.current_user()
if user["role"] not in ui.SETUP_AREAS:
    st.error("Setups is for administrators only.")
    st.stop()

st.title("Setups")
st.caption("Add and change employees, materials, departments, the stations of the shop plan, steps and assignments. Jobs and tasks are on the Jobs & tasks page.")

AREA_ICONS = {"Employees": "badge", "Departments": "apartment", "Materials": "inventory_2", "Stations": "map", "Steps": "pin", "Assignment": "account_tree"}
areas = ui.SETUP_AREAS[user["role"]]
ss = st.session_state
pref = ss.pop("_setups_area_pref", None)          # set by "Edit in Setups" on the status pages
if pref in areas:
    ss["setups_area"] = pref
area = st.segmented_control("Area", areas, default=None if "setups_area" in ss else areas[0],
                            key="setups_area", label_visibility="collapsed",
                            format_func=lambda a: f":material/{AREA_ICONS[a]}: {a}") or areas[0]


def yes_no(v):
    return "Active" if v else "Inactive"


# =============================================================================== Employees
def employees_area():
    emps = db.df("""
        SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id,
               d.name AS department, e.active
        FROM employees e LEFT JOIN departments d ON d.id = e.department_id
        WHERE e.shop_floor          -- office accounts are on the Accounts page
        ORDER BY e.active DESC, e.full_name""")
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    dept_ids = [None] + depts["id"].tolist()
    dept_name = dict(zip(depts["id"], depts["name"])) | {None: "No department"}
    dept_ids_by_name = dict(zip(depts["name"], depts["id"]))

    @st.dialog("Add employee")
    def add_dialog():
        with st.form("add_emp"):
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
                    audit.record("employee.add", "account", new_id, {"username": u, "role": role, "department_id": dept})
                    ui.open_item("su_emp", new_id)
                    live.release()
                    st.rerun()

    table = emps.assign(role_label=emps["role"].str.capitalize(), state=emps["active"].map(yes_no))
    emp_id, mode = ui.master_detail(
        "su_emp", table, emps["id"],
        [ui.Col("Name", "full_name", width="1.4fr"), ui.Col("Username", "username", width="1fr"),
         ui.Col("Role", "role_label", width=".8fr"), ui.Col("Department", "department", width="1fr"),
         ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add employee", lambda: ui.show_dialog(add_dialog)), "bulk": ("Bulk tools", None)},
        empty=("No employees yet", "Use Add employee, or Bulk tools to import from Excel."), back="All employees")

    if mode == "bulk":
        ui.detail_header("su_emp", "Bulk tools")
        tab_depts, tab_import = st.tabs(["Set departments", "Import from Excel"])
        with tab_depts:
            st.caption("Choose a department for each person, then save. Operators need a department to see "
                       "their department queue.")
            if depts.empty:
                ui.empty_state("No departments yet", "Add departments first (Departments area).")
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
                       "Set each person's password afterwards on the Accounts page.")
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
            st.caption("Passwords, switching an account off, unlocking and deleting are on the Accounts page.")
            if st.form_submit_button("Save changes", type="primary"):
                if emp_id == user["id"] and role != "admin":
                    st.error("You cannot change your own role.")
                elif not name.strip():
                    st.error("Enter a full name.")
                else:
                    db.run("UPDATE employees SET full_name=:n, role=:r, department_id=:d WHERE id=:i",
                           n=name.strip(), r=role, d=dept, i=int(emp_id))
                    audit.record("employee.edit", "account", int(emp_id), {"username": row["username"], "before": {
                        "name": row["full_name"], "role": row["role"], "department_id": cur_dept},
                        "after": {"name": name.strip(), "role": role, "department_id": dept}})
                    st.rerun()


# =============================================================================== Departments
def departments_area():
    depts = db.df("SELECT id, name, description, active FROM departments ORDER BY active DESC, name")

    @st.dialog("Add department")
    def add_dialog():
        with st.form("add_dept"):
            name = st.text_input("Name")
            desc = st.text_input("Description")
            if st.form_submit_button("Add department", type="primary"):
                if not name.strip():
                    st.error("Enter a department name.")
                elif name.strip().lower() in depts["name"].str.lower().tolist():
                    st.error("A department with that name already exists.")
                else:
                    new_id = db.scalar("INSERT INTO departments (name, description) VALUES (:n, :d) RETURNING id",
                                       n=name.strip(), d=desc.strip() or None)
                    audit.record("department.add", "department", new_id, {"name": name.strip()})
                    ui.open_item("su_dept", new_id)
                    live.release()
                    st.rerun()

    dept_id, mode = ui.master_detail(
        "su_dept", depts.assign(state=depts["active"].map(yes_no)), depts["id"],
        [ui.Col("Department", "name", width="1.2fr"), ui.Col("Description", "description", width="2fr"),
         ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add department", lambda: ui.show_dialog(add_dialog))},
        empty=("No departments yet", "Use Add department to create the first one."), back="All departments")
    if dept_id is not None:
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
                    audit.record("department.edit", "department", int(dept_id), {"before": {"name": row["name"], "active": bool(row["active"])},
                                                                                   "after": {"name": name.strip(), "active": active}})
                    st.rerun()
                except Exception:
                    st.error("Could not save. Another department may already use that name.")


# =============================================================================== Materials
def materials_area():
    mats = db.df(f"""SELECT m.id, m.name, m.unit, m.thickness, m.length, m.width, m.stock_qty, m.reorder_level, m.active,
                            m.type_id, m.category_id, m.substrate_id, {catalog.NAMES}
                     FROM raw_materials m {catalog.JOIN} ORDER BY m.active DESC, m.name""")

    def dim_inputs(box, row=None, tag="new"):
        get = (lambda k: None) if row is None else (lambda k: util.nn(row[k]))
        out = []
        for col, (label, k) in zip(box, [ ("Thickness (mm)", "thickness"), ("Length (mm)", "length"), ("Width (mm)", "width")]):
            v = get(k)
            out.append(col.number_input(label, min_value=0.0, value=None if v is None else float(v), step=0.1,
                                        format="%.3f", key=f"dim_{k}_{tag}"))
        return out

    @st.dialog("Add material")
    def add_dialog():
        tid, cid, sid = catalog.pick("add_mat")
        catalog.manage("add_mat")
        with st.form("add_mat"):
            name = st.text_input("Name", placeholder="Mild steel plate 10 mm")
            unit = st.text_input("Unit", "pcs", help="For example kg, m, sheet or pcs.")
            th, ln, wd = dim_inputs([st, st, st])
            a, b = st.columns(2)
            stock = a.number_input("Opening stock", min_value=0.0, step=1.0, format="%.3f")
            reorder = b.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f",
                                     help="You get a low-stock warning at or below this amount.")
            if st.form_submit_button("Add material", type="primary"):
                if not name.strip():
                    st.error("Enter a name.")
                else:
                    ui.open_item("su_mat", services.create_material(
                        name.strip(), unit.strip() or "pcs", stock, reorder, tid, cid, sid, th, ln, wd, by=user["id"]))
                    live.release()
                    st.rerun()

    mat_id, mode = ui.master_detail(
        "su_mat", mats.assign(state=mats["active"].map(yes_no)), mats["id"],
        [ui.Col("Material", "name", width="1.6fr"),
         ui.Col("Level", kind="html", fmt=lambda r: ui.e(catalog.describe(r["type_name"], r["category_name"], r["substrate_name"])), width="1.5fr"),
         ui.Col("Size", kind="html", fmt=lambda r: ui.e(catalog.dims(r) or "-"), width="1.1fr", mobile=False),
         ui.Col("Unit", "unit", width=".6fr", mobile=False),
         ui.Col("Reorder at", "reorder_level", kind="num", fmt="{:g}", width=".9fr"),
         ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add material", lambda: ui.show_dialog(add_dialog))},
        empty=("No materials yet", "Use Add material to create the first one."), back="All materials")
    if mat_id is not None:
        row = mats.set_index("id").loc[mat_id]
        ui.detail_header("su_mat", row["name"], "Receive or issue stock on the Materials page.")
        tid, cid, sid = catalog.pick(f"edit_mat_{mat_id}", util.nn(row["type_id"]) and int(row["type_id"]),
                                     util.nn(row["category_id"]) and int(row["category_id"]),
                                     util.nn(row["substrate_id"]) and int(row["substrate_id"]))
        catalog.manage(f"edit_mat_{mat_id}", fragment_rerun=False)
        with st.form(f"edit_mat_{mat_id}"):
            name = st.text_input("Name", row["name"])
            unit = st.text_input("Unit", row["unit"])
            th, ln, wd = dim_inputs([st, st, st], row, mat_id)
            a, b = st.columns(2)
            reorder = a.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                     step=1.0, format="%.3f")
            active = b.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a, type_id=:t, category_id=:c, "
                       "substrate_id=:s, thickness=:th, length=:ln, width=:wd WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, t=tid, c=cid, s=sid,
                       th=th, ln=ln, wd=wd, i=int(mat_id))
                audit.record("material.edit", "material", int(mat_id), {"before": {"name": row["name"], "unit": row["unit"], "reorder_level": float(row["reorder_level"]),
                                                                                   "active": bool(row["active"])},
                                                                         "after": {"name": name.strip(), "unit": unit.strip() or "pcs", "reorder_level": reorder, "active": active}})
                st.rerun()


# =============================================================================== Steps
def steps_area():
    st.caption("The manufacturing steps, one letter each. In a scope's tree each part, sub-assembly and assembly gets the steps it goes through, in order, and a "
               "task has one step. The label made at a task prints its letter big. A step is never deleted, only switched off.")
    sdf = steps_mod.steps_df(active_only=False)

    @st.dialog("Add a step")
    def add_dialog():
        with st.form("add_step"):
            letter = st.text_input("Letter", max_chars=1, help="One letter, A to Z. You can change it later in the step's own page.")
            name = st.text_input("Name", placeholder="Quality check")
            if st.form_submit_button("Add step", type="primary"):
                try:
                    if letter.strip().upper() in sdf["letter"].tolist():
                        raise ValueError(f"The letter {letter.strip().upper()} is already a step.")
                    steps_mod.save_step(letter, name)
                except ValueError as ex:
                    st.error(str(ex))
                else:
                    ui.open_item("su_step", ord(letter.strip().upper()))
                    live.release()
                    st.rerun()

    step_id, mode = ui.master_detail(
        "su_step", sdf.assign(state=sdf["active"].map(yes_no), dept_label=sdf["department"].fillna("none")), sdf["letter"].map(ord),                # (lists open a row by a number: the number of the letter)
        [ui.Col("Letter", "letter", width=".5fr"), ui.Col("Name", "name", width="2fr"), ui.Col("Department", "dept_label", width="1.5fr"), ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add step", lambda: ui.show_dialog(add_dialog))},
        empty=("No steps yet", "Use Add step to create the first one."), back="All steps")
    if step_id is not None:
        step_id = chr(int(step_id))
        row = sdf.set_index("letter").loc[step_id]
        ui.detail_header("su_step", f"{step_id} · {row['name']}")
        with st.form(f"edit_step_{step_id}"):
            new_letter = st.text_input("Letter", step_id, max_chars=1,
                                       help="One letter, A to Z, not used by another step. Everything that uses this step follows the new letter: the routes of parts, "
                                            "tasks, counts, cutting rules, labels in the list and the stations it is assigned to. A label already printed keeps the old letter on paper.")
            name = st.text_input("Name", row["name"])
            active = st.checkbox("Active", bool(row["active"]), help="A switched-off step cannot be added to a part's route or a task any more; what already has it keeps it.")
            deps = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
            dep_ids = [None] + [int(i) for i in deps["id"]]
            dep_names = {None: "none"} | {int(r.id): r.name for r in deps.itertuples()}
            cur = int(row["department_id"]) if pd.notna(row["department_id"]) else None
            dep = st.selectbox("Department", dep_ids, index=dep_ids.index(cur) if cur in dep_ids else 0, format_func=dep_names.get,
                               help="The tasks the generator makes for this step go to this department.")
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    letter = steps_mod.rename(step_id, new_letter)
                    steps_mod.save_step(letter, name, active)
                    steps_mod.set_department(letter, dep)
                    if letter != step_id:
                        ui.open_item("su_step", ord(letter))
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))
    if step_id is None and mode is None:
        _rules_block(sdf)


def _asg_add(dept_id: int, key: str) -> None:
    """Callback of Add stations: the chosen shapes of the plan become stations of the department."""
    errs = []
    for sid in ss.get(key) or []:
        try:
            steps_mod.add_station(dept_id, sid)
        except ValueError as ex:
            errs.append(str(ex))
    ss[key] = []
    ss["_asg_error"] = "\n\n".join(errs) or None


def _asg_remove(dept_id: int, key: str, names: dict) -> None:
    """Callback of Remove station: asks first, because the steps of the station go with it."""
    sid = ss.get(key)
    if not sid:
        return
    ui.confirm("Remove this station?", f"{names.get(sid, 'This station')} is taken off this department and its steps are taken off it. The shape stays in the plan "
               "(Setups > Stations) and tasks that name it keep their department. The steps keep their department.", "Yes, remove it", lambda: steps_mod.remove_station(sid),
               keep_label="Keep it")


def assignment_area():
    """Department -> its stations (shapes of the shop plan, chosen here) -> the steps done at each station."""
    st.caption("Open a department, add its stations (the shapes drawn in Setups > Stations), then choose the steps done at each station and save. "
               "A step you put at a station becomes a step of that department, so the tasks of that step go there. "
               "A step can be at several stations, but only of one department.")
    if ss.get("_asg_error"):
        st.error(ss.pop("_asg_error"))
    ss.pop("_asg_error", None)
    sdf = steps_mod.steps_df(active_only=False)
    names = sdf.set_index("letter")["name"].to_dict()
    label = lambda letter: f"{letter} - {names.get(letter, '')}".rstrip(" -")                      # noqa: E731
    active = set(sdf[sdf["active"]]["letter"])
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    if depts.empty:
        ui.empty_state("No departments yet", "Add departments first (Departments area).")
        return
    placed = steps_mod.station_steps()
    links = shop_layout_ui.station_departments(fresh=True)
    free = shop_layout_ui.free_shapes()
    home = {r.letter: (int(r.department_id) if pd.notna(r.department_id) else None) for r in sdf.itertuples()}
    where: dict[str, int] = {}                                      # the department of each step that sits at a station
    for sid, letters in placed.items():
        for x in letters:
            where[x] = int(links[sid])
    loose_steps = [x for x in sdf["letter"] if x in active and home.get(x) is None]
    if loose_steps:
        st.info("Steps with no department yet: " + ", ".join(label(x) for x in loose_steps) + ". Put them at a station below.")
    for dept in depts.itertuples():
        stns = shop_layout_ui.stations(int(dept.id))
        mine = {x for x, h in home.items() if h == int(dept.id)}
        with st.expander(f"{dept.name} · {len(stns)} station{'s' if len(stns) != 1 else ''}", icon=":material/apartment:", key=f"asg-exp-{dept.id}"):
            if stns:
                with st.form(f"asg_{dept.id}"):
                    picks = {}
                    for sid, nm in stns.items():
                        cur = placed.get(sid, [])
                        options = [x for x in sdf["letter"] if (x in active and where.get(x, int(dept.id)) == int(dept.id)) or x in cur]      # (a step at another department's station is not offered)
                        if any(v not in options for v in ss.get(f"asg-{dept.id}-{sid}", [])):
                            ss.pop(f"asg-{dept.id}-{sid}", None)               # (a step that moved to another department meanwhile: start from what is saved)
                        picks[sid] = st.multiselect(nm, options, default=cur, format_func=label, key=f"asg-{dept.id}-{sid}",
                                                    placeholder="No step yet", help="The steps that are done at this station.")
                    loose = sorted(mine - {x for xs in placed.values() for x in xs})
                    if loose:
                        st.caption("Steps of this department that are at no station yet: " + ", ".join(label(x) for x in loose) + ".")
                    if st.form_submit_button(f"Save {dept.name}", type="primary"):
                        errors, saved = [], 0
                        for sid, letters in picks.items():
                            if sorted(letters) == sorted(placed.get(sid, [])):
                                continue
                            try:
                                steps_mod.set_station_steps(sid, letters)
                                saved += 1
                            except ValueError as ex:
                                errors.append(f"{stns[sid]}: {ex}")
                        if errors:
                            st.error("\n\n".join(errors))
                        elif saved:
                            st.rerun()
                        else:
                            st.info("Nothing changed.")
            else:
                st.caption("No station yet. Add the shapes of the plan where this department works.")
                if mine:
                    st.caption("Steps of this department: " + ", ".join(label(x) for x in sorted(mine)) + ".")
            add_key = f"asg-add-{dept.id}"
            if free:
                a, b = st.columns([4, 1], vertical_alignment="bottom")
                a.multiselect("Add stations", list(free), format_func=free.get, key=add_key, placeholder="Choose shapes of the plan",
                              help="The shapes of the plan (Setups > Stations) that are not a station of a department yet.")
                b.button("Add", key=f"asg-addbtn-{dept.id}", on_click=_asg_add, args=(int(dept.id), add_key), width="stretch", icon=":material/add:")
            else:
                st.caption("Every shape of the plan is already a station of a department. Add a shape in Setups > Stations to have more.")
            if stns:
                rm_key = f"asg-rm-{dept.id}"
                a, b = st.columns([4, 1], vertical_alignment="bottom")
                a.selectbox("Remove a station", list(stns), index=None, format_func=stns.get, key=rm_key, placeholder="Choose a station")
                b.button("Remove", key=f"asg-rmbtn-{dept.id}", on_click=_asg_remove, args=(int(dept.id), rm_key, stns), width="stretch", icon=":material/delete:",
                         disabled=not ss.get(rm_key))


def _rules_block(sdf):
    """Cutting rules: a part with no steps of its own starts at the step of the rule that fits its material and thickness."""
    st.subheader("Cutting rules")
    st.caption("A part that has no steps of its own starts at the step of the rule that fits its material and thickness, for example aluminum · 3/4\" gives "
               "J - Water jet. Leave a box empty to mean any. The tasks generator uses these rules for parts you have not given steps.")
    names = sdf.set_index("letter")["name"].to_dict()
    label = lambda letter: f"{letter} - {names.get(letter, '')}".rstrip(" -")                      # noqa: E731
    rules = generate.rules_df()
    for r in rules.itertuples():
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.markdown(f"**{generate.rule_text(r)}** → {label(r.step)}")
        b.button("Delete", key=f"rule-del-{r.id}", on_click=lambda i=int(r.id): generate.delete_rule(i), width="stretch")
    mats, thick = generate.options()
    with st.form("add_rule", clear_on_submit=True):
        c1, c2, c3 = st.columns([1.2, 1, 1.4])
        material = c1.selectbox("Material", mats, index=None, accept_new_options=True, placeholder="Choose or type a new one",
                                help="Every material already on a part or in a rule is listed. Type a new one and it is offered here and on the parts from then on.")
        thickness = c2.selectbox("Thickness", thick, index=None, accept_new_options=True, placeholder='3/4"')
        letters = [x for x in sdf[sdf["active"]]["letter"]]
        step = c3.selectbox("Step", letters, format_func=label)
        if st.form_submit_button("Add rule", type="primary"):
            try:
                generate.add_rule(material, thickness, step)
                st.rerun()
            except ValueError as ex:
                st.error(str(ex))


{"Employees": employees_area, "Materials": materials_area, "Departments": departments_area, "Stations": shop_layout_area, "Steps": steps_area, "Assignment": assignment_area}[area]()
