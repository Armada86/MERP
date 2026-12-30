"""Manufacturing steps: the list of steps (a letter each: J water jet, L laser ...), the route of a part, sub-assembly or assembly (the steps it goes through,
in order), and the step of a task. Counting at each step is in items.py (pieces counted at a step before the last one of the route are 'through step', not 'made')."""
import pandas as pd
from sqlalchemy import text

from merp import audit, db


def steps_df(active_only: bool = True) -> pd.DataFrame:
    """The steps with the department that does each (department_id / department, None when none is chosen)."""
    return db.df("SELECT s.letter, s.name, s.sequence, s.active, s.department_id, d.name AS department FROM process_steps s "
                 "LEFT JOIN departments d ON d.id = s.department_id" + (" WHERE s.active" if active_only else "") + " ORDER BY s.sequence, s.letter")


def set_department(letter: str, department_id: int | None, conn=None) -> None:
    """Choose the department that does a step (None: none). The task generator puts the tasks of the step there.
    Refused (ValueError) while the step is assigned to stations of another department: that is changed in Setups > Assignment."""
    letter = str(letter).strip().upper()
    elsewhere = {d for d in (_plan_depts().get(s) for s in station_ids(letter)) if d is not None and d != department_id}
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


def rename(old: str, new: str) -> str:
    """Change the letter of a step. Everything that uses it follows (routes, tasks, labels, counts, cutting rules, station assignments).
    A label that is already printed keeps the old letter on paper. ValueError when the new letter is not one free letter A to Z."""
    old, new = str(old).strip().upper(), str(new).strip().upper()
    if len(new) != 1 or not new.isalpha() or not new.isascii():
        raise ValueError("A step is one letter, A to Z.")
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


def set_employee_departments(employee_id: int, department_ids: list[int], conn=None) -> list[int]:
    """Say in which departments a person works (all of them, replacing the old list). A person taken out of a department is also taken off the steps of that
    department's stations (Setups > Assignment). ValueError for an unknown person or department, or a switched-off department the person was not in already."""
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
    conn.execute(text("""DELETE FROM station_step_employees x USING station_departments sd
                         WHERE x.employee_id = :e AND sd.station_id = x.station_id AND sd.department_id <> ALL(:d)"""), {"e": int(employee_id), "d": ids})
    if set(ids) != mine:
        audit.record("employee.departments", "account", int(employee_id), {"before": sorted(mine), "after": ids}, conn=conn)
    return ids


# ---------------------------------------------------------------- stations: the steps done at each station of a department (Setups > Assignment)
def _plan_depts() -> dict[str, int | None]:
    """{station id: the department it belongs to} for every shape of the shop plan that is a station of a department (Setups > Assignment)."""
    from merp import shop_layout_ui
    return dict(shop_layout_ui.station_departments(fresh=True))


def add_station(department_id: int, station_id: str) -> None:
    """Make a shape of the shop plan (Setups > Stations) a station of a department. ValueError when the shape is not in the plan, or already belongs to another department."""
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
        cur = conn.execute(text("SELECT d.id, d.name FROM station_departments s JOIN departments d ON d.id = s.department_id WHERE s.station_id = :s"), {"s": station_id}).first()
        if cur is not None:
            if cur[0] == int(department_id):
                return
            raise ValueError(f"{shop_layout_ui._name(shapes[station_id].get('label')) or 'This station'} already belongs to the {cur[1]} department. Remove it there first.")
        conn.execute(text("INSERT INTO station_departments (station_id, department_id) VALUES (:s, :d)"), {"s": station_id, "d": int(department_id)})
        audit.record("station.add", "station", None, {"station": station_id, "department": int(department_id), "name": shop_layout_ui._name(shapes[station_id].get("label"))}, conn=conn)


def remove_station(station_id: str) -> None:
    """Take a station off its department. Its steps are taken off it too (a step keeps its department). Tasks that name it keep their department."""
    station_id = str(station_id)
    with db.get_engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"station:{station_id}"})
        row = conn.execute(text("DELETE FROM station_departments WHERE station_id = :s RETURNING department_id"), {"s": station_id}).first()
        if row is None:
            return
        gone = [r[0] for r in conn.execute(text("DELETE FROM station_steps WHERE station_id = :s RETURNING step"), {"s": station_id})]
        audit.record("station.remove", "station", None, {"station": station_id, "department": int(row[0]), "steps": sorted(gone)}, conn=conn)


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


def set_station_steps(station_id: str, letters: list[str]) -> list[str]:
    """Say which steps are done at a station. The station must be a shape of the plan linked to a department; every step put there becomes a step of that
    department (the tasks of the step go to it). A step can be at several stations, but only of one department: ValueError when it is already at a station of
    another one. Returns the letters now at the station."""
    station_id = str(station_id)
    letters = list(dict.fromkeys(str(x).strip().upper() for x in letters))
    plan = _plan_depts()
    dept = plan.get(station_id)
    if dept is None:
        raise ValueError("This shape is not a station of a department (Setups > Assignment).")
    with db.get_engine().begin() as conn:
        if not conn.execute(text("SELECT 1 FROM departments WHERE id = :d"), {"d": dept}).scalar():
            raise ValueError("The department of this station no longer exists.")
        have = {r[0]: r[1] for r in conn.execute(text("SELECT letter, active FROM process_steps WHERE letter = ANY(:l) ORDER BY letter FOR UPDATE"), {"l": letters})}
        mine = {r[0] for r in conn.execute(text("SELECT step FROM station_steps WHERE station_id = :s"), {"s": station_id})}
        for x in letters:
            if x not in have:
                raise ValueError(f"{x} is not a step.")
            if not have[x] and x not in mine:
                raise ValueError(f"{x} is switched off in Setups > Steps.")
        for other, step in conn.execute(text("SELECT station_id, step FROM station_steps WHERE step = ANY(:l) AND station_id <> :s"), {"l": letters, "s": station_id}):
            if plan.get(other) not in (None, dept):
                name = conn.execute(text("SELECT name FROM departments WHERE id = :d"), {"d": plan[other]}).scalar()
                raise ValueError(f"{step} is already done at a station of the {name} department. Take it off there first.")
        conn.execute(text("DELETE FROM station_steps WHERE station_id = :s AND step <> ALL(:l)"), {"s": station_id, "l": letters})
        for x in letters:
            conn.execute(text("INSERT INTO station_steps (station_id, step) VALUES (:s, :x) ON CONFLICT DO NOTHING"), {"s": station_id, "x": x})
        conn.execute(text("UPDATE process_steps SET department_id = :d WHERE letter = ANY(:l) AND department_id IS DISTINCT FROM :d"), {"d": dept, "l": letters})
        if set(letters) != mine:
            audit.record("station.steps", "station", None, {"station": station_id, "department": dept, "before": sorted(mine), "after": sorted(letters)}, conn=conn)
    return letters


def station_step_employees() -> dict[tuple[str, str], list[int]]:
    """{(station id, step letter): [employee ids]} of the people who do a step at a station (Setups > Assignment); only stations that are still in the plan."""
    live = _plan_depts()
    out: dict[tuple[str, str], list[int]] = {}
    for r in db.df_fresh("SELECT station_id, step, employee_id FROM station_step_employees ORDER BY station_id, step, employee_id").itertuples(index=False):
        if r.station_id in live:
            out.setdefault((r.station_id, r.step), []).append(int(r.employee_id))
    return out


def step_crews() -> dict[tuple[int, str], list[int]]:
    """{(department id, step letter): [employee ids]}: the people chosen for a step at the stations of a department (Setups > Assignment), all stations together."""
    out: dict[tuple[int, str], set[int]] = {}
    for r in db.df("""SELECT sd.department_id, x.step, x.employee_id FROM station_step_employees x
                      JOIN station_departments sd ON sd.station_id = x.station_id""").itertuples(index=False):
        out.setdefault((int(r.department_id), r.step), set()).add(int(r.employee_id))
    return {k: sorted(v) for k, v in out.items()}


def set_station_step_employees(station_id: str, step: str, employee_ids: list[int]) -> list[int]:
    """Say who does a step at a station (all of them, replacing the old list). The step must be at the station, and each person must work in the station's
    department and be active. ValueError otherwise (a person who is already on the list stays even if they were switched off since)."""
    station_id, step = str(station_id), str(step).strip().upper()
    ids = sorted({int(x) for x in employee_ids})
    dept = _plan_depts().get(station_id)
    if dept is None:
        raise ValueError("This shape is not a station of a department (Setups > Assignment).")
    with db.get_engine().begin() as conn:
        if not conn.execute(text("SELECT 1 FROM station_steps WHERE station_id = :s AND step = :x FOR SHARE"), {"s": station_id, "x": step}).scalar():
            raise ValueError(f"{step} is not a step of this station. Save the steps of the station first.")
        mine = {r[0] for r in conn.execute(text("SELECT employee_id FROM station_step_employees WHERE station_id = :s AND step = :x"), {"s": station_id, "x": step})}
        known = {r[0]: (r[1], r[2]) for r in conn.execute(text(
            """SELECT e.id, e.active, EXISTS (SELECT 1 FROM employee_departments ed WHERE ed.employee_id = e.id AND ed.department_id = :d)
               FROM employees e WHERE e.id = ANY(:i) ORDER BY e.id FOR SHARE"""), {"i": ids, "d": dept})}
        for e in ids:
            if e not in known:
                raise ValueError("This person no longer exists.")
            if not known[e][1]:
                raise ValueError("A person must work in the department of the station. Add the department to the person in Setups > Employees first.")
            if not known[e][0] and e not in mine:
                raise ValueError("This person is switched off.")
        conn.execute(text("DELETE FROM station_step_employees WHERE station_id = :s AND step = :x AND employee_id <> ALL(:i)"), {"s": station_id, "x": step, "i": ids})
        for e in ids:
            conn.execute(text("INSERT INTO station_step_employees (station_id, step, employee_id) VALUES (:s, :x, :e) ON CONFLICT DO NOTHING"), {"s": station_id, "x": step, "e": e})
        if set(ids) != mine:
            audit.record("station.employees", "station", None, {"station": station_id, "step": step, "before": sorted(mine), "after": ids}, conn=conn)
    return ids


def save_step(letter: str, name: str, active: bool = True) -> None:
    """Add a step (a new letter) or rename / switch off an existing one (to change its letter: rename)."""
    letter, name = str(letter).strip().upper(), " ".join(str(name).split())
    if len(letter) != 1 or not letter.isalpha() or not letter.isascii():
        raise ValueError("A step is one letter, A to Z.")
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
