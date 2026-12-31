"""Setups: where employees, departments and materials are created and changed (administrators only).
The other pages show status; jobs and tasks are managed on the Jobs & tasks page."""
import pandas as pd
import streamlit as st

from merp import audit, auth, backup, catalog, db, health, live, permissions, services, shop_plan, util
from screens import catalog_ui, ui
from merp import generate
from merp import steps as steps_mod
from screens.shop_layout_ui import shop_layout_area

user = auth.current_user()
if user["role"] not in ui.SETUP_AREAS:
    st.error("Setups is for administrators only.")
    st.stop()

st.title("Setups")
st.caption("Add and change employees, materials, departments, the stations of the shop plan, steps and assignments. Jobs and tasks are on the Jobs & tasks page.")

AREA_ICONS = {"Employees": "badge", "Departments": "apartment", "Materials": "inventory_2", "Stations": "map", "Steps": "pin", "Assignment": "account_tree", "Health": "checklist", "Backup": "download"}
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
    emps = db.df(f"""
        SELECT e.id, e.employee_no, e.full_name, e.username, e.role, {steps_mod.EMP_DEPT_NAMES} AS department, e.active
        FROM employees e
        WHERE e.shop_floor          -- office accounts are on the Accounts page
        ORDER BY e.active DESC, e.full_name""")
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    dept_name = dict(zip(depts["id"], depts["name"]))
    mine = steps_mod.employee_departments()

    def pick_departments(key: str, current: list[int]):
        """The departments a person works in: every active department, and the ones they are in already even if switched off."""
        options = depts["id"].tolist() + [d for d in current if d not in dept_name]
        names = dict(dept_name) | {d: db.scalar("SELECT name FROM departments WHERE id = :d", d=d) for d in current if d not in dept_name}
        return st.multiselect("Departments", options, default=current, format_func=names.get, key=key, placeholder="No department yet",
                              help="A person can work in several departments. In Setups > Assignment the people of a department are offered for its stations and steps.")

    @st.dialog("Add employee")
    def add_dialog():
        with st.form("add_emp"):
            a, b = st.columns(2)
            name = a.text_input("Full name")
            username = b.text_input("Username")
            pw = a.text_input("Initial password (at least 8 characters)", type="password")
            role = b.selectbox("Role", auth.ROLES, index=2, format_func=str.capitalize)
            chosen = pick_departments("add_emp_depts", [])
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
                        "INSERT INTO employees (full_name, username, password_hash, role) VALUES (:n, :u, :p, :r) RETURNING id",
                        n=name.strip(), u=u, p=auth.hash_password(pw), r=role)
                    audit.record("employee.add", "account", new_id, {"username": u, "role": role, "departments": sorted(chosen)})
                    if chosen:
                        steps_mod.set_employee_departments(new_id, chosen)
                    ui.open_item("su_emp", new_id)
                    live.release()
                    st.rerun()

    table = emps.assign(role_label=emps["role"].str.capitalize(), state=emps["active"].map(yes_no))
    emp_id, mode = ui.master_detail(
        "su_emp", table, emps["id"],
        [ui.Col("Name", "full_name", width="1.4fr"), ui.Col("Username", "username", width="1fr"),
         ui.Col("Role", "role_label", width=".8fr"),
         ui.Col("Departments", kind="html", fmt=lambda r: ui.e(util.nn(r["department"]) or "None yet"), width="1.2fr"),
         ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add employee", lambda: ui.show_dialog(add_dialog)), "bulk": ("Bulk tools", None)},
        empty=("No employees yet", "Use Add employee, or Bulk tools to import from Excel."), back="All employees")

    if mode == "bulk":
        ui.detail_header("su_emp", "Import from Excel")
        st.caption("Reads only column A (employee number) and column B (name). A header row is skipped. "
                   "Employees are added as operators, username = employee number; existing numbers are skipped. "
                   "Set each person's password afterwards on the Accounts page, and their departments on their page here.")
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
        current = mine.get(int(emp_id), [])
        ui.detail_header("su_emp", row["full_name"], f"Username {row['username']}")
        with st.form(f"edit_emp_{emp_id}"):
            a, b = st.columns(2)
            name = a.text_input("Full name", row["full_name"])
            role = b.selectbox("Role", auth.ROLES, index=auth.ROLES.index(row["role"]), format_func=str.capitalize)
            chosen = pick_departments(f"edit_emp_depts_{emp_id}", current)
            st.caption("Passwords, switching an account off, unlocking and deleting are on the Accounts page.")
            if st.form_submit_button("Save changes", type="primary"):
                if emp_id == user["id"] and role != "admin":
                    st.error("You cannot change your own role.")
                elif not name.strip():
                    st.error("Enter a full name.")
                else:
                    try:
                        if sorted(chosen) != sorted(current):
                            steps_mod.set_employee_departments(int(emp_id), chosen)
                    except ValueError as ex:
                        st.error(str(ex))
                        return
                    db.run("UPDATE employees SET full_name=:n, role=:r WHERE id=:i", n=name.strip(), r=role, i=int(emp_id))
                    audit.record("employee.edit", "account", int(emp_id), {"username": row["username"], "before": {
                        "name": row["full_name"], "role": row["role"]}, "after": {"name": name.strip(), "role": role}})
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
def _material_rules(mat_id: int, mat_name: str) -> None:
    """The cutting step of a material: a part made of it that has no steps of its own starts there (the tasks generator uses it). The thickness is already part of
    the material, so there is only the step to choose. A part is of this material when the material written on it has this name."""
    sdf = steps_mod.steps_df(active_only=False)
    names = sdf.set_index("letter")["name"].to_dict()
    label = lambda letter: f"{letter} - {names.get(letter, '')}".rstrip(" -")                      # noqa: E731
    st.subheader("Cutting rule")
    st.caption(f"A part made of {mat_name} that has no steps of its own starts at this step. The thickness is already part of the material. "
               "A part is of this material when the material written on it has this name.")
    rule = generate.material_rule(mat_name)
    letters = [x for x in sdf[sdf["active"]]["letter"]]
    now = None if rule is None else rule["step"]
    if now is not None and now not in letters:
        letters.append(now)                                                       # a step switched off since: still shown, so the box is not empty
    with st.form(f"set_rule_{mat_id}", border=False):
        c1, c2 = st.columns([1.6, 1], vertical_alignment="bottom")
        step = c1.selectbox("Cutting step", letters, index=letters.index(now) if now in letters else None, format_func=label,
                            placeholder="No rule yet", key=f"rule_step_{mat_id}")
        if c2.form_submit_button("Save rule", type="primary", width="stretch"):
            if step is None:
                st.error("Choose a step.")
            else:
                try:
                    generate.set_material_rule(mat_name, step)
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))
    if rule is not None:
        st.button("Remove the rule", key=f"rule-del-{int(rule['id'])}", on_click=lambda i=int(rule["id"]): generate.delete_rule(i))
    older = generate.rules_of(mat_name)
    older = older[pd.Series([bool(generate.util_nn(t)) for t in older["thickness"]], index=older.index, dtype=bool)]
    if not older.empty:                                                           # rules made when a thickness was asked for: still working, can be deleted
        st.caption("Older rules of this material with a thickness (they still work and win over the rule above for that thickness):")
        for r in older.itertuples():
            a, b = st.columns([5, 1], vertical_alignment="center")
            a.markdown(f"**{generate.util_nn(r.thickness)}** → {label(r.step)}")
            b.button("Delete", key=f"rule-del-{r.id}", on_click=lambda i=int(r.id): generate.delete_rule(i), width="stretch")


def _rules_outside(mats) -> None:
    """The rules that are in no material yet (made before the rules moved into materials): they still work; add a material with the same name and they move inside it."""
    sdf = steps_mod.steps_df(active_only=False)
    names = sdf.set_index("letter")["name"].to_dict()
    outside = generate.rules_outside(mats["name"].tolist())
    if outside.empty:
        return
    with st.expander(f"Cutting rules that are in no material yet ({len(outside)})", icon=":material/rule:", key="rules-outside"):
        st.caption("These rules still work. To move one inside a material, add a material with the same name as the one in the rule (Add material), or delete the rule here.")
        for r in outside.itertuples():
            a, b = st.columns([5, 1], vertical_alignment="center")
            a.markdown(f"**{generate.rule_text(r)}** → {r.step} - {names.get(r.step, '')}".rstrip(" -"))
            b.button("Delete", key=f"rule-out-del-{r.id}", on_click=lambda i=int(r.id): generate.delete_rule(i), width="stretch")


def materials_area():
    mats = db.df(f"""SELECT m.id, m.name, m.unit, m.thickness, m.length, m.width, m.size_unit, m.stock_qty, m.reorder_level, m.active,
                            m.type_id, m.category_id, m.substrate_id, {catalog.NAMES}
                     FROM raw_materials m {catalog.JOIN} ORDER BY m.active DESC, m.name""")

    def size_unit_pick(key: str, current: str = "mm") -> str:
        """The unit the size is typed in. Outside the form, so the labels of the three boxes follow the choice at once."""
        return st.radio("Size unit", list(catalog.SIZE_UNITS), index=list(catalog.SIZE_UNITS).index(current) if current in catalog.SIZE_UNITS else 0,
                        format_func=catalog.SIZE_UNITS.get, horizontal=True, key=key,
                        help="The thickness, length and width below are typed in this unit and shown with it (labels, lists and lot labels). "
                             "Changing it does not convert the numbers already typed.")

    def dim_inputs(box, unit, row=None, tag="new"):
        """The three size boxes (text, so a fraction can be typed: 1/8, 1 1/2). Returns what was typed; read_dims turns it into numbers."""
        get = (lambda k: None) if row is None else (lambda k: util.nn(row[k]))
        out = []
        for col, (label, k) in zip(box, [("Thickness", "thickness"), ("Length", "length"), ("Width", "width")]):
            out.append(col.text_input(f"{label} ({unit})", util.format_size(get(k), unit), key=f"dim_{k}_{tag}", max_chars=20,
                                      placeholder="0.125 or 1/8" if unit == "in" else "3 or 12.5",
                                      help="A number or a fraction: 0.125, 1/8, 1 1/2." if unit == "in" else "A number, or a fraction such as 1/2."))
        return out

    def read_dims(*typed):
        """(thickness, length, width) as numbers from what was typed, or None after showing what is wrong."""
        try:
            return tuple(util.parse_size(t) for t in typed)
        except ValueError as ex:
            st.error(str(ex))
            return None

    @st.dialog("Add material")
    def add_dialog():
        tid, cid, sid = catalog_ui.pick("add_mat")
        catalog_ui.manage("add_mat")
        size_unit = size_unit_pick("add_mat_size_unit")
        with st.form("add_mat"):
            name = st.text_input("Name", placeholder="Mild steel plate 10 mm")
            unit = st.text_input("Unit", "pcs", help="What the stock is counted in, for example kg, m, sheet or pcs.")
            th, ln, wd = dim_inputs([st, st, st], size_unit)
            a, b = st.columns(2)
            stock = a.number_input("Opening stock", min_value=0.0, step=1.0, format="%.3f")
            reorder = b.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f",
                                     help="You get a low-stock warning at or below this amount.")
            if st.form_submit_button("Add material", type="primary"):
                dims = read_dims(th, ln, wd)
                if not name.strip():
                    st.error("Enter a name.")
                elif dims is not None:
                    th, ln, wd = dims
                    ui.open_item("su_mat", services.create_material(
                        name.strip(), unit.strip() or "pcs", stock, reorder, tid, cid, sid, th, ln, wd, by=user["id"], size_unit=size_unit))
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
    if mat_id is None:
        _rules_outside(mats)
    if mat_id is not None:
        row = mats.set_index("id").loc[mat_id]
        ui.detail_header("su_mat", row["name"], "Receive or issue stock on the Materials page.")
        tid, cid, sid = catalog_ui.pick(f"edit_mat_{mat_id}", util.nn(row["type_id"]) and int(row["type_id"]),
                                     util.nn(row["category_id"]) and int(row["category_id"]),
                                     util.nn(row["substrate_id"]) and int(row["substrate_id"]))
        catalog_ui.manage(f"edit_mat_{mat_id}", fragment_rerun=False)
        size_unit = size_unit_pick(f"edit_mat_size_unit_{mat_id}", util.nn(row["size_unit"]) or "mm")
        with st.form(f"edit_mat_{mat_id}"):
            name = st.text_input("Name", row["name"])
            unit = st.text_input("Unit", row["unit"], help="What the stock is counted in, for example kg, m, sheet or pcs.")
            th, ln, wd = dim_inputs([st, st, st], size_unit, row, mat_id)
            a, b = st.columns(2)
            reorder = a.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                     step=1.0, format="%.3f")
            active = b.checkbox("Active", bool(row["active"]))
            dims = None
            if st.form_submit_button("Save changes", type="primary"):
                dims = read_dims(th, ln, wd)
            if dims is not None:
                th, ln, wd = dims
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a, type_id=:t, category_id=:c, "
                       "substrate_id=:s, thickness=:th, length=:ln, width=:wd, size_unit=:su WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, t=tid, c=cid, s=sid,
                       th=th, ln=ln, wd=wd, su=size_unit, i=int(mat_id))
                audit.record("material.edit", "material", int(mat_id), {"before": {"name": row["name"], "unit": row["unit"], "reorder_level": float(row["reorder_level"]),
                                                                                   "active": bool(row["active"]), "size_unit": util.nn(row["size_unit"]) or "mm"},
                                                                         "after": {"name": name.strip(), "unit": unit.strip() or "pcs", "reorder_level": reorder, "active": active,
                                                                                   "size_unit": size_unit}})
                generate.rename_material(row["name"], name.strip())                      # the cutting rules inside it follow the new name
                st.rerun()
        _material_rules(int(mat_id), row["name"])


# =============================================================================== Steps
def steps_area():
    st.caption("The manufacturing steps, one letter each. In a scope's tree each part, sub-assembly and assembly gets the steps it goes through, in order, and a "
               "task has one step. The label made at a task prints its letter big. A step is never deleted, only switched off. "
               "Open a step to say what it is used for: Rolling, Press brake or Assembly (fitting), so Read drawings and Generate tasks find them whatever the letters. "
               "Cutting rules are inside the materials (Setups > Materials).")
    sdf = steps_mod.steps_df(active_only=False)

    @st.dialog("Add a step")
    def add_dialog():
        with st.form("add_step"):
            letter = st.text_input("Letter", max_chars=2, help="One or two letters, A to Z (for example L or PB). You can change it later in the step's own page.")
            name = st.text_input("Name", placeholder="Quality check")
            if st.form_submit_button("Add step", type="primary"):
                try:
                    if letter.strip().upper() in sdf["letter"].tolist():
                        raise ValueError(f"The letter {letter.strip().upper()} is already a step.")
                    steps_mod.save_step(letter, name)
                except ValueError as ex:
                    st.error(str(ex))
                else:
                    ui.open_item("su_step", steps_mod.code(letter.strip().upper()))
                    live.release()
                    st.rerun()

    step_id, mode = ui.master_detail(
        "su_step", sdf.assign(state=sdf["active"].map(yes_no), dept_label=sdf["department"].fillna("none"),
                              role_label=sdf["role"].map(lambda r: steps_mod.ROLES.get(r, "") if isinstance(r, str) else "")), sdf["letter"].map(steps_mod.code),                # (lists open a row by a number: the number of the letter)
        [ui.Col("Letter", "letter", width=".5fr"), ui.Col("Name", "name", width="2fr"), ui.Col("Department", "dept_label", width="1.5fr"), ui.Col("Used for", "role_label", width="1.3fr"),
         ui.Col("Status", "state", width=".7fr")],
        actions={"add": ("Add step", lambda: ui.show_dialog(add_dialog))},
        empty=("No steps yet", "Use Add step to create the first one."), back="All steps")
    if step_id is not None:
        step_id = steps_mod.decode(step_id)
        row = sdf.set_index("letter").loc[step_id]
        ui.detail_header("su_step", f"{step_id} · {row['name']}")
        with st.form(f"edit_step_{step_id}"):
            new_letter = st.text_input("Letter", step_id, max_chars=2,
                                       help="One or two letters, A to Z, not used by another step. Everything that uses this step follows the new letter: the routes of parts, "
                                            "tasks, counts, cutting rules, labels in the list and the stations it is assigned to. A label already printed keeps the old letter on paper.")
            name = st.text_input("Name", row["name"])
            active = st.checkbox("Active", bool(row["active"]), help="A switched-off step cannot be added to a part's route or a task any more; what already has it keeps it.")
            deps = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
            dep_ids = [None] + [int(i) for i in deps["id"]]
            dep_names = {None: "none"} | {int(r.id): r.name for r in deps.itertuples()}
            cur = int(row["department_id"]) if pd.notna(row["department_id"]) else None
            dep = st.selectbox("Department", dep_ids, index=dep_ids.index(cur) if cur in dep_ids else 0, format_func=dep_names.get,
                               help="The tasks the generator makes for this step go to this department.")
            role_ids = [None, *steps_mod.ROLES]
            role_names = {None: "Nothing special"} | steps_mod.ROLES
            cur_role = row["role"] if isinstance(row["role"], str) else None
            role = st.selectbox("Used for", role_ids, index=role_ids.index(cur_role) if cur_role in role_ids else 0, format_func=role_names.get,
                                help="Tell the app which step does what, whatever its letter. Rolling: parts with a large bend (a half cylinder). Press brake: parts with a tight bend. "
                                     "Assembly (fitting): assemblies and sub-assemblies, which get this step when they have no route. Read drawings and Generate tasks use these. "
                                     "Only one step can have each; choosing it here takes it off the step that had it.")
            if st.form_submit_button("Save changes", type="primary"):
                try:
                    letter = steps_mod.rename(step_id, new_letter)
                    steps_mod.save_step(letter, name, active)
                    steps_mod.set_department(letter, dep)
                    steps_mod.set_role(letter, role)
                    if letter != step_id:
                        ui.open_item("su_step", steps_mod.code(letter))
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))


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
    ui.confirm("Remove this station?", f"{names.get(sid, 'This station')} is taken off this department and the steps of this department done there are taken off it. "
               "If it is a station of another department too, it stays there with its steps. The shape stays in the plan "
               "(Setups > Stations) and tasks that name it keep their department. The steps keep their department.", "Yes, remove it",
               lambda: steps_mod.remove_station(sid, dept_id), keep_label="Keep it")


def assignment_area():
    """Department -> its stations (shapes of the shop plan, chosen here) -> the steps done at each station."""
    st.caption("Open a department, add its stations (the shapes drawn in Setups > Stations), then choose the steps done at each station and save. "
               "A station can be under several departments (a bench that does fitting and welding is added to both): under each department you choose the steps of that department "
               "done there. A step you put at a station becomes a step of that department, so the tasks of that step go there. "
               "A step can be at several stations, but only of one department. "
               "The people belong to the whole department (Setups > Employees): any of them can work at any station and on any step of it.")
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
    links = shop_plan.station_departments(fresh=True)
    home = {r.letter: (int(r.department_id) if pd.notna(r.department_id) else None) for r in sdf.itertuples()}
    dnames = {int(r.id): r.name for r in depts.itertuples()}
    at_a_station = {x for xs in placed.values() for x in xs}         # the steps that are done at some station of the plan
    loose_steps = [x for x in sdf["letter"] if x in active and home.get(x) is None]
    if loose_steps:
        st.info("Steps with no department yet: " + ", ".join(label(x) for x in loose_steps) + ". Put them at a station below.")
    for dept in depts.itertuples():
        stns = shop_plan.stations(int(dept.id))
        free = shop_plan.addable_shapes(int(dept.id))
        mine = {x for x, h in home.items() if h == int(dept.id)}
        with st.expander(f"{dept.name} · {len(stns)} station{'s' if len(stns) != 1 else ''}", icon=":material/apartment:", key=f"asg-exp-{dept.id}"):
            if stns:
                with st.form(f"asg_{dept.id}"):
                    picks = {}
                    for sid, nm in stns.items():
                        several = len(links.get(sid, [])) > 1
                        cur = [x for x in placed.get(sid, []) if not several or home.get(x) in (None, int(dept.id))]       # (the steps of its other departments are shown there)
                        options = [x for x in sdf["letter"] if (x in active and (x not in at_a_station or home.get(x) == int(dept.id))) or x in cur]   # (a step of another department that is done at a station is not offered)
                        if any(v not in options for v in ss.get(f"asg-{dept.id}-{sid}", [])):
                            ss.pop(f"asg-{dept.id}-{sid}", None)               # (a step that moved to another department meanwhile: start from what is saved)
                        also = [dnames[d] for d in links.get(sid, []) if d != int(dept.id) and d in dnames]
                        picks[sid] = st.multiselect(nm + (" · also in " + ", ".join(also) if also else ""), options, default=cur, format_func=label,
                                                    key=f"asg-{dept.id}-{sid}", placeholder="No step yet", help="The steps of this department that are done at this station.")
                    loose = sorted(mine - at_a_station)
                    if loose:
                        st.caption("Steps of this department that are at no station yet: " + ", ".join(label(x) for x in loose) + ".")
                    if st.form_submit_button(f"Save {dept.name}", type="primary"):
                        errors, saved = [], 0
                        for sid, letters in picks.items():
                            try:
                                several = len(links.get(sid, [])) > 1
                                before = [x for x in placed.get(sid, []) if not several or home.get(x) in (None, int(dept.id))]
                                if sorted(letters) != sorted(before):
                                    steps_mod.set_station_steps(sid, letters, int(dept.id))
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
                              help="Any shape of the plan (Setups > Stations) that is not a station of this department yet. A shape can be a station of several departments, "
                                   "for example a bench for fitting and welding: add it to each of them.")
                b.button("Add", key=f"asg-addbtn-{dept.id}", on_click=_asg_add, args=(int(dept.id), add_key), width="stretch", icon=":material/add:")
            else:
                st.caption("Every shape of the plan is already a station of this department. Add a shape in Setups > Stations to have more.")
            if stns:
                rm_key = f"asg-rm-{dept.id}"
                a, b = st.columns([4, 1], vertical_alignment="bottom")
                a.selectbox("Remove a station", list(stns), index=None, format_func=stns.get, key=rm_key, placeholder="Choose a station")
                b.button("Remove", key=f"asg-rmbtn-{dept.id}", on_click=_asg_remove, args=(int(dept.id), rm_key, stns), width="stretch", icon=":material/delete:",
                         disabled=not ss.get(rm_key))


def _health_go(area_name: str) -> None:
    """Callback of Fix it: open the Setups section where the issue is fixed."""
    ss["_setups_area_pref"] = area_name


def health_area():
    """What is missing or wrong in the setup, so that work does not stop at a message nobody understands. Read only; each issue says where to fix it."""
    st.caption("What the app needs to work by itself: generate tasks, route parts from the drawings, choose a station and an operator. Nothing here is saved. "
               "Fix an issue in its section, then come back: this list is made again every time.")
    issues = health.check()
    n = health.counts(issues)
    if not issues:
        st.success("Everything the app needs is set up.")
        return
    a, b, c = st.columns(3)
    a.metric("Block work", n[health.BLOCKS], help="The app cannot do something until these are fixed.")
    b.metric("To check", n[health.CHECK], help="It works, but gives a worse result, or a number looks wrong.")
    c.metric("Good to know", n[health.INFO])
    if not n[health.BLOCKS]:
        st.success("Nothing blocks the work.")
    cls = {health.BLOCKS: "blocked", health.CHECK: "paused", health.INFO: "pending"}
    for i in issues:
        with st.container(border=True):
            st.html(f'<span class="chip chip-{cls[i["severity"]]}">{ui.e(health.LABEL[i["severity"]])}</span> <strong>{ui.e(i["title"])}</strong>')
            st.caption(i["why"])
            if i["items"]:
                shown = i["items"][:8]
                more = f"<li>… and {len(i['items']) - len(shown)} more</li>" if len(i["items"]) > len(shown) else ""
                st.html("<ul>" + "".join(f"<li>{ui.e(x)}</li>" for x in shown) + more + "</ul>")
            st.caption(i["fix"])
            if i["area"] in areas:
                st.button(f"Open {i['area']}", key=f"health-{i['key']}", on_click=_health_go, args=(i["area"],), icon=":material/arrow_forward:")


def _prepare_backup() -> None:
    """Callback of Prepare a backup: read the whole database into one file (kept for this session) and write who did it in the audit log."""
    permissions.require("backup.download")
    data, manifest = backup.export()
    backup.record_download(manifest, len(data))
    ss["_backup"] = {"name": f"merp-backup-{util.today():%Y-%m-%d}.zip", "data": data, "rows": sum(t["rows"] for t in manifest["tables"].values()),
                     "tables": len(manifest["tables"])}


def backup_area():
    """A safety copy of every job, task, stock figure and name, as one file the administrator keeps. No passwords and no sign-in sessions are in it."""
    st.caption("A safety copy of everything in the app: jobs, tasks, parts, stock, lots, labels, people's names and the audit log. It has no passwords and no sign-in sessions. "
               "Keep the file somewhere private. Do not post it in a chat or an e-mail to people who should not see your jobs.")
    last = backup.last_download()
    if last is None or str(last) == "NaT":
        st.warning("No backup has been made in the app yet.")
    else:
        days = (util.today() - util.local(last).date()).days
        when = f"{util.local(last):%b %d, %Y}"
        ago = "today" if days == 0 else f"{days} day{'s' if days != 1 else ''} ago"
        (st.warning if days > backup.STALE_DAYS else st.success)(f"The last backup was made on {when} ({ago})."
                                                                 + (f" That is more than {backup.STALE_DAYS} days." if days > backup.STALE_DAYS else ""))
    st.button("Prepare a backup", key="backup-prepare", on_click=_prepare_backup, icon=":material/inventory:", type="primary",
              help="Reads the whole database. It takes a few seconds and changes nothing.")
    made = ss.get("_backup")
    if made:
        st.download_button(f"Download {made['name']}", made["data"], file_name=made["name"], mime="application/zip", key="backup-download", icon=":material/download:",
                           help="The file of the backup just prepared.")
        kb = len(made["data"]) / 1024
        st.caption(f"{made['rows']:,} rows from {made['tables']} tables, " + (f"{kb:.0f} KB." if kb < 1024 else f"{kb / 1024:.1f} MB."))
    with st.expander("If something goes wrong"):
        st.markdown("**To undo the last hours or days** (a wrong delete, a bad import), use the database host's own history first: "
                    "in the Neon console choose the project, then *Restore* (or *Branches*), and pick a time before the mistake. "
                    "How far back it can go depends on your Neon plan: please look it up there once and write it down.\n\n"
                    "**To use a backup file** (the host's history does not reach back far enough, or the host is gone): ask for it to be restored with "
                    "`tools/restore_backup.py` (the README explains it). It replaces everything in the database by the file, so it is a decision for you, not a routine. "
                    "After it, everybody signs in again, and one administrator gets a temporary password.")


{"Employees": employees_area, "Materials": materials_area, "Departments": departments_area, "Stations": shop_layout_area, "Steps": steps_area, "Assignment": assignment_area, "Health": health_area, "Backup": backup_area}[area]()
