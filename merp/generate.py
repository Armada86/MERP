"""Task generator: from a scope's tree (what is needed, the route of every item, the material and thickness of the parts) to the tasks of the departments.

One task per step and material group: the parts that go through the same steps up to this one and are made of the same material share a task, so a cutting
task is one nesting run. Sub-assemblies and assemblies not given a route go through the step that is Assembly (fitting) in Setups > Steps, the step of every assembly process. A part with no route
starts at the step of the cutting rule that fits its material and thickness best, and a part with neither is left out and listed. Each task makes the items of its group
(the quantity the scope needs), uses what the recipes ask for (at the first step of its route only), waits for the task of the step before and for the tasks that make what it uses.
plan() only reads; create() makes all the tasks or none, and never makes a task again for an item and step that a task of the scope already makes."""
import re

import pandas as pd
from sqlalchemy import text

from merp import audit, db, items, permissions, services, shop_plan, steps

LEVEL_PLURAL = {"part": "parts", "subassembly": "sub-assemblies", "assembly": "assemblies"}


def util_nn(v):
    return None if v is None or (isinstance(v, float) and v != v) else (str(v).strip() or None)


# ---------------------------------------------------------------- the cutting rules
def _norm(s: str | None, thickness: bool = False) -> str:
    """A material or thickness for comparing: no capitals, no spaces; a thickness also loses its inch mark (3/4, 3/4", 3/4 in are the same)."""
    t = re.sub(r'[\s"\u201d\u2033]+', "", str(s or "").lower())
    return re.sub(r"(inches|inch|in)$", "", t) if thickness else t


def options() -> tuple[list[str], list[str]]:
    """The materials and the thicknesses to choose from: every one already used on a part or in a rule, so a new one added in either place is offered in
    the other boxes too. Not case-sensitive, the first spelling is kept; sorted."""
    def pick(sql: str, thick: bool) -> list[str]:
        seen: dict[str, str] = {}
        for v in db.df(sql)["v"]:
            v = util_nn(v)
            if v and _norm(v, thick) not in seen:
                seen[_norm(v, thick)] = v
        return sorted(seen.values(), key=lambda x: x.lower())
    return (pick("SELECT material AS v FROM scope_items UNION SELECT material FROM step_rules UNION SELECT name FROM raw_materials WHERE active "
                 "UNION SELECT ms.name FROM material_substrates ms JOIN raw_materials m ON m.substrate_id = ms.id WHERE m.active", False),
            pick("SELECT thickness AS v FROM scope_items UNION SELECT thickness FROM step_rules", True))


def rules_df() -> pd.DataFrame:
    return db.df("SELECT id, material, thickness, pattern, step FROM step_rules ORDER BY position, id")


def rules_of(material: str | None, rules: pd.DataFrame | None = None) -> pd.DataFrame:
    """The cutting rules inside a material (Setups > Materials): the rules whose material is this one (same name, not case-sensitive, spaces ignored)."""
    rules = rules_df() if rules is None else rules
    want = _norm(material)
    return rules[pd.Series([bool(want) and _norm(util_nn(m)) == want for m in rules["material"]], index=rules.index, dtype=bool)]


def rules_outside(material_names, rules: pd.DataFrame | None = None) -> pd.DataFrame:
    """The rules that are in no material: their material is not one of these names (or has none: a rule on a thickness alone, or one made before the two boxes).
    They still work, so the tasks generator keeps using them."""
    rules = rules_df() if rules is None else rules
    known = {_norm(n) for n in material_names}
    return rules[pd.Series([(not _norm(util_nn(m))) or _norm(util_nn(m)) not in known for m in rules["material"]], index=rules.index, dtype=bool)]


@permissions.guard("setup.rules")
def rename_material(old: str, new: str) -> int:
    """A material was renamed in Setups > Materials: the rules inside it follow the new name. Returns how many rules moved."""
    if _norm(old) == _norm(new) and util_nn(old) == util_nn(new):
        return 0
    new = items.clean_material(new)
    n = 0
    with db.get_engine().begin() as conn:
        for r in conn.execute(text("SELECT id, material FROM step_rules")).fetchall():
            if _norm(util_nn(r[1])) and _norm(util_nn(r[1])) == _norm(old):
                conn.execute(text("UPDATE step_rules SET material = :m WHERE id = :i"), {"m": new, "i": r[0]})
                n += 1
        if n:
            audit.record("step_rule.rename", "step", None, {"before": old, "after": new, "rules": n}, conn=conn)
    return n


def rule_text(r) -> str:
    """A rule in words: aluminum · 3/4"  (a rule made before the two boxes shows the words it was made with)."""
    m, t = util_nn(r.material), util_nn(r.thickness)
    if m or t:
        return f"{m or 'any material'} · {t or 'any thickness'}"
    return util_nn(r.pattern) or "?"


@permissions.guard("setup.rules")
def add_rule(material: str | None, thickness: str | None, step: str) -> None:
    """A rule: a part of this material (empty: any) and this thickness (empty: any) starts at this step. At least one of the two is needed."""
    material, thickness = items.clean_material(material), items.clean_material(thickness, "thickness")
    step = str(step or "").strip().upper()
    if not material and not thickness:
        raise ValueError("Choose a material, a thickness, or both.")
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l AND active"), {"l": step}).scalar() is None:
            raise ValueError(f"There is no active step {step}.")
        for r in conn.execute(text("SELECT material, thickness FROM step_rules")):
            if _norm(r[0]) == _norm(material) and _norm(r[1], True) == _norm(thickness, True):
                raise ValueError("There is already a rule for this material and thickness.")
        conn.execute(text("INSERT INTO step_rules (material, thickness, step, position) VALUES (:m, :t, :s, (SELECT COALESCE(MAX(position), 0) + 1 FROM step_rules))"),
                     {"m": material, "t": thickness, "s": step})
        audit.record("step_rule.add", "step", None, {"material": material, "thickness": thickness, "step": step}, conn=conn)


def material_rule(material: str | None, rules: pd.DataFrame | None = None):
    """The cutting rule of a material (Setups > Materials): the one with this material and no thickness (the material already is the thickness). None when it has none."""
    rules = rules_df() if rules is None else rules
    mine = rules_of(material, rules)
    mine = mine[pd.Series([not util_nn(t) for t in mine["thickness"]], index=mine.index, dtype=bool)]
    return None if mine.empty else mine.iloc[0]


@permissions.guard("setup.rules")
def set_material_rule(material: str, step: str) -> None:
    """Say at which step the parts of a material start (the material page has only the step: its thickness is part of the material). Replaces the step of the
    material's rule when it has one. ValueError for a material with no name or a step that is not active."""
    material, step = items.clean_material(material), str(step or "").strip().upper()
    if not material:
        raise ValueError("This material has no name.")
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l AND active"), {"l": step}).scalar() is None:
            raise ValueError(f"There is no active step {step}.")
        old = None
        for r in conn.execute(text("SELECT id, material, step FROM step_rules WHERE thickness IS NULL OR btrim(thickness) = '' ORDER BY id FOR UPDATE")):
            if _norm(r[1]) == _norm(material):
                old = r
                break
        if old is None:
            conn.execute(text("INSERT INTO step_rules (material, thickness, step, position) VALUES (:m, NULL, :s, (SELECT COALESCE(MAX(position), 0) + 1 FROM step_rules))"),
                         {"m": material, "s": step})
        elif old[2] != step:
            conn.execute(text("UPDATE step_rules SET step = :s WHERE id = :i"), {"s": step, "i": old[0]})
        else:
            return
        audit.record("step_rule.set", "step", None, {"material": material, "before": None if old is None else old[2], "after": step}, conn=conn)


@permissions.guard("setup.rules")
def delete_rule(rule_id: int) -> None:
    with db.get_engine().begin() as conn:
        row = conn.execute(text("DELETE FROM step_rules WHERE id = :i RETURNING material, thickness, pattern, step"), {"i": int(rule_id)}).first()
        if row:
            audit.record("step_rule.delete", "step", None, {"material": row[0], "thickness": row[1], "pattern": row[2], "step": row[3]}, conn=conn)


def _words(s: str) -> list[str]:
    return [w for w in s.lower().replace(",", " ").split() if w]


def sheet_materials() -> pd.DataFrame:
    """The materials of Setups > Materials a drawing can be matched with: active ones that have a substrate and a thickness. id, name, substrate, inches (the
    thickness in inches, whatever unit it was typed in). The length and the width of a sheet are not looked at."""
    d = db.df("SELECT m.id, m.name, ms.name AS substrate, m.thickness, m.size_unit FROM raw_materials m JOIN material_substrates ms ON ms.id = m.substrate_id "
              "WHERE m.active AND m.thickness IS NOT NULL ORDER BY m.id")
    d["inches"] = [float(t) / (1.0 if u == "in" else 25.4) for t, u in zip(d["thickness"], d["size_unit"])]
    return d


def _tokens(s: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(s or "").lower()))


def setups_match(material: str | None, thickness: str | None, mats: pd.DataFrame) -> list[dict]:
    """The materials of Setups that a drawing's material and thickness are, best first: [{id, name, substrate, exact}]. The material of the drawing has to match the
    substrate of the sheet (same words in any order; a substrate with fewer words, such as Stainless steel for 316 Stainless Steel, matches too, a longer one that
    holds the drawing's words as well, and the one that says the most wins) and the thickness has to be the sheet's thickness (inches or millimeters, a hair of
    difference allowed). Length and width are not compared."""
    from merp import drawings
    want_t, words = drawings.inches(thickness), _tokens(material)
    if want_t is None or not words or mats is None or mats.empty:
        return []
    hits = []
    for r in mats.itertuples():
        if abs(float(r.inches) - want_t) > max(0.002, 0.01 * max(float(r.inches), want_t)):
            continue
        sub = _tokens(r.substrate)
        if not sub:
            continue
        if _norm(material) == _norm(r.substrate):
            cls = 3
        elif words <= sub:
            cls = 2
        elif sub <= words:
            cls = 1
        else:
            continue
        hits.append(((cls, len(sub)), r))
    best = max((k for k, _ in hits), default=None)
    return [{"id": int(r.id), "name": r.name, "substrate": r.substrate, "exact": k[0] == 3} for k, r in hits if k == best]


def why_no_rule(material: str | None, thickness: str | None, mats: pd.DataFrame | None) -> str:
    """Why no cutting step was found, in words for the person: no material in Setups has this substrate and thickness, or the one that has has no cutting rule."""
    if not util_nn(material) or not util_nn(thickness):
        return "the drawing gives no material or thickness"
    hits = setups_match(material, thickness, mats)
    if hits:
        names = ", ".join(h["name"] for h in hits[:3])
        return f"the material {names} in Setups has no cutting rule (choose its step in Setups > Materials)"
    return (f"no material in Setups has the substrate {material} and the thickness {thickness} (length and width are not compared), and no cutting rule is typed for them")


def rule_step(material: str | None, thickness: str | None, rules: pd.DataFrame, mats: pd.DataFrame | None = None) -> str | None:
    """The first step of the rule that fits best. With mats (sheet_materials): first the cutting rule of the material in Setups whose substrate is the part's material
    and whose thickness is the part's thickness. Then the rules typed with a material and a thickness: a rule with both beats one with only one of them. A part needs the same
    material and thickness as the rule (an empty box in the rule means any). A rule made before the two boxes matches when all its words are in the part's material and thickness."""
    for hit in setups_match(material, thickness, mats):
        r = material_rule(hit["name"], rules)
        if r is not None and util_nn(r["step"]):
            return r["step"]
    m, t = _norm(material), _norm(thickness, True)
    note = " ".join(_words(items.spec(material, thickness)))
    best = None
    for r in rules.itertuples():
        rm, rt = _norm(util_nn(r.material)), _norm(util_nn(r.thickness), True)
        if rm or rt:
            if (rm and rm != m) or (rt and rt != t):
                continue
            score = int(bool(rm)) + int(bool(rt))
        else:
            words = _words(util_nn(r.pattern) or "")
            if not words or not all(w in note for w in words):
                continue
            score = 0
        if best is None or score > best[0]:
            best = (score, r.step)
    return best[1] if best else None


# ---------------------------------------------------------------- the station of a task
def station_loads() -> dict[str, tuple[int, float]]:
    """{station id: (open tasks, their estimated hours)} for the stations that have tasks not completed yet. A task with no station (any station) counts nowhere."""
    d = db.df_fresh("SELECT station_id, COUNT(*) AS n, COALESCE(SUM(estimated_hours), 0) AS h FROM tasks WHERE status <> 'completed' AND station_id IS NOT NULL GROUP BY station_id")
    return {r.station_id: (int(r.n), float(r.h)) for r in d.itertuples()}


def station_candidates(step: str | None, dept_id) -> list[str]:
    """The stations (shapes of the plan) where a task of this step of this department can be done: the stations the step is assigned to (Setups > Assignment) that
    belong to the department, in the order of the plan. Empty when the step is at no station (the task then stays on any station)."""
    if not step or dept_id is None:
        return []
    mine = set(steps.station_ids(step))
    return [sid for sid in shop_plan.stations(int(dept_id)) if sid in mine]


def pick_station(candidates: list[str], load: dict[str, tuple[int, float]]) -> str | None:
    """The only station when there is one; of several, a free one (no open task), otherwise the one with the least work: the fewest open tasks, then the fewest
    estimated hours, then the first in the plan. Counts the pick in load, so the next task goes to another station."""
    return _least_busy(candidates, load)


def _least_busy(candidates: list, load: dict) -> object | None:
    """The candidate with no open task, else the fewest open tasks, then the fewest estimated hours, then the first listed; None without candidates. The pick is added
    to load (one more open task) so the next call goes to another candidate."""
    if not candidates:
        return None
    best = min(candidates, key=lambda s: (load.get(s, (0, 0.0))[0], load.get(s, (0, 0.0))[1]))      # (min keeps the first of equals)
    n, h = load.get(best, (0, 0.0))
    load[best] = (n + 1, h)
    return best


# ---------------------------------------------------------------- the operator of a task
def operator_loads() -> dict[int, tuple[int, float]]:
    """{employee id: (open tasks, their estimated hours)}: the tasks a person is assigned to that are not completed."""
    d = db.df_fresh("SELECT ta.employee_id, COUNT(*) AS n, COALESCE(SUM(t.estimated_hours), 0) AS h FROM task_assignments ta JOIN tasks t ON t.id = ta.task_id "
                    "WHERE t.status <> 'completed' GROUP BY ta.employee_id")
    return {int(r.employee_id): (int(r.n), float(r.h)) for r in d.itertuples()}


def department_operators(dept_id) -> list[int]:
    """The people a task of this department can go to: active shop-floor people who work in the department (Setups > Employees), by name."""
    if dept_id is None:
        return []
    d = db.df_fresh("SELECT e.id FROM employees e JOIN employee_departments ed ON ed.employee_id = e.id WHERE e.active AND e.shop_floor AND ed.department_id = :d ORDER BY e.full_name, e.id",
                    d=int(dept_id))
    return [int(x) for x in d["id"]]


def pick_operator(candidates: list[int], load: dict[int, tuple[int, float]]) -> int | None:
    """The person of the department with no open task; when all are busy, the one with the fewest open tasks, then the fewest estimated hours (the one who comes free
    first). Counts the pick in load."""
    return _least_busy(candidates, load)


def assign_operators(scope_id: int) -> int:
    """Give each open task of the scope that has a department but nobody assigned an operator by the same rule. Returns how many tasks got one."""
    with db.get_engine().begin() as conn:
        conn.execute(text("SELECT 1 FROM scopes WHERE id = :s FOR UPDATE"), {"s": int(scope_id)})
        rows = conn.execute(text("SELECT t.id, t.department_id FROM tasks t WHERE t.scope_id = :s AND t.status <> 'completed' AND t.department_id IS NOT NULL "
                                 "AND NOT EXISTS (SELECT 1 FROM task_assignments ta WHERE ta.task_id = t.id) ORDER BY t.id"), {"s": int(scope_id)}).fetchall()
        load, done = operator_loads(), []
        for tid, dep in rows:
            eid = pick_operator(department_operators(dep), load)
            if eid is not None:
                conn.execute(text("INSERT INTO task_assignments VALUES (:t, :e) ON CONFLICT DO NOTHING"), {"t": tid, "e": eid})
                done.append((tid, eid))
        if done:
            audit.record("tasks.operators", "scope", int(scope_id), {"tasks": [t for t, _ in done]}, conn=conn)
        return len(done)


def tasks_without_operator(scope_id: int) -> int:
    """How many open tasks of the scope have nobody assigned while their department has people (what assign_operators would give one to)."""
    d = db.df_fresh("SELECT t.department_id FROM tasks t WHERE t.scope_id = :s AND t.status <> 'completed' AND t.department_id IS NOT NULL "
                    "AND NOT EXISTS (SELECT 1 FROM task_assignments ta WHERE ta.task_id = t.id)", s=int(scope_id))
    return sum(bool(department_operators(x)) for x in d["department_id"])


def assign_stations(scope_id: int) -> int:
    """Give the open tasks of the scope that have a step but no station the station they would have been given: the only one that does the step, or of several the free
    one or the one with the least work. Returns how many tasks got a station. Tasks that are completed, have no step, or whose step is at no station are left."""
    with db.get_engine().begin() as conn:
        conn.execute(text("SELECT 1 FROM scopes WHERE id = :s FOR UPDATE"), {"s": int(scope_id)})
        rows = conn.execute(text("SELECT id, step, department_id FROM tasks WHERE scope_id = :s AND status <> 'completed' AND step IS NOT NULL AND station_id IS NULL ORDER BY id"),
                            {"s": int(scope_id)}).fetchall()
        load, done = station_loads(), []
        for tid, step, dep in rows:
            sid = pick_station(station_candidates(step, dep), load)
            if sid is not None:
                conn.execute(text("UPDATE tasks SET station_id = :st WHERE id = :t AND station_id IS NULL"), {"st": sid, "t": tid})
                done.append((tid, sid))
        if done:
            audit.record("tasks.stations", "scope", int(scope_id), {"tasks": [t for t, _ in done]}, conn=conn)
        return len(done)


def tasks_without_station(scope_id: int) -> int:
    """How many open tasks of the scope have a step that is done at a station but no station yet (what assign_stations would give one to)."""
    d = db.df_fresh("SELECT step, department_id FROM tasks WHERE scope_id = :s AND status <> 'completed' AND step IS NOT NULL AND station_id IS NULL", s=int(scope_id))
    return sum(bool(station_candidates(r.step, r.department_id)) for r in d.itertuples())


# ---------------------------------------------------------------- the plan
def _covered(scope_id: int) -> dict[tuple, int]:
    """(item, step) -> a task of this scope that already makes the item at that step."""
    covered: dict[tuple, int] = {}
    for r in db.df_fresh("SELECT ti.item_id, t.step, MIN(t.id) AS task_id FROM task_items ti JOIN tasks t ON t.id = ti.task_id "
                         "WHERE t.scope_id = :s AND ti.role = 'output' AND t.step IS NOT NULL GROUP BY ti.item_id, t.step", s=scope_id).itertuples():
        covered[(int(r.item_id), r.step)] = int(r.task_id)
    return covered


def _group_by_route(df, routes: dict, rules, mats, covered: dict) -> tuple[dict, dict, dict]:
    """Items of the same level and material that go through the same steps are made together, one task per step. Returns (groups, last_key, left_out):
    groups {key: {step, level, material, outputs, numbers, waits, after}}, last_key {item: the group of its last step} and left_out, the part numbers
    that get no task: {no_asm, unspecified, skipped}."""
    groups: dict[tuple, dict] = {}
    last_key: dict[int, tuple] = {}                    # item -> the group of its last step
    skipped: list[str] = []                            # no steps and no rule fits their material
    unspecified: list[str] = []                        # no steps and no material at all
    no_asm: list[str] = []                             # sub-assemblies and assemblies with no steps, while no step is the Assembly step
    asm = steps.role_letter("assembly")
    for r in df.itertuples():
        iid = int(r.id)
        route = list(routes.get(iid, []))
        if not route:
            first = rule_step(util_nn(r.material), util_nn(r.thickness), rules, mats) if r.level == "part" else asm
            if first is None:
                if r.level != "part":
                    no_asm.append(r.part_number)
                    continue
                (skipped if util_nn(r.material) or util_nn(r.thickness) else unspecified).append(r.part_number)
                continue
            route = [first]
        mat = items.spec(util_nn(r.material), util_nn(r.thickness)) if r.level == "part" else ""
        same = (_norm(util_nn(r.material)), _norm(util_nn(r.thickness), True)) if r.level == "part" else ("", "")      # 3/4 and 3/4" are one thickness
        prev, prev_task = None, None
        for pos, step in enumerate(route):
            key = (r.level, same, tuple(route[:pos + 1]))
            if (iid, step) in covered:                 # a task of this scope already makes this item at this step: do not make it twice
                prev = key if key in groups else prev
                prev_task = covered[(iid, step)]       # (but the next step waits for that task)
                continue
            g = groups.setdefault(key, {"key": key, "step": step, "level": r.level, "material": mat, "outputs": {}, "numbers": [], "waits": set(), "after": set()})
            if prev_task is not None and prev is None:
                g["after"].add(prev_task)
            prev_task = None
            g["outputs"][iid] = int(r.qty_needed)
            g["numbers"].append(r.part_number)
            if prev is not None and prev != key:
                g["waits"].add(prev)
            prev = key
        if prev is not None:
            last_key[iid] = prev
    return groups, last_key, {"no_asm": no_asm, "unspecified": unspecified, "skipped": skipped}


def _left_out_notes(left_out: dict) -> list[str]:
    """The sentences that say which items got no task and what to do about it."""
    notes = []
    if left_out["no_asm"]:
        notes.append("Left out, because they have no steps and no step is marked as Assembly (fitting): " + ", ".join(left_out["no_asm"])
                     + ". Open the fitting step in Setups > Steps and choose Assembly (fitting), then generate again.")
    if left_out["unspecified"]:
        notes.append("Left out, because they have no steps and no material: " + ", ".join(left_out["unspecified"])
                     + ". Read the materials from the drawings (Read drawings), or choose them in Edit steps (Set material), then generate again.")
    if left_out["skipped"]:
        notes.append("Left out, because they have no steps and no cutting rule fits their material and thickness: " + ", ".join(left_out["skipped"])
                     + ". Give them steps in Edit steps, or choose a cutting step in the material of Setups > Materials whose substrate and thickness they have, then generate again.")
    return notes


def _add_inputs(groups: dict, last_key: dict) -> None:
    """What a task uses: what the recipes ask for, but only at the FIRST step of an item's route (the pieces go in once); it waits for the tasks that make those."""
    for g in groups.values():
        need = items.recipe_inputs(g["outputs"]) if len(g["key"][2]) == 1 else {}
        g["inputs"] = {int(i): int(q) for i, q in need.items()}
        for cid in g["inputs"]:
            k = last_key.get(cid)
            if k is not None and k != g["key"] and k in groups:
                g["waits"].add(k)


def _tasks_of(order: list[dict], sdf, names: dict) -> tuple[list[dict], set]:
    """The tasks of the ordered groups, each with its department, station and operator. Also the steps that have no department (they block the creation)."""
    index = {g["key"]: n for n, g in enumerate(order)}
    missing = set()
    load, people = station_loads(), operator_loads()                 # (the tasks made here count too, so the next one goes to another station or person)
    names_of = {}
    tasks = []
    for n, g in enumerate(order):
        st_ = sdf.loc[g["step"]] if g["step"] in sdf.index else None
        dep_id = int(st_["department_id"]) if st_ is not None and pd.notna(st_["department_id"]) else None
        if dep_id is None:
            missing.add(g["step"])
        what = LEVEL_PLURAL[g["level"]]
        title = f"{names.get(g['step'], g['step'])} · {g['material']}" if g["material"] else f"{names.get(g['step'], g['step'])} · {what}"
        sid = pick_station(station_candidates(g["step"], dep_id), load)
        eid = pick_operator(department_operators(dep_id), people)
        if eid is not None and eid not in names_of:
            names_of[eid] = db.scalar("SELECT full_name FROM employees WHERE id = :i", i=eid)
        tasks.append({"key": n, "step": g["step"], "name": title, "department_id": dep_id, "station_id": sid,
                      "station": (shop_plan.stations(dep_id).get(sid) if sid else None), "employee_id": eid, "employee": names_of.get(eid),
                      "department": (st_["department"] if st_ is not None and pd.notna(st_["department"]) else None),
                      "level": g["level"], "material": g["material"], "outputs": g["outputs"], "inputs": g["inputs"],
                      "waits": sorted(index[k] for k in g["waits"] if k in index), "after": sorted(g["after"]), "numbers": g["numbers"]})
    return tasks, missing


def plan(scope_id: int) -> dict:
    """What generating the tasks of this scope would do, without doing it.
    {tasks: [{key, step, name, department_id, department, level, material, outputs {item: qty}, inputs {item: qty}, waits [keys], numbers [part numbers]}],
     notes: [text], blocked: [text]}  (blocked: something to fix first, nothing can be created while it is not empty)."""
    scope_id = int(scope_id)
    df = items.items_df([scope_id])
    out: dict = {"tasks": [], "notes": [], "blocked": []}
    if df.empty:
        out["blocked"].append("This scope has no parts and assemblies yet.")
        return out
    names = steps.names()
    sdf = steps.steps_df(active_only=False).set_index("letter")
    groups, last_key, left_out = _group_by_route(df, steps.routes(df["id"]), rules_df(), sheet_materials(), _covered(scope_id))
    out["notes"] += _left_out_notes(left_out)
    _add_inputs(groups, last_key)
    order = sorted(groups.values(), key=lambda g: (items.RANK[g["level"]], len(g["key"][2]), sdf.index.get_loc(g["step"]) if g["step"] in sdf.index else 99, g["material"]))
    out["tasks"], missing = _tasks_of(order, sdf, names)
    for letter in sorted(missing):
        out["blocked"].append(f"Step {letter} ({names.get(letter, letter)}) has no department. Put it at a station of a department in Setups > Assignment.")
    if not out["tasks"] and not out["blocked"]:
        out["notes"].append("Nothing to make: every item with steps already has its tasks." if not (left_out["skipped"] or left_out["unspecified"]) else "Nothing to make yet.")
    return out


# ---------------------------------------------------------------- making the tasks
def default_description(task: dict) -> str:
    """The instructions a generated task gets when the person writes none."""
    return "Made by the task generator: " + ", ".join(task["numbers"])


def station_choices(tasks: list[dict]) -> dict[str, str]:
    """{shape id: name} of the stations of the departments of these tasks, for the preview table. Two stations of the same name get their department added."""
    found: dict[str, tuple[str, str]] = {}
    for t in tasks:
        for sid, name in shop_plan.stations(t["department_id"]).items():
            found.setdefault(sid, (name, t["department"] or ""))
    names = [n for n, _ in found.values()]
    return {sid: f"{n} ({dep})" if names.count(n) > 1 else n for sid, (n, dep) in found.items()}


def operator_choices() -> dict[int, str]:
    """{employee id: "Name (departments)"} of everyone who can be put on a task: active shop-floor people, by name."""
    d = db.df_fresh("SELECT e.id, e.full_name, e.username, string_agg(d.name, ', ' ORDER BY d.name) AS departments FROM employees e "
                    "LEFT JOIN employee_departments ed ON ed.employee_id = e.id LEFT JOIN departments d ON d.id = ed.department_id "
                    "WHERE e.active AND e.shop_floor GROUP BY e.id ORDER BY e.full_name, e.id")
    out = {int(r.id): f"{r.full_name} ({util_nn(r.departments) or 'no department'})" for r in d.itertuples()}
    labels = list(out.values())
    return {int(r.id): out[int(r.id)] + (f" · {r.username}" if labels.count(out[int(r.id)]) > 1 else "") for r in d.itertuples()}


def _checked(task: dict, d: dict, can_work: set[int]) -> dict:
    """The fields of one task to create: what the person typed in the preview table (d) over what the plan chose. ValueError names the task and what to fix."""
    at = f"Task #{task['key'] + 1}"
    name = str(d.get("name", task["name"]) or "").strip()
    if not name:
        raise ValueError(f"{at}: enter a task name.")
    start, due = d.get("start_date"), d.get("due_date")
    if start and due and due < start:
        raise ValueError(f"{at}: the due date is before the start date.")
    hours = d.get("est_hours")
    if hours is not None and not 0 <= float(hours) <= 100_000:
        raise ValueError(f"{at}: the hours must be 0 or more.")
    station = d.get("station_id", task["station_id"])
    if station and station not in shop_plan.stations(task["department_id"]):
        raise ValueError(f"{at}: that station does not belong to {task['department'] or 'its department'}. Choose one of its stations, or Any station.")
    people = [int(e) for e in d.get("employee_ids", [task["employee_id"]] if task["employee_id"] else [])]
    if not set(people) <= can_work:
        raise ValueError(f"{at}: one of the people chosen is no longer an active shop-floor employee.")
    return {"name": name, "description": str(d.get("description", default_description(task)) or "").strip(), "start_date": start, "due_date": due,
            "est_hours": float(hours) if hours else None, "station_id": station or None, "employee_ids": list(dict.fromkeys(people))}


def create(scope_id: int, wanted: dict | None = None, details: dict[int, dict] | None = None) -> list[int]:
    """Make the tasks of plan(scope_id) (or of `wanted`, a plan the person looked at: it is made again and must still be the same), all or none.
    details: {task key: what the person typed in the preview table} with any of name, description, start_date, due_date, est_hours, station_id,
    employee_ids; a task or a field that is not there keeps what the plan chose.
    Returns the new task ids. ValueError when something is blocked, a typed field is wrong or the scope changed since the preview."""
    scope_id = int(scope_id)
    with db.get_engine().begin() as conn:
        job_id = conn.execute(text("SELECT job_id FROM scopes WHERE id = :s FOR UPDATE"), {"s": scope_id}).scalar()
        if job_id is None:
            raise ValueError("This scope no longer exists.")
        p = plan(scope_id)
        if p["blocked"]:
            raise ValueError(p["blocked"][0])
        if wanted is not None and [(t["step"], t["outputs"]) for t in wanted["tasks"]] != [(t["step"], t["outputs"]) for t in p["tasks"]]:
            raise ValueError("The scope changed since you looked at the preview. Open Generate tasks again.")
        can_work = set(operator_choices())
        chosen = [_checked(t, (details or {}).get(t["key"], {}), can_work) for t in p["tasks"]]      # every task is checked before the first is made
        ids: list[int] = []
        for t, c in zip(p["tasks"], chosen):
            ids.append(services.add_task_in(conn, job_id, c["name"], c["description"], t["department_id"], c["start_date"], c["due_date"], c["est_hours"], c["employee_ids"], [],
                                            prereq_ids=[ids[w] for w in t["waits"]] + list(t["after"]), station_id=c["station_id"], scope_id=scope_id, inputs=t["inputs"], outputs=t["outputs"], step=t["step"]))
        audit.record("tasks.generate", "scope", scope_id, {"tasks": len(ids)}, conn=conn)
        return ids
