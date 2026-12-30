"""Task generator: from a scope's tree (what is needed, the route of every item, the material note of the parts) to the tasks of the departments.

One task per step and material group: the parts that go through the same steps up to this one and are made of the same material share a task, so a cutting
task is one nesting run. Sub-assemblies and assemblies not given a route go through N (fitting), the step of every assembly process. A part with no route
starts at the step of the first cutting rule its material note matches, and a part with neither is left out and listed. Each task makes the items of its group
(the quantity the scope needs), uses what the recipes ask for (at the first step of its route only), waits for the task of the step before and for the tasks that make what it uses.
plan() only reads; create() makes all the tasks or none, and never makes a task again for an item and step that a task of the scope already makes."""
import pandas as pd
from sqlalchemy import text

from merp import audit, db, items, services, steps

DEFAULT_ASSEMBLY_STEP = "N"
LEVEL_PLURAL = {"part": "parts", "subassembly": "sub-assemblies", "assembly": "assemblies"}


def util_nn(v):
    return None if v is None or (isinstance(v, float) and v != v) else (str(v).strip() or None)


# ---------------------------------------------------------------- the cutting rules
def rules_df() -> pd.DataFrame:
    return db.df("SELECT id, pattern, step FROM step_rules ORDER BY position, id")


def add_rule(pattern: str, step: str) -> None:
    pattern, step = " ".join(str(pattern or "").split()), str(step or "").strip().upper()
    if not pattern:
        raise ValueError("Write the words the material note must contain (for example: 3/4 aluminum).")
    if len(pattern) > 80:
        raise ValueError("The words are too long (80 characters at most).")
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT 1 FROM process_steps WHERE letter = :l AND active"), {"l": step}).scalar() is None:
            raise ValueError(f"There is no active step {step}.")
        if conn.execute(text("SELECT 1 FROM step_rules WHERE lower(pattern) = lower(:p)"), {"p": pattern}).scalar():
            raise ValueError("There is already a rule for these words.")
        conn.execute(text("INSERT INTO step_rules (pattern, step, position) VALUES (:p, :s, (SELECT COALESCE(MAX(position), 0) + 1 FROM step_rules))"),
                     {"p": pattern, "s": step})
        audit.record("step_rule.add", "step", None, {"pattern": pattern, "step": step}, conn=conn)


def delete_rule(rule_id: int) -> None:
    with db.get_engine().begin() as conn:
        row = conn.execute(text("DELETE FROM step_rules WHERE id = :i RETURNING pattern, step"), {"i": int(rule_id)}).first()
        if row:
            audit.record("step_rule.delete", "step", None, {"pattern": row[0], "step": row[1]}, conn=conn)


def _words(s: str) -> list[str]:
    return [w for w in s.lower().replace(",", " ").split() if w]


def rule_step(material: str | None, rules: pd.DataFrame) -> str | None:
    """The step of the first rule whose words are ALL in the material note (any order, not case-sensitive), or None."""
    note = " ".join(_words(material or ""))
    for r in rules.itertuples():
        if all(w in note for w in _words(r.pattern)):
            return r.step
    return None


# ---------------------------------------------------------------- the plan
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
    routes = steps.routes(df["id"])
    names = steps.names()
    sdf = steps.steps_df(active_only=False).set_index("letter")
    rules = rules_df()
    covered = {(int(r.item_id), r.step) for r in db.df_fresh(
        "SELECT ti.item_id, t.step FROM task_items ti JOIN tasks t ON t.id = ti.task_id WHERE t.scope_id = :s AND ti.role = 'output' AND t.step IS NOT NULL", s=scope_id).itertuples()}
    groups: dict[tuple, dict] = {}
    last_key: dict[int, tuple] = {}                    # item -> the group of its last step
    skipped: list[str] = []
    for r in df.itertuples():
        iid = int(r.id)
        route = list(routes.get(iid, []))
        if not route:
            first = rule_step(util_nn(r.material), rules) if r.level == "part" else DEFAULT_ASSEMBLY_STEP
            if first is None:
                skipped.append(r.part_number)
                continue
            route = [first]
        mat = (util_nn(r.material) or "") if r.level == "part" else ""
        prev = None
        for pos, step in enumerate(route):
            key = (r.level, mat, tuple(route[:pos + 1]))
            if (iid, step) in covered:                 # a task of this scope already makes this item at this step: do not make it twice
                prev = key if key in groups else prev
                continue
            g = groups.setdefault(key, {"key": key, "step": step, "level": r.level, "material": mat, "outputs": {}, "numbers": [], "waits": set()})
            g["outputs"][iid] = int(r.qty_needed)
            g["numbers"].append(r.part_number)
            if prev is not None and prev != key:
                g["waits"].add(prev)
            prev = key
        if prev is not None:
            last_key[iid] = prev
    if skipped:
        out["notes"].append("Left out, because they have no steps and no cutting rule fits their material: " + ", ".join(skipped)
                            + ". Give them steps in Edit steps, or add a cutting rule, then generate again.")
    # what a task uses: what the recipes ask for, but only at the FIRST step of an item's route (the pieces go in once); it waits for the tasks that make those
    for g in groups.values():
        need = items.recipe_inputs(g["outputs"]) if len(g["key"][2]) == 1 else {}
        g["inputs"] = {int(i): int(q) for i, q in need.items()}
        for cid in g["inputs"]:
            k = last_key.get(cid)
            if k is not None and k != g["key"] and k in groups:
                g["waits"].add(k)
    order = sorted(groups.values(), key=lambda g: (items.RANK[g["level"]], len(g["key"][2]), sdf.index.get_loc(g["step"]) if g["step"] in sdf.index else 99, g["material"]))
    index = {g["key"]: n for n, g in enumerate(order)}
    missing = set()
    for n, g in enumerate(order):
        st_ = sdf.loc[g["step"]] if g["step"] in sdf.index else None
        dep_id = int(st_["department_id"]) if st_ is not None and pd.notna(st_["department_id"]) else None
        if dep_id is None:
            missing.add(g["step"])
        what = LEVEL_PLURAL[g["level"]]
        title = f"{names.get(g['step'], g['step'])} · {g['material']}" if g["material"] else f"{names.get(g['step'], g['step'])} · {what}"
        out["tasks"].append({"key": n, "step": g["step"], "name": title, "department_id": dep_id,
                             "department": (st_["department"] if st_ is not None and pd.notna(st_["department"]) else None),
                             "level": g["level"], "material": g["material"], "outputs": g["outputs"], "inputs": g["inputs"],
                             "waits": sorted(index[k] for k in g["waits"] if k in index), "numbers": g["numbers"]})
    for letter in sorted(missing):
        out["blocked"].append(f"Step {letter} ({names.get(letter, letter)}) has no department. Choose it in Setups > Steps.")
    if not out["tasks"] and not out["blocked"]:
        out["notes"].append("Nothing to make: every item with steps already has its tasks." if not skipped else "Nothing to make yet.")
    return out


# ---------------------------------------------------------------- making the tasks
def create(scope_id: int, wanted: dict | None = None) -> list[int]:
    """Make the tasks of plan(scope_id) (or of `wanted`, a plan the person looked at: it is made again and must still be the same), all or none.
    Returns the new task ids. ValueError when something is blocked or the scope changed since the preview."""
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
        ids: list[int] = []
        for t in p["tasks"]:
            desc = "Made by the task generator: " + ", ".join(t["numbers"])
            ids.append(services.add_task_in(conn, job_id, t["name"], desc, t["department_id"], None, None, None, [], [],
                                            prereq_ids=[ids[w] for w in t["waits"]], scope_id=scope_id, inputs=t["inputs"], outputs=t["outputs"], step=t["step"]))
        audit.record("tasks.generate", "scope", scope_id, {"tasks": len(ids)}, conn=conn)
        return ids
