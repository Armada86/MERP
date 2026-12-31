"""Manufacturing steps: the list of steps (a letter each: J water jet, L laser ...), the route of a part, sub-assembly or assembly (the steps it goes through,
in order), and the step of a task. Counting at each step is in items.py (pieces counted at a step before the last one of the route are 'through step', not 'made')."""
import pandas as pd
from sqlalchemy import text

from merp import audit, db, permissions


ROLES = {"roll": "Rolling", "brake": "Press brake", "assembly": "Assembly (fitting)"}        # what a step can be for, whatever its letter (Setups > Steps)


def role_letter(role: str, active_only: bool = True) -> str | None:
    """The letter of the step that has this role (roll, brake or assembly): the one Read drawings and the task generator use. None when no step has it
    (or it is switched off, with active_only)."""
    found = db.df("SELECT letter FROM process_steps WHERE role = :r" + (" AND active" if active_only else ""), r=role)["letter"].tolist()
    return found[0] if found else None


@permissions.guard("setup.steps")
def set_role(letter: str, role: str | None, conn=None) -> None:
    """Say what a step is for (roll, brake, assembly; None: nothing special). A role belongs to one step: it is taken off the step that had it.
    ValueError for an unknown role or step."""
    letter = str(letter).strip().upper()
    if role is not None and role not in ROLES:
        raise ValueError("The role of a step is Rolling, Press brake or Assembly.")

    def go(c) -> None:
        c.execute(text("SELECT pg_advisory_xact_lock(hashtext('step_role'))"))
        row = c.execute(text("SELECT role FROM process_steps WHERE letter = :l FOR UPDATE"), {"l": letter}).first()
        if row is None:
            raise ValueError(f"There is no step {letter}.")
        if row[0] == role:
            return
        lost = None
        if role is not None:
            lost = c.execute(text("UPDATE process_steps SET role = NULL WHERE role = :r AND letter <> :l RETURNING letter"), {"r": role, "l": letter}).scalar()
        c.execute(text("UPDATE process_steps SET role = :r WHERE letter = :l"), {"r": role, "l": letter})
        audit.record("step.role", "step", None, {"letter": letter, "before": row[0], "after": role, "taken_from": lost}, conn=c)

    if conn is not None:
        go(conn)
    else:
        with db.get_engine().begin() as c:
            go(c)


def steps_df(active_only: bool = True) -> pd.DataFrame:
    """The steps with the department that does each (department_id / department, None when none is chosen) and their role (roll, brake, assembly or None)."""
    return db.df("SELECT s.letter, s.name, s.sequence, s.active, s.role, s.department_id, d.name AS department FROM process_steps s "
                 "LEFT JOIN departments d ON d.id = s.department_id" + (" WHERE s.active" if active_only else "") + " ORDER BY s.sequence, s.letter")


@permissions.guard("setup.steps")
def set_department(letter: str, department_id: int | None, conn=None) -> None:
    """Choose the department that does a step (None: none). The task generator puts the tasks of the step there.
    Refused (ValueError) while the step is assigned to a station that does not belong to the new department: that is changed in Setups > Assignment."""
    letter = str(letter).strip().upper()
    plan = _plan_depts()
    stuck = [s for s in station_ids(letter) if department_id is None or int(department_id) not in plan.get(s, [])]          # stations that are not the new department's
    elsewhere = {d for s in stuck for d in plan.get(s, [])}
    if elsewhere:
        names = ", ".join(sorted(db.df("SELECT name FROM departments WHERE id = ANY(:i)", i=sorted(elsewhere))["name"]))
        raise ValueError(f"{letter} is done at stations of the {names} department. Take it off those stations in Setups > Assignment first.")

    def go(c) -> None:
        if c.execute(text("SELECT 1 FROM process_steps WHERE letter = :l"), {"l": letter}).scalar() is None:
            raise ValueError(f"There is no step {letter}.")
        if department_id is not None and c.execute(text("SELECT 1 FROM departments WHERE id = :d"), {"d": int(department_id)}).scalar() is None:
            raise ValueError("This department no longer exists.")
        c.execute(text("UPDATE process_steps SET department_id = :d WHERE letter = :l"), {"d": None if department_id is None else int(department_id), "l": letter})
        audit.record("step.department", "step", None, {"letter": letter, "department_id": department_id}, conn=c)

    if conn is not None:
        go(conn)
    else:
        with db.get_engine().begin() as c:
            go(c)


def names() -> dict[str, str]:
    """{letter: name} of every step, active or not (a task or a label keeps its letter when the step is switched off)."""
    return dict(db.df("SELECT letter, name FROM process_steps").itertuples(index=False, name=None))


def routes(item_ids) -> dict[int, list[str]]:
    """{item id: [letters in order]} for the items that have a route."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return {}
    out: dict[int, list[str]] = {}
    for r in db.df("SELECT item_id, step FROM item_steps WHERE item_id = ANY(:ids) ORDER BY item_id, position", ids=ids).itertuples():
        out.setdefault(int(r.item_id), []).append(r.step)
    return out


def route_text(letters) -> str:
    return " › ".join(letters or [])


def locked(item_ids) -> set[int]:
    """The items whose route cannot change now: pieces are counted 'through step' on them (taking those counts back unlocks them)."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return set()
    return {int(r.item_id) for r in db.df("SELECT item_id FROM item_movements WHERE item_id = ANY(:ids) AND kind = 'step' GROUP BY item_id HAVING SUM(qty) <> 0", ids=ids).itertuples()}


def _apply(conn, item_id: int, letters: list[str], ok: set[str]) -> list[str]:
    letters = [str(x).strip().upper() for x in letters]
    if len(set(letters)) != len(letters):
        raise ValueError("A step can be in the route only once.")
    row = conn.execute(text("SELECT part_number, scope_id FROM scope_items WHERE id = :i FOR UPDATE"), {"i": item_id}).first()
    if row is None:
        raise ValueError("This item no longer exists.")
    old = [r[0] for r in conn.execute(text("SELECT step FROM item_steps WHERE item_id = :i ORDER BY position"), {"i": item_id})]
    bad = [x for x in letters if x not in ok and x not in old]
    if bad:
        raise ValueError(f"Unknown or switched-off step: {', '.join(bad)}.")
    if letters == old:
        return old
    if conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE item_id = :i AND kind = 'step'"), {"i": item_id}).scalar():
        raise ValueError(f"{row[0]} has pieces counted through its steps, so its route cannot change. Take those counts back first.")
    conn.execute(text("DELETE FROM item_steps WHERE item_id = :i"), {"i": item_id})
    for pos, x in enumerate(letters, 1):
        conn.execute(text("INSERT INTO item_steps (item_id, step, position) VALUES (:i, :s, :p)"), {"i": item_id, "s": x, "p": pos})
    audit.record("item.steps", "scope", int(row[1]), {"part_number": row[0], "before": old, "after": letters}, conn=conn)
    return letters


def set_route(item_id: int, letters: list[str], by: int | None = None) -> list[str]:
    """Replace the route of an item. Letters must be active steps, each once. Refused (ValueError) while pieces are counted 'through step' on it, because
    changing the route would change what counts as made. Returns the new route."""
    with db.get_engine().begin() as conn:
        ok = {r[0] for r in conn.execute(text("SELECT letter FROM process_steps WHERE active"))}
        return _apply(conn, int(item_id), letters, ok)


def set_routes(changes: dict[int, list[str]], by: int | None = None) -> int:
    """Save the routes of several items together: all of them or none (one refused item stops the whole save, with its reason). Returns how many routes changed."""
    n = 0
    with db.get_engine().begin() as conn:
        ok = {r[0] for r in conn.execute(text("SELECT letter FROM process_steps WHERE active"))}
        for item_id in sorted(changes):                        # (in a fixed order, so two saves at once cannot wait for each other)
            before = [r[0] for r in conn.execute(text("SELECT step FROM item_steps WHERE item_id = :i ORDER BY position"), {"i": int(item_id)})]
            if _apply(conn, int(item_id), changes[item_id], ok) != before:
                n += 1
    return n


def toggle(item_id: int, letter: str, by: int | None = None) -> list[str]:
    """A click on a letter: add it at the end of the route, or take it out if it is in the route (the others keep their order)."""
    letter = str(letter).strip().upper()
    cur = routes([item_id]).get(int(item_id), [])
    return set_route(item_id, [x for x in cur if x != letter] if letter in cur else cur + [letter], by)


def suggest(department_name: str | None) -> str | None:
    """The step a department most likely belongs to, by name (a department called Laser -> L). None when no step name fits."""
    d = (department_name or "").strip().lower()
    if len(d) < 3:
        return None
    for r in steps_df().itertuples():
        n = r.name.lower()
        if d == n or d in n or n.split(" (")[0] in d:
            return r.letter
    return None


LETTER_RULE = "A step's letter is one or two letters, A to Z."


def valid_letter(letter: str) -> bool:
    """One or two capital letters A to Z (the same rule as the database)."""
    return 1 <= len(letter) <= 2 and letter.isascii() and letter.isalpha() and letter.isupper()


def code(letter: str) -> int:
    """A number for a step letter (lists open a row by a number): 'A' is 65, 'AB' is 16706. decode() turns it back."""
    return int.from_bytes(str(letter).encode(), "big")


def decode(number) -> str:
    n = int(number)
    return n.to_bytes((n.bit_length() + 7) // 8, "big").decode()


def rename(old: str, new: str) -> str:
    """Change the letter of a step. Everything that uses it follows (routes, tasks, labels, counts, cutting rules, station assignments).
    A label that is already printed keeps the old letter on paper. ValueError when the new letter is not one free letter A to Z."""
    old, new = str(old).strip().upper(), str(new).strip().upper()
    if not valid_letter(new):
        raise ValueError(LETTER_RULE)
    if new == old:
        return old
    with db.get_engine().begin() as conn:
        row = conn.execute(text("SELECT name FROM process_steps WHERE letter = :l FOR UPDATE"), {"l": old}).first()
        if row is None:
            raise ValueError("This step no longer exists.")
        if conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l"), {"l": new}).scalar():
            raise ValueError(f"The letter {new} is already a step.")
        conn.execute(text("UPDATE process_steps SET letter = :n WHERE letter = :o"), {"n": new, "o": old})        # (the references follow: ON UPDATE CASCADE)
        audit.record("step.letter", "step", None, {"before": old, "after": new, "name": row[0]}, conn=conn)
    return new


# ---------------------------------------------------------------- employees: the departments a person works in (Setups > Employees)
# A person can work in several departments (table employee_departments). SQL pieces for the pages that list people (the alias of the employees table is e):
EMP_DEPT_IDS = "ARRAY(SELECT ed.department_id FROM employee_departments ed WHERE ed.employee_id = e.id ORDER BY ed.department_id)"
EMP_DEPT_NAMES = ("(SELECT string_agg(d.name, ', ' ORDER BY d.name) FROM employee_departments ed JOIN departments d ON d.id = ed.department_id "
                  "WHERE ed.employee_id = e.id)")


def employee_departments() -> dict[int, list[int]]:
    """{employee id: [department ids]} of everybody who works in a department."""
    out: dict[int, list[int]] = {}
    for r in db.df_fresh("SELECT employee_id, department_id FROM employee_departments ORDER BY employee_id, department_id").itertuples(index=False):
        out.setdefault(int(r.employee_id), []).append(int(r.department_id))
    return out


@permissions.guard("setup.people")
def set_employee_departments(employee_id: int, department_ids: list[int], conn=None) -> list[int]:
    """Say in which departments a person works (all of them, replacing the old list). ValueError for an unknown person or department, or a switched-off
    department the person was not in already."""
    ids = sorted({int(x) for x in department_ids})
    if conn is None:
        with db.get_engine().begin() as c:
            return set_employee_departments(employee_id, ids, c)
    if conn.execute(text("SELECT 1 FROM employees WHERE id = :e FOR UPDATE"), {"e": int(employee_id)}).scalar() is None:
        raise ValueError("This person no longer exists.")
    have = {r[0]: r[1] for r in conn.execute(text("SELECT id, active FROM departments WHERE id = ANY(:d) ORDER BY id FOR SHARE"), {"d": ids})}
    mine = {r[0] for r in conn.execute(text("SELECT department_id FROM employee_departments WHERE employee_id = :e"), {"e": int(employee_id)})}
    for d in ids:
        if d not in have:
            raise ValueError("This department no longer exists.")
        if not have[d] and d not in mine:
            raise ValueError("This department is switched off.")
    conn.execute(text("DELETE FROM employee_departments WHERE employee_id = :e AND department_id <> ALL(:d)"), {"e": int(employee_id), "d": ids})
    for d in ids:
        conn.execute(text("INSERT INTO employee_departments (employee_id, department_id) VALUES (:e, :d) ON CONFLICT DO NOTHING"), {"e": int(employee_id), "d": d})
    if set(ids) != mine:
        audit.record("employee.departments", "account", int(employee_id), {"before": sorted(mine), "after": ids}, conn=conn)
    return ids


# ---------------------------------------------------------------- stations: the steps done at each station of a department (Setups > Assignment)
def _plan_depts() -> dict[str, list[int]]:
    """{station id: [the departments it belongs to]} for every shape of the shop plan that is a station of a department (Setups > Assignment)."""
    from merp import shop_layout_ui
    return dict(shop_layout_ui.station_departments(fresh=True))


@permissions.guard("setup.stations")
def add_station(department_id: int, station_id: str) -> None:
    """Make a shape of the shop plan (Setups > Stations) a station of a department. A shape can be a station of several departments. ValueError when the shape is
    not in the plan or the department is gone; nothing changes when it is a station of this department already."""
    from merp import shop_layout_ui
    station_id = str(station_id)
    shapes = {str(x["id"]): x for x in shop_layout_ui.plan_shapes()}
    if station_id not in shapes:
        raise ValueError("This shape is no longer in the shop plan.")
    with db.get_engine().begin() as conn:
        dept = conn.execute(text("SELECT name FROM departments WHERE id = :d FOR SHARE"), {"d": int(department_id)}).scalar()
        if dept is None:
            raise ValueError("This department no longer exists.")
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"station:{station_id}"})
        if conn.execute(text("SELECT 1 FROM station_departments WHERE station_id = :s AND department_id = :d"), {"s": station_id, "d": int(department_id)}).scalar():
            return
        conn.execute(text("INSERT INTO station_departments (station_id, department_id) VALUES (:s, :d)"), {"s": station_id, "d": int(department_id)})
        audit.record("station.add", "station", None, {"station": station_id, "department": int(department_id), "name": shop_layout_ui._name(shapes[station_id].get("label"))}, conn=conn)


@permissions.guard("setup.stations")
def remove_station(station_id: str, department_id: int | None = None) -> None:
    """Take a station off a department (off every department when none is given). The steps of that department done at it are taken off it too (a step keeps its
    department); the steps of the station's other departments stay. Tasks that name it keep their department."""
    station_id = str(station_id)
    with db.get_engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"station:{station_id}"})
        gone_d = [r[0] for r in conn.execute(text("DELETE FROM station_departments WHERE station_id = :s" + ("" if department_id is None else " AND department_id = :d")
                                                  + " RETURNING department_id"), {"s": station_id, "d": None if department_id is None else int(department_id)})]
        if not gone_d:
            return
        left = conn.execute(text("SELECT COUNT(*) FROM station_departments WHERE station_id = :s"), {"s": station_id}).scalar()
        if left:                                                    # still a station of another department: only the steps of the departments it left go
            gone = [r[0] for r in conn.execute(text("DELETE FROM station_steps ss USING process_steps p WHERE ss.station_id = :s AND p.letter = ss.step "
                                                    "AND p.department_id = ANY(:d) RETURNING ss.step"), {"s": station_id, "d": gone_d})]
        else:
            gone = [r[0] for r in conn.execute(text("DELETE FROM station_steps WHERE station_id = :s RETURNING step"), {"s": station_id})]
        audit.record("station.remove", "station", None, {"station": station_id, "department": int(gone_d[0]), "departments": sorted(int(x) for x in gone_d), "steps": sorted(gone)}, conn=conn)


def station_ids(letter: str) -> list[str]:
    """The stations (shapes of the plan, still linked to a department) a step is assigned to."""
    live = _plan_depts()
    return [r[0] for r in db.df_fresh("SELECT station_id FROM station_steps WHERE step = :l", l=str(letter).strip().upper()).itertuples(index=False, name=None) if r[0] in live]


def station_steps() -> dict[str, list[str]]:
    """{station id: [letters in the order of the steps]} for the stations that are still in the plan and linked to a department."""
    live = _plan_depts()
    rows = db.df_fresh("SELECT ss.station_id, ss.step FROM station_steps ss JOIN process_steps s ON s.letter = ss.step ORDER BY s.sequence, s.letter")
    out: dict[str, list[str]] = {}
    for r in rows.itertuples(index=False):
        if r.station_id in live:
            out.setdefault(r.station_id, []).append(r.step)
    return out


@permissions.guard("setup.stations")
def set_station_steps(station_id: str, letters: list[str], department_id: int | None = None) -> list[str]:
    """Say which steps of a department are done at a station. The station must be a shape of the plan linked to that department (the department can be left out
    for a station that belongs to one only); every step put there becomes a step of that department (the tasks of the step go to it). A station of several
    departments keeps the steps of its other departments as they are. A step can be at several stations, but only of one department: ValueError when it is
    already done at a station as a step of another one. Returns the letters of this department now at the station."""
    station_id = str(station_id)
    letters = list(dict.fromkeys(str(x).strip().upper() for x in letters))
    plan = _plan_depts()
    of_station = plan.get(station_id) or []
    if not of_station:
        raise ValueError("This shape is not a station of a department (Setups > Assignment).")
    if department_id is None:
        if len(of_station) > 1:
            raise ValueError("This station belongs to several departments: say which department's steps these are.")
        dept = of_station[0]
    else:
        dept = int(department_id)
        if dept not in of_station:
            raise ValueError("This shape is not a station of that department (Setups > Assignment).")
    with db.get_engine().begin() as conn:
        if not conn.execute(text("SELECT 1 FROM departments WHERE id = :d"), {"d": dept}).scalar():
            raise ValueError("The department of this station no longer exists.")
        mine_now = {r[0] for r in conn.execute(text("SELECT step FROM station_steps WHERE station_id = :s"), {"s": station_id})}
        have = {r[0]: (r[1], r[2]) for r in conn.execute(text("SELECT letter, active, department_id FROM process_steps WHERE letter = ANY(:l) ORDER BY letter FOR UPDATE"),
                                                         {"l": sorted(set(letters) | mine_now)})}
        # the steps of this department at the station (a station of one department: all of them); the others belong to its other departments and stay
        own = mine_now if len(of_station) == 1 else {x for x in mine_now if have.get(x, (True, None))[1] in (None, dept)}
        for x in letters:
            if x not in have:
                raise ValueError(f"{x} is not a step.")
            if not have[x][0] and x not in own:
                raise ValueError(f"{x} is switched off in Setups > Steps.")
            if x not in own and have[x][1] not in (None, dept):      # a step of another department: free only while it is done at no station
                at = [r[0] for r in conn.execute(text("SELECT station_id FROM station_steps WHERE step = :x"), {"x": x}) if r[0] in plan]
                if at:
                    name = conn.execute(text("SELECT name FROM departments WHERE id = :d"), {"d": have[x][1]}).scalar()
                    raise ValueError(f"{x} is already done at a station of the {name} department. Take it off there first.")
        conn.execute(text("DELETE FROM station_steps WHERE station_id = :s AND step = ANY(:o) AND step <> ALL(:l)"), {"s": station_id, "o": sorted(own), "l": letters})
        for x in letters:
            conn.execute(text("INSERT INTO station_steps (station_id, step) VALUES (:s, :x) ON CONFLICT DO NOTHING"), {"s": station_id, "x": x})
        conn.execute(text("UPDATE process_steps SET department_id = :d WHERE letter = ANY(:l) AND department_id IS DISTINCT FROM :d"), {"d": dept, "l": letters})
        if set(letters) != own:
            audit.record("station.steps", "station", None, {"station": station_id, "department": dept, "before": sorted(own), "after": sorted(letters)}, conn=conn)
    return letters


@permissions.guard("setup.steps")
def save_step(letter: str, name: str, active: bool = True) -> None:
    """Add a step (a new letter) or rename / switch off an existing one (to change its letter: rename)."""
    letter, name = str(letter).strip().upper(), " ".join(str(name).split())
    if not valid_letter(letter):
        raise ValueError(LETTER_RULE)
    if not name:
        raise ValueError("Give the step a name.")
    with db.get_engine().begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l"), {"l": letter}).scalar()
        if exists:
            conn.execute(text("UPDATE process_steps SET name = :n, active = :a WHERE letter = :l"), {"l": letter, "n": name, "a": active})
        else:
            conn.execute(text("INSERT INTO process_steps (letter, name, sequence, active) VALUES (:l, :n, (SELECT COALESCE(MAX(sequence), 0) + 1 FROM process_steps), :a)"),
                         {"l": letter, "n": name, "a": active})
        audit.record("step.save", "step", None, {"letter": letter, "name": name, "active": active, "new": not exists}, conn=conn)
