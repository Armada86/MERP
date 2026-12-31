"""The parts, sub-assemblies and assemblies of a scope, their recipes, and what each task makes and uses.

Four levels in the shop: raw material (task_materials and lots, not here), parts, sub-assemblies, assemblies. A task turns the level below into the level
it makes: raw material into parts, parts into sub-assemblies, sub-assemblies (and loose parts) into assemblies. Items belong to one scope.
Quantities are whole pieces. This module is business logic only; the screens are in items_ui.py."""
import re

import pandas as pd
from sqlalchemy import text

from merp import audit, db, permissions, steps

LEVELS = ["part", "subassembly", "assembly"]
LEVEL_LABEL = {"part": "Part", "subassembly": "Sub-assembly", "assembly": "Assembly"}
RANK = {level: i for i, level in enumerate(LEVELS)}
MAX_QTY = 1_000_000
# A task that makes an item at a step before the last of its route does not make it "made": the same pieces go on to the next step. So only the tasks
# at the last step (or with no step, or at a step that is not in the item's route) count as planning to make it. (Aliases: ti = task_items, t = tasks.)
_AT_LAST_STEP = """(t.step IS NULL
    OR NOT EXISTS (SELECT 1 FROM item_steps s WHERE s.item_id = ti.item_id AND s.step = t.step)
    OR t.step = (SELECT s.step FROM item_steps s WHERE s.item_id = ti.item_id ORDER BY s.position DESC LIMIT 1))"""
_LEVEL_ORDER = "CASE i.level WHEN 'part' THEN 0 WHEN 'subassembly' THEN 1 ELSE 2 END"


def parse_item_lines(raw: str) -> tuple[list[tuple[str, int, str]], list[str]]:
    """Lines of 'part number, quantity, description' (comma, semicolon or tab between them, so a copy from Excel works).
    Returns ([(number, qty, description)], [what is wrong, by line])."""
    rows, errors, seen = [], [], set()
    for n, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        parts = [p.strip() for p in (line.split("\t", 2) if "\t" in line else re.split(r"[;,]", line, maxsplit=2))]
        number, qty_text, desc = parts[0], (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
        if not number:
            errors.append(f"Line {n}: there is no part number.")
        elif len(number) > 60:
            errors.append(f"Line {n}: the part number is too long (60 characters at most).")
        elif not re.fullmatch(r"\d{1,7}", qty_text) or not 1 <= int(qty_text) <= MAX_QTY:
            errors.append(f"Line {n}: {number}: the quantity must be a whole number from 1 to {MAX_QTY:,} (for example: {number}, 10, Base plate).")
        elif number.lower() in seen:
            errors.append(f"Line {n}: {number} is listed twice.")
        else:
            seen.add(number.lower())
            rows.append((number, int(qty_text), desc))
    return rows, errors


# ---------------------------------------------------------------- reading
def items_df(scope_ids: list[int]) -> pd.DataFrame:
    """Every item of the scopes (one query for a whole job): parts first, then sub-assemblies, then assemblies.
    planned = what the tasks are set to make; made / scrap / used = what has really been counted; made_of = the recipe as text."""
    return db.df(f"""
        SELECT i.id, i.scope_id, i.level, i.part_number, i.description, i.qty_needed, i.material, i.thickness,
               COALESCE((SELECT SUM(ti.qty) FROM task_items ti JOIN tasks t ON t.id = ti.task_id WHERE ti.item_id = i.id AND ti.role = 'output' AND {_AT_LAST_STEP}), 0)::int AS planned,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'made'), 0)::int AS made,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'scrap'), 0)::int AS scrap,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'used'), 0)::int AS used,
               COALESCE((SELECT string_agg(c.qty_per || ' × ' || ci.part_number, ', ' ORDER BY ci.part_number)
                         FROM item_components c JOIN scope_items ci ON ci.id = c.component_id WHERE c.item_id = i.id), '') AS made_of
        FROM scope_items i WHERE i.scope_id = ANY(:ids)
        ORDER BY i.scope_id, {_LEVEL_ORDER}, lower(i.part_number)""", ids=[int(s) for s in scope_ids])


def components_of(item_id: int) -> dict[int, int]:
    d = db.df_fresh("SELECT component_id, qty_per FROM item_components WHERE item_id = :i", i=int(item_id))
    return {int(r.component_id): int(r.qty_per) for r in d.itertuples()}


def full_code(part_number: str, scope_number: str, job_number: str) -> str:
    """The code that says which scope of which job a part belongs to: P001-01-24-003 (part number, scope number, job number). Part numbers
    repeat from scope to scope and job to job; this does not. It is worked out when shown (never stored), so it follows a renumbered scope or job."""
    return "-".join(x for x in (str(part_number or "").strip(), str(scope_number or "").strip(), str(job_number or "").strip()) if x)


def task_items_df(task_ids: list[int]) -> pd.DataFrame:
    """What the tasks make and use, with the item's part number, its full code (part-scope-job) and level."""
    return db.df("""
        SELECT ti.task_id, ti.item_id, ti.role, ti.qty, i.part_number, i.level, i.description,
               i.part_number || '-' || sc.number || '-' || j.job_number AS code
        FROM task_items ti JOIN scope_items i ON i.id = ti.item_id JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id
        WHERE ti.task_id = ANY(:ids)
        ORDER BY ti.task_id, ti.role DESC, lower(i.part_number)""", ids=[int(t) for t in task_ids])


def io_text(df: pd.DataFrame, task_id: int, role: str, full: bool = False) -> str:
    """'10 × P001, 4 × P002' for what a task makes (role 'output') or uses ('input'); full=True: with the full codes ('10 × P001-01-24-003')."""
    d = df[(df["task_id"] == task_id) & (df["role"] == role)]
    return ", ".join(f"{int(r.qty)} × {r.code if full else r.part_number}" for r in d.itertuples())


def stock_df(include_unmade: bool = False) -> pd.DataFrame:
    """The parts, sub-assemblies and assemblies of every scope of every job, as stock: what was made, used by later tasks and scrapped, and what is
    available (made - used). Only items somebody has counted, unless include_unmade. code = part number - scope number - job number.
    Pieces counted at a step that is not the last of the item's route are not made yet, but they exist: 'in_process' says how many are between steps
    and 'progress' where they are ('L 10 · M 4': counted at each step of the route)."""
    d = db.df(f"""
        SELECT i.id, i.level, i.part_number, i.description, i.qty_needed, sc.id AS scope_id, sc.number AS scope_number, sc.title AS scope_title,
               j.id AS job_id, j.job_number, j.status AS job_status, p.name AS project,
               i.part_number || '-' || sc.number || '-' || j.job_number AS code,
               COALESCE(m.made, 0)::int AS made, COALESCE(m.used, 0)::int AS used, COALESCE(m.scrap, 0)::int AS scrap, COALESCE(m.thru, 0)::int AS thru,
               (COALESCE(m.made, 0) - COALESCE(m.used, 0))::int AS available, m.last_at
        FROM scope_items i JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id LEFT JOIN projects p ON p.id = j.project_id
        LEFT JOIN (SELECT item_id, SUM(qty) FILTER (WHERE kind = 'made') AS made, SUM(qty) FILTER (WHERE kind = 'used') AS used,
                          SUM(qty) FILTER (WHERE kind = 'scrap') AS scrap, SUM(qty) FILTER (WHERE kind = 'step') AS thru,
                          MAX(created_at) AS last_at
                   FROM item_movements GROUP BY item_id) m ON m.item_id = i.id
        {"" if include_unmade else "WHERE COALESCE(m.made, 0) <> 0 OR COALESCE(m.used, 0) <> 0 OR COALESCE(m.scrap, 0) <> 0 OR COALESCE(m.thru, 0) <> 0"}
        ORDER BY m.last_at DESC NULLS LAST, j.job_number, lower(sc.number), {_LEVEL_ORDER}, lower(i.part_number)""")
    moving = d["thru"] != 0
    in_process, progress = [0] * len(d), [""] * len(d)
    if moving.any():
        ids = [int(i) for i in d.loc[moving, "id"]]
        route, done = steps.routes(ids), step_progress(ids)
        at = {i: n for n, i in enumerate(int(x) for x in d["id"])}
        for i in ids:
            r, c = route.get(i, []), done.get(i, {})
            n = at[i]
            in_process[n] = sum(max(0, c.get(r[k], 0) - c.get(r[k + 1], 0)) for k in range(len(r) - 1))      # counted at a step, not yet at the next one
            progress[n] = " · ".join(f"{k} {c[k]}" for k in r if c.get(k))
    d["in_process"], d["progress"] = in_process, progress      # (assigned once: one cell at a time is slow on a list of tens of thousands)
    return d


def level_counts() -> dict[str, int]:
    """How many items of each level somebody has counted: the numbers on the Parts, Sub-assemblies and Assemblies tabs of Materials, read without building the
    list itself (stock_df reads every item of every scope; the tabs need only these three numbers until one is opened)."""
    d = db.df("""
        SELECT i.level, COUNT(*) AS n FROM scope_items i
        JOIN (SELECT item_id FROM item_movements GROUP BY item_id
              HAVING COALESCE(SUM(qty) FILTER (WHERE kind = 'made'), 0) <> 0 OR COALESCE(SUM(qty) FILTER (WHERE kind = 'used'), 0) <> 0
                  OR COALESCE(SUM(qty) FILTER (WHERE kind = 'scrap'), 0) <> 0 OR COALESCE(SUM(qty) FILTER (WHERE kind = 'step'), 0) <> 0) m ON m.item_id = i.id
        GROUP BY i.level""")
    c = dict(zip(d["level"], d["n"]))
    return {lv: int(c.get(lv, 0)) for lv in LEVELS}


def made_by(item_id: int) -> pd.DataFrame:
    """The tasks that make or use an item (for the Materials page): job, task, status, role and quantity."""
    return db.df_fresh("""
        SELECT t.id AS task_id, t.sequence, t.name AS task, t.status, ti.role, ti.qty, d.name AS department
        FROM task_items ti JOIN tasks t ON t.id = ti.task_id JOIN departments d ON d.id = t.department_id
        WHERE ti.item_id = :i ORDER BY ti.role DESC, t.sequence""", i=int(item_id))


def task_io(task_id: int) -> tuple[dict[int, int], dict[int, int]]:
    """(inputs, outputs) of a task as {item_id: qty}."""
    d = db.df_fresh("SELECT item_id, role, qty FROM task_items WHERE task_id = :t", t=int(task_id))
    ins = {int(r.item_id): int(r.qty) for r in d.itertuples() if r.role == "input"}
    outs = {int(r.item_id): int(r.qty) for r in d.itertuples() if r.role == "output"}
    return ins, outs


def planned_elsewhere(scope_id: int, task_id: int | None) -> dict[int, int]:
    """What the scope's other tasks are already set to make, per item: the editor starts from what is still missing."""
    d = db.df_fresh("SELECT ti.item_id, SUM(ti.qty)::int AS q FROM task_items ti JOIN tasks t ON t.id = ti.task_id WHERE ti.role = 'output' AND ti.item_id IN "
                    f"(SELECT id FROM scope_items WHERE scope_id = :s) AND ti.task_id IS DISTINCT FROM :t AND {_AT_LAST_STEP} GROUP BY ti.item_id", s=int(scope_id), t=task_id)
    return {int(r.item_id): int(r.q) for r in d.itertuples()}


def recipe_inputs(outputs: dict[int, int]) -> dict[int, int]:
    """What making these outputs takes according to the recipes: {component item: quantity}."""
    if not outputs:
        return {}
    d = db.df_fresh("SELECT item_id, component_id, qty_per FROM item_components WHERE item_id = ANY(:ids)", ids=[int(i) for i in outputs])
    need: dict[int, int] = {}
    for r in d.itertuples():
        need[int(r.component_id)] = need.get(int(r.component_id), 0) + int(r.qty_per) * int(outputs[int(r.item_id)])
    return need


def number_taken(scope_id: int, number: str, item_id: int | None = None) -> bool:
    return bool(db.scalar("SELECT EXISTS (SELECT 1 FROM scope_items WHERE scope_id = :s AND lower(part_number) = lower(:n) AND id IS DISTINCT FROM :i)",
                          s=int(scope_id), n=number.strip(), i=item_id))


# ---------------------------------------------------------------- writing
def _check_qty(qty, what: str) -> int:
    if isinstance(qty, bool) or int(qty) != qty or not 1 <= int(qty) <= MAX_QTY:
        raise ValueError(f"{what}: the quantity must be a whole number from 1 to {MAX_QTY:,}.")
    return int(qty)


def add_items(scope_id: int, level: str, rows: list[tuple[str, int, str]]) -> int:
    """Add parts / sub-assemblies / assemblies to a scope, all or none. Raises ValueError (already there, bad level),
    IntegrityError when somebody else added the same part number at the same moment."""
    if level not in RANK:
        raise ValueError("Choose a level.")
    with db.get_engine().begin() as conn:
        taken = {r[0].lower() for r in conn.execute(text("SELECT part_number FROM scope_items WHERE scope_id = :s"), {"s": scope_id})}
        again = [n for n, _, _ in rows if n.lower() in taken]
        if again:
            raise ValueError("Already in this scope: " + ", ".join(again) + ".")
        for number, qty, desc in rows:
            conn.execute(text("INSERT INTO scope_items (scope_id, level, part_number, description, qty_needed) VALUES (:s, :l, :n, :d, :q)"),
                         {"s": scope_id, "l": level, "n": number.strip(), "d": desc.strip() or None, "q": _check_qty(qty, number)})
        audit.record("item.add", "scope", scope_id, {"level": level, "count": len(rows), "part_numbers": [n for n, _, _ in rows][:50]}, conn=conn)
    return len(rows)


def _used(conn, item_id: int) -> bool:
    """True when something else depends on the item: a recipe (its own or as a component) or a task."""
    return bool(conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM item_components WHERE item_id = :i OR component_id = :i) "
        "OR EXISTS (SELECT 1 FROM task_items WHERE item_id = :i) OR EXISTS (SELECT 1 FROM item_movements WHERE item_id = :i)"), {"i": item_id}).scalar())


def save_item(item_id: int, level: str, number: str, description: str, qty_needed: int, components: dict[int, int], material: str | None = None,
              thickness: str | None = None) -> None:
    """Change an item and its recipe in one go. components: {component item id: quantity per one unit of this item}.
    material, thickness: what it is cut from (None leaves each as it is, an empty text clears it). Raises ValueError for anything the rules refuse; IntegrityError for a part number
    the scope already has."""
    if level not in RANK:
        raise ValueError("Choose a level.")
    number = number.strip()
    if not number:
        raise ValueError("Enter a part number.")
    qty_needed = _check_qty(qty_needed, number)
    with db.get_engine().begin() as conn:
        sid = conn.execute(text("SELECT scope_id FROM scope_items WHERE id = :i"), {"i": item_id}).scalar()
        if sid is not None:
            conn.execute(text("SELECT id FROM scopes WHERE id = :s FOR UPDATE"), {"s": sid})                  # the scope first, as the tree changes do
        cur = conn.execute(text("SELECT scope_id, level, part_number FROM scope_items WHERE id = :i FOR UPDATE"), {"i": item_id}).first()
        if cur is None:
            raise ValueError("This item no longer exists.")
        scope_id = cur[0]
        if level != cur[1] and _used(conn, item_id):
            raise ValueError(f"{cur[2]} is part of a recipe or a task, so its level cannot change. Take it out there first, or add it again at the new level.")
        if level == "part" and components:
            raise ValueError("A part has no recipe: its raw material is set on the task that makes it.")
        comp_rows = {}
        if components:
            for r in conn.execute(text("SELECT id, scope_id, level, part_number FROM scope_items WHERE id = ANY(:ids)"), {"ids": list(components)}):
                comp_rows[r[0]] = r
        for cid, qty in components.items():
            c = comp_rows.get(cid)
            if c is None or c[1] != scope_id:
                raise ValueError("A recipe can only use items of the same scope.")
            if cid == item_id or RANK[c[2]] >= RANK[level]:
                raise ValueError(f"{c[3]} ({LEVEL_LABEL[c[2]].lower()}) cannot go into a {LEVEL_LABEL[level].lower()}: "
                                 "a part goes into a sub-assembly or assembly, a sub-assembly into an assembly.")
            _check_qty(qty, c[3])
        conn.execute(text("UPDATE scope_items SET level = :l, part_number = :n, description = :d, qty_needed = :q WHERE id = :i"),
                     {"l": level, "n": number, "d": description.strip() or None, "q": qty_needed, "i": item_id})
        if material is not None:
            conn.execute(text("UPDATE scope_items SET material = :m WHERE id = :i"), {"m": clean_material(material), "i": item_id})
        if thickness is not None:
            conn.execute(text("UPDATE scope_items SET thickness = :m WHERE id = :i"), {"m": clean_material(thickness, "thickness"), "i": item_id})
        conn.execute(text("DELETE FROM item_components WHERE item_id = :i"), {"i": item_id})
        for cid, qty in components.items():
            conn.execute(text("INSERT INTO item_components (scope_id, item_id, component_id, qty_per) VALUES (:s, :i, :c, :q)"),
                         {"s": scope_id, "i": item_id, "c": cid, "q": int(qty)})
        _recalc(conn, scope_id)                          # an item inside another gets its quantity from it; what it is made of gets its quantity from this one
        audit.record("item.edit", "scope_item", item_id, {"part_number": number, "level": level, "qty_needed": qty_needed,
                                                          "made_of": {str(k): v for k, v in components.items()}}, conn=conn)


def clean_material(text_: str | None, what: str = "material") -> str | None:
    """A material or a thickness: one line, 60 characters at most, None when empty."""
    t = " ".join(str(text_ or "").split())
    if len(t) > 60:
        raise ValueError(f"The {what} is too long (60 characters at most).")
    return t or None


def spec(material, thickness) -> str:
    """The material and the thickness as one text (316 stainless steel 1/8"), empty when neither is set."""
    return " ".join(x for x in (str(material or "").strip(), str(thickness or "").strip()) if x and x.lower() != "nan")


def set_material(item_ids, material: str | None, thickness: str | None = None) -> int:
    """Put the same material and thickness on several items (an empty one clears it). Returns how many items there are."""
    ids = sorted({int(i) for i in item_ids})
    mat, thick = clean_material(material), clean_material(thickness, "thickness")
    if not ids:
        return 0
    with db.get_engine().begin() as conn:
        rows = conn.execute(text("UPDATE scope_items SET material = :m, thickness = :t WHERE id = ANY(:ids) RETURNING scope_id"), {"m": mat, "t": thick, "ids": ids}).all()
        for sid in sorted({r[0] for r in rows}):
            audit.record("item.material", "scope", int(sid), {"items": len(ids), "material": mat, "thickness": thick}, conn=conn)
        return len(rows)


def usage(item_id: int) -> list[str]:
    """Where an item is used, in words (for the message that stops a delete)."""
    out = []
    d = db.df_fresh("SELECT i.part_number FROM item_components c JOIN scope_items i ON i.id = c.item_id WHERE c.component_id = :i ORDER BY 1", i=int(item_id))
    if not d.empty:
        out.append("the recipe of " + ", ".join(d["part_number"]))
    d = db.df_fresh("SELECT t.sequence, t.name FROM task_items ti JOIN tasks t ON t.id = ti.task_id WHERE ti.item_id = :i ORDER BY t.sequence", i=int(item_id))
    if not d.empty:
        out.append("the tasks " + ", ".join(f"{int(r.sequence)}. {r.name}" for r in d.itertuples()))
    return out


def delete_item(item_id: int) -> None:
    """Delete an item that nothing else uses (its own recipe goes with it). Raises ValueError naming what still uses it."""
    where = usage(item_id)
    if where:
        raise ValueError("It is still used in " + " and in ".join(where) + ". Take it out there first.")
    if db.scalar("SELECT EXISTS (SELECT 1 FROM item_movements WHERE item_id = :i)", i=int(item_id)):
        raise ValueError("Pieces of it have been counted (made, used or scrapped), so it cannot be deleted.")
    with db.get_engine().begin() as conn:
        sid = conn.execute(text("SELECT scope_id FROM scope_items WHERE id = :i"), {"i": item_id}).scalar()
        if sid is not None:
            conn.execute(text("SELECT id FROM scopes WHERE id = :s FOR UPDATE"), {"s": sid})
        row = conn.execute(text("DELETE FROM scope_items WHERE id = :i RETURNING scope_id, part_number"), {"i": item_id}).first()
        if row:
            _recalc(conn, row[0])                        # what was inside it is now at the top and keeps the quantity it had
            audit.record("item.delete", "scope", row[0], {"part_number": row[1]}, conn=conn)


def blocked_message(why: list[str]) -> str:
    """The sentence that says why a delete was refused (the lines of delete_blockers), with what to do about each kind of reason."""
    text_ = "Nothing was deleted. " + "; ".join(why) + "."
    if any("recipe of" in w for w in why):
        text_ += " Tick the item that uses it as well, or take it out of that item first."
    if any("counted" in w for w in why):
        text_ += " Counted pieces are taken back with Undo in Count pieces, or by reopening the task that counted them."
    return text_


def delete_blockers(item_ids, conn=None, erase_history: bool = False) -> list[str]:
    """Why these items cannot all be deleted together: one sentence for each item that is stuck, empty when they can all go. An item is stuck while an item
    that is NOT being deleted needs it in its recipe, while a task makes or uses it, or when pieces of it have been counted (made, used or scrapped).
    With erase_history (an administrator who accepts that the counts and the task lines of the items go with them) only the recipes of other items stop a delete."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return []
    if conn is None:
        with db.get_engine().connect() as c:
            return delete_blockers(ids, c, erase_history)
    out = []
    for iid, number in conn.execute(text("SELECT id, part_number FROM scope_items WHERE id = ANY(:i) ORDER BY part_number"), {"i": ids}).all():
        where = []
        recipes = [r[0] for r in conn.execute(text("SELECT i.part_number FROM item_components c JOIN scope_items i ON i.id = c.item_id "
                                                   "WHERE c.component_id = :x AND NOT (c.item_id = ANY(:i)) ORDER BY 1"), {"x": iid, "i": ids})]
        if recipes:
            where.append("the recipe of " + ", ".join(recipes))
        tasks = [] if erase_history else conn.execute(text("SELECT t.sequence, t.name FROM task_items ti JOIN tasks t ON t.id = ti.task_id WHERE ti.item_id = :x ORDER BY t.sequence"), {"x": iid}).all()
        if tasks:
            where.append("the tasks " + ", ".join(f"{int(t[0])}. {t[1]}" for t in tasks))
        why = ["it is still used in " + " and in ".join(where)] if where else []
        if not erase_history and conn.execute(text("SELECT EXISTS (SELECT 1 FROM item_movements WHERE item_id = :x)"), {"x": iid}).scalar():
            why.append("pieces of it have been counted (made, used or scrapped)")
        if why:
            out.append(f"{number}: " + ", and ".join(why))
    return out


def history_summary(item_ids) -> dict[str, int]:
    """What deleting these items together with their history would erase: the counted entries (made, used, scrapped, through a step), the lines of the tasks that
    make or use them and the links of printed labels to them (the labels themselves stay)."""
    ids = sorted({int(i) for i in item_ids})
    one = lambda sql: int(db.df_fresh(sql, i=ids).iloc[0, 0])                                          # noqa: E731
    return {"counts": one("SELECT COUNT(*) FROM item_movements WHERE item_id = ANY(:i)"), "task_lines": one("SELECT COUNT(*) FROM task_items WHERE item_id = ANY(:i)"),
            "labels": one("SELECT COUNT(DISTINCT skid_id) FROM skid_items WHERE item_id = ANY(:i)")} if ids else {"counts": 0, "task_lines": 0, "labels": 0}


def delete_items(item_ids, erase_history: bool = False, by: int | None = None) -> list[str]:
    """Delete several items together, all or none (a recipe that uses an item goes with it when that item is deleted too; what was inside a deleted item
    and is not deleted stays, at the top of the tree, with the quantity it had). Returns the part numbers deleted. ValueError, naming each item that is
    stuck, when any of them cannot go: nothing is deleted then. erase_history (administrators only, checked here) deletes the items although pieces of them have
    been counted or tasks still make or use them: the counts, the task lines and the label links go with them (it is in the audit log), nothing is put back."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return []
    permissions.require("item.delete", by)
    if erase_history and (by is None or db.scalar("SELECT role FROM employees WHERE id = :b", b=int(by)) != "admin"):
        raise ValueError("Only an administrator can erase the counted history of an item.")
    with db.get_engine().begin() as conn:
        scopes = sorted({r[0] for r in conn.execute(text("SELECT scope_id FROM scope_items WHERE id = ANY(:i)"), {"i": ids}) if r[0] is not None})
        for s in scopes:
            conn.execute(text("SELECT id FROM scopes WHERE id = :s FOR UPDATE"), {"s": s})      # (one writer at a time per scope, in the same order everywhere)
        why = delete_blockers(ids, conn, erase_history)
        if why:
            raise ValueError(blocked_message(why))
        erased = {}
        if erase_history:
            erased = {"counts": conn.execute(text("SELECT COUNT(*) FROM item_movements WHERE item_id = ANY(:i)"), {"i": ids}).scalar(),
                      "task_lines": conn.execute(text("DELETE FROM task_items WHERE item_id = ANY(:i)"), {"i": ids}).rowcount}          # (the counts and label links go with the items)
        rows = conn.execute(text("DELETE FROM scope_items WHERE id = ANY(:i) RETURNING scope_id, part_number"), {"i": ids}).all()
        for s in scopes:
            _recalc(conn, s)
        for s, number in sorted(rows, key=lambda r: r[1]):
            audit.record("item.delete", "scope", s, {"part_number": number, "deleted_together": len(rows), **({"history_erased": erased} if erased else {})}, conn=conn)
    return sorted(number for _, number in rows)


def set_task_items(conn, task_id: int, inputs: dict[int, int], outputs: dict[int, int]) -> None:
    """Replace what a task makes and uses (inside the caller's transaction). Raises ValueError when a rule is broken:
    the task needs a scope, every item must be of that scope, an item cannot be both used and made, and what a task uses is of a lower
    level than what it makes (raw material -> parts -> sub-assemblies -> assemblies)."""
    scope_id = conn.execute(text("SELECT scope_id FROM tasks WHERE id = :t FOR UPDATE"), {"t": task_id}).scalar()
    counted = {}                                    # what this task has already counted: it cannot be taken off the task or change role
    for r in conn.execute(text("SELECT m.item_id, bool_or(m.kind IN ('made', 'step', 'scrap')), bool_or(m.kind = 'used'), min(i.part_number) "
                               "FROM item_movements m JOIN scope_items i ON i.id = m.item_id WHERE m.task_id = :t GROUP BY m.item_id"), {"t": task_id}):
        counted[r[0]] = (r[1], r[2], r[3])
    for iid, (was_out, was_in, pn) in counted.items():
        if (was_out and iid not in outputs) or (was_in and iid not in inputs):
            raise ValueError(f"{pn} has been counted on this task (made, used or scrapped), so it has to stay on it as it is.")
    conn.execute(text("DELETE FROM task_items WHERE task_id = :t"), {"t": task_id})
    if not inputs and not outputs:
        return
    if scope_id is None:
        raise ValueError("Put the task in a scope before saying what it makes and uses.")
    if set(inputs) & set(outputs):
        raise ValueError("The same item cannot be both used and made by one task.")
    rows = {r[0]: r for r in conn.execute(text("SELECT id, scope_id, level, part_number FROM scope_items WHERE id = ANY(:ids)"),
                                          {"ids": list(set(inputs) | set(outputs))})}
    for iid in set(inputs) | set(outputs):
        r = rows.get(iid)
        if r is None or r[1] != scope_id:
            raise ValueError(f"{r[3] if r else 'An item'} is not in this task's scope.")
    for group in (inputs, outputs):
        for iid, qty in group.items():
            _check_qty(qty, rows[iid][3])
    if inputs and outputs:
        top = min(RANK[rows[i][2]] for i in outputs)
        for iid in inputs:
            if RANK[rows[iid][2]] >= top:
                raise ValueError(f"{rows[iid][3]} ({LEVEL_LABEL[rows[iid][2]].lower()}) cannot be used to make a "
                                 f"{LEVEL_LABEL[LEVELS[top]].lower()}: a task turns a lower level into a higher one.")
    for role, group in (("input", inputs), ("output", outputs)):
        for iid, qty in group.items():
            conn.execute(text("INSERT INTO task_items (task_id, item_id, role, qty) VALUES (:t, :i, :r, :q)"),
                         {"t": task_id, "i": iid, "r": role, "q": int(qty)})


def add_task_outputs(conn, task_id: int, extra: dict[int, int]) -> dict[int, int]:
    """At the finish of a task that did not say what it makes: add these items (with the quantities) to what it makes, in the caller's transaction.
    Returns the items that were added. Raises ValueError (through set_task_items) when a rule is broken: the task has no scope, an item is of another
    scope, or it is also used by the task."""
    ins, outs = {}, {}
    for iid, role, qty in conn.execute(text("SELECT item_id, role, qty FROM task_items WHERE task_id = :t"), {"t": task_id}):
        (ins if role == "input" else outs)[int(iid)] = int(qty)
    add = {int(i): int(q) for i, q in extra.items() if int(q) > 0 and int(i) not in outs}
    if add:
        set_task_items(conn, task_id, ins, outs | add)
    return add                                                          # what was really added (an item the task already makes keeps its own count)


def violations() -> list[str]:
    """Rows that break the rules, written as queries so the checks can be run any time (empty = all good)."""
    q = {
        "a recipe uses an item of the same or a higher level": """
            SELECT c.item_id FROM item_components c JOIN scope_items a ON a.id = c.item_id JOIN scope_items b ON b.id = c.component_id
            WHERE CASE b.level WHEN 'part' THEN 0 WHEN 'subassembly' THEN 1 ELSE 2 END >= CASE a.level WHEN 'part' THEN 0 WHEN 'subassembly' THEN 1 ELSE 2 END""",
        "a task has items of another scope than its own": """
            SELECT ti.task_id FROM task_items ti JOIN scope_items i ON i.id = ti.item_id JOIN tasks t ON t.id = ti.task_id
            WHERE t.scope_id IS DISTINCT FROM i.scope_id""",
        "a task has counted a negative quantity of an item": """
            SELECT task_id FROM item_movements WHERE task_id IS NOT NULL GROUP BY task_id, item_id, kind HAVING SUM(qty) < 0""",
        "a count is for an item of another scope than its task": """
            SELECT m.id FROM item_movements m JOIN tasks t ON t.id = m.task_id JOIN scope_items i ON i.id = m.item_id
            WHERE t.scope_id IS DISTINCT FROM i.scope_id""",
        "a count is not on the task's lines, or in the wrong role": """
            SELECT m.id FROM item_movements m LEFT JOIN task_items ti ON ti.task_id = m.task_id AND ti.item_id = m.item_id
            WHERE m.task_id IS NOT NULL AND (ti.task_id IS NULL OR (m.kind IN ('made', 'step', 'scrap') AND ti.role <> 'output') OR (m.kind = 'used' AND ti.role <> 'input'))""",
        "a taking back does not reverse the count it names": """
            SELECT u.id FROM item_movements u JOIN item_movements o ON o.id = u.undo_of
            WHERE u.qty <> -o.qty OR u.kind <> o.kind OR u.item_id <> o.item_id OR u.task_id IS DISTINCT FROM o.task_id""",
    }
    found = [name for name, sql in q.items() if not db.df_fresh(sql).empty]
    rows = db.df_fresh("SELECT id, scope_id, level, part_number, qty_needed FROM scope_items WHERE scope_id IN (SELECT DISTINCT scope_id FROM item_components)")
    links = db.df_fresh("SELECT scope_id, item_id, component_id, qty_per FROM item_components")
    for sid, grp in rows.groupby("scope_id"):
        lk = links[links["scope_id"] == sid]
        try:
            want = expected_needs([(int(r.id), r.level, r.part_number, int(r.qty_needed)) for r in grp.itertuples()],
                                  [(int(r.item_id), int(r.component_id), int(r.qty_per)) for r in lk.itertuples()])
        except ValueError:
            found.append("a tree needs more than the largest quantity allowed")
            break
        if any(want[int(r.id)] != int(r.qty_needed) for r in grp.itertuples()):
            found.append("an item inside another has a quantity that does not match the tree")
            break
    return found


# ---------------------------------------------------------------- counting what was really made, used and scrapped
KINDS = {"made": "output", "step": "output", "scrap": "output", "used": "input"}           # which line of the task each count belongs to
KIND_LABEL = {"made": "Made", "step": "Through its step", "scrap": "Scrapped", "used": "Used"}
# 'step' is a made piece at a step that is not the last of the item's route: it is made as far as this task goes, but not made (not in stock) until the route is done.


def counts_df(task_ids: list[int]) -> pd.DataFrame:
    """What each task has counted per item: made (at its own step, final or not), scrap, used."""
    return db.df("""
        SELECT task_id, item_id,
               COALESCE(SUM(qty) FILTER (WHERE kind IN ('made', 'step')), 0)::int AS made,
               COALESCE(SUM(qty) FILTER (WHERE kind = 'scrap'), 0)::int AS scrap,
               COALESCE(SUM(qty) FILTER (WHERE kind = 'used'), 0)::int AS used
        FROM item_movements WHERE task_id = ANY(:ids) GROUP BY task_id, item_id""", ids=[int(t) for t in task_ids])


def _net(conn, task_id: int, item_id: int, kind: str) -> int:
    return int(conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE task_id = :t AND item_id = :i AND kind = :k"),
                            {"t": task_id, "i": item_id, "k": kind}).scalar())


net = _net                                                   # (public name: the skid module reads the same totals)


def net_out(conn, task_id: int, item_id: int) -> int:
    """What a task has counted of an item as made: at its last step ('made') and before it ('step')."""
    return int(conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE task_id = :t AND item_id = :i AND kind IN ('made', 'step')"),
                            {"t": task_id, "i": item_id}).scalar())


def out_kind(conn, task_id: int, item_id: int) -> str:
    """'step' when the task's step is in the item's route but not its last step (the pieces still have steps to go through), else 'made'."""
    step = conn.execute(text("SELECT step FROM tasks WHERE id = :t"), {"t": task_id}).scalar()
    if not step:
        return "made"
    route = [r[0] for r in conn.execute(text("SELECT step FROM item_steps WHERE item_id = :i ORDER BY position"), {"i": item_id})]
    return "step" if step in route and step != route[-1] else "made"


def put(conn, item_id: int, task_id: int | None, kind: str, qty: int, note: str | None, by: int | None, undo_of: int | None = None) -> None:
    """Write one row of the count ledger (the task's step at this moment goes with it)."""
    conn.execute(text("INSERT INTO item_movements (item_id, task_id, kind, qty, undo_of, note, created_by, step) "
                      "VALUES (:i, :t, :k, :q, :u, :n, :b, (SELECT step FROM tasks WHERE id = :t))"),
                 {"i": item_id, "t": task_id, "k": kind, "q": int(qty), "u": undo_of, "n": note, "b": by})


def retract(conn, task_id: int | None, item_id: int, qty: int, note: str, by: int | None) -> tuple[int, int]:
    """Take back up to qty counted-as-made pieces of an item from a task (new cancelling rows; never more than the task has counted).
    Returns (pieces taken back, of which were 'made', that is in stock)."""
    left, total, final = int(qty), 0, 0
    for kind in ("made", "step"):
        if task_id is not None:
            have = _net(conn, task_id, item_id, kind)
        else:
            have = int(conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE item_id = :i AND kind = :k"), {"i": item_id, "k": kind}).scalar())
        take = max(0, min(left, have))
        if take:
            put(conn, item_id, task_id, kind, -take, note, by)
            left, total = left - take, total + take
            final += take if kind == "made" else 0
    return total, final

def available(conn, item_id: int) -> int:
    """Made minus used, over every task of the scope: what can still be taken into the next step."""
    return int(conn.execute(text("SELECT COALESCE(SUM(qty) FILTER (WHERE kind = 'made'), 0) - COALESCE(SUM(qty) FILTER (WHERE kind = 'used'), 0) "
                                 "FROM item_movements WHERE item_id = :i"), {"i": item_id}).scalar())


def _open_task(conn, task_id: int):
    """Lock the task (counts of one task are entered one at a time) and say whether counts can be entered now."""
    t = conn.execute(text("SELECT t.status, j.status FROM tasks t JOIN jobs j ON j.id = t.job_id WHERE t.id = :t FOR UPDATE OF t"), {"t": task_id}).first()
    if t is None:
        raise ValueError("This task no longer exists.")
    if t[1] == "cancelled":
        raise ValueError("This job was cancelled.")
    if t[0] == "completed":
        raise ValueError("This task is finished. A supervisor can reopen it to change the counts.")
    if t[0] not in ("in_progress", "paused"):
        raise ValueError("Start the task before counting pieces.")


def _role_line(conn, task_id: int, item_id: int, kind: str):
    r = conn.execute(text("SELECT ti.role, i.part_number FROM task_items ti JOIN scope_items i ON i.id = ti.item_id WHERE ti.task_id = :t AND ti.item_id = :i"),
                     {"t": task_id, "i": item_id}).first()
    if r is None:
        raise ValueError("This item is not on the task any more.")
    if r[0] != KINDS[kind]:
        raise ValueError(f"{r[1]} is {'used' if r[0] == 'input' else 'made'} by this task, so it cannot be counted as {KIND_LABEL[kind].lower()}.")
    return r[1]


def record(task_id: int, item_id: int, kind: str, qty: int, by: int | None = None, note: str | None = None) -> dict:
    """Count pieces: qty more made / used / scrapped by a task that is running or paused. Raises ValueError when it cannot be
    (task not started or finished, item not on the task in that role, bad quantity). Returns {part_number, total, available}: the task's
    total for this kind and what is available of the item now (made minus used; below zero means more was used than was made)."""
    if kind not in KINDS:
        raise ValueError("Choose made, used or scrapped.")
    if isinstance(qty, bool) or int(qty) != qty or not 1 <= int(qty) <= MAX_QTY:
        raise ValueError(f"The quantity must be a whole number from 1 to {MAX_QTY:,}.")
    with db.get_engine().begin() as conn:
        _open_task(conn, task_id)
        pn = _role_line(conn, task_id, item_id, kind)
        if kind == "made":
            kind = out_kind(conn, task_id, item_id)                                  # (a count before the last step of the route is 'through step')
        put(conn, item_id, task_id, kind, int(qty), note, by)
        total = net_out(conn, task_id, item_id) if kind in ("made", "step") else _net(conn, task_id, item_id, kind)
        return {"part_number": pn, "total": total, "available": available(conn, item_id)}


def undo_last(task_id: int, item_id: int, kind: str | None = None, by: int | None = None) -> dict:
    """Take back the latest count that has not been taken back yet (a new row; the old one stays). kind=None takes back the latest of any kind the
    item has on this task (made or scrap for what it makes, used for what it uses). ValueError when there is none."""
    if kind is not None and kind not in KINDS:
        raise ValueError("Choose made, used or scrapped.")
    with db.get_engine().begin() as conn:
        _open_task(conn, task_id)
        if kind is not None:
            pn = _role_line(conn, task_id, item_id, kind)
            kinds = ["made", "step"] if kind == "made" else [kind]
        else:
            r = conn.execute(text("SELECT ti.role, i.part_number FROM task_items ti JOIN scope_items i ON i.id = ti.item_id WHERE ti.task_id = :t AND ti.item_id = :i"),
                             {"t": task_id, "i": item_id}).first()
            if r is None:
                raise ValueError("This item is not on the task any more.")
            pn, kinds = r[1], [k for k, role in KINDS.items() if role == r[0]]
        last = conn.execute(text("""SELECT m.id, m.qty, m.kind FROM item_movements m WHERE m.task_id = :t AND m.item_id = :i AND m.kind = ANY(:ks) AND m.qty > 0
                                    AND NOT EXISTS (SELECT 1 FROM item_movements u WHERE u.undo_of = m.id) ORDER BY m.id DESC LIMIT 1"""),
                            {"t": task_id, "i": item_id, "ks": kinds}).first()
        if last is None:
            raise ValueError(f"There is no count of {pn} to take back.")
        if _net(conn, task_id, item_id, last[2]) - last[1] < 0:
            raise ValueError(f"The count of {pn} was already corrected at the finish, so that entry cannot be taken back.")
        put(conn, item_id, task_id, last[2], -int(last[1]), "Taken back", by, undo_of=int(last[0]))
        total = net_out(conn, task_id, item_id) if last[2] in ("made", "step") else _net(conn, task_id, item_id, last[2])
        return {"part_number": pn, "kind": last[2], "total": total, "available": available(conn, item_id)}


def take_back_task(conn, task_id: int, by: int | None, note: str = "Task reopened: counts taken back") -> list[tuple[str, str, int]]:
    """Undo everything a task has counted (made, scrap, used): one new row per item and kind that cancels its net (the old rows stay, like every
    other correction), so the stock of those items goes back to what it was before the task. Returns [(part number, kind, pieces taken back)]."""
    rows = conn.execute(text("""
        SELECT m.item_id, m.kind, SUM(m.qty)::int, i.part_number FROM item_movements m JOIN scope_items i ON i.id = m.item_id
        WHERE m.task_id = :t GROUP BY m.item_id, m.kind, i.part_number HAVING SUM(m.qty) <> 0 ORDER BY i.part_number, m.kind"""), {"t": task_id}).all()
    for item_id, kind, net, _pn in rows:
        put(conn, item_id, task_id, kind, -int(net), note, by)
    return [(r[3], r[1], int(r[2])) for r in rows]


def finish_counts(conn, task_id: int, final: dict[int, int], by: int | None) -> list[tuple[str, int]]:
    """When a task is finished: make its counts equal to the confirmed quantities (made for what it makes, used for what it uses), writing only the
    difference. Returns [(part number, available)] for the items that now show more used than was made."""
    short = []
    lines = {r[0]: (r[1], r[2]) for r in conn.execute(text("SELECT ti.item_id, ti.role, i.part_number FROM task_items ti JOIN scope_items i ON i.id = ti.item_id "
                                                           "WHERE ti.task_id = :t"), {"t": task_id})}
    for item_id, qty in final.items():
        if item_id not in lines:
            continue                                                       # taken off the task since the page was drawn
        if isinstance(qty, bool) or int(qty) != qty or not 0 <= int(qty) <= MAX_QTY:
            raise ValueError(f"{lines[item_id][1]}: the quantity must be a whole number from 0 to {MAX_QTY:,}.")
        kind = "made" if lines[item_id][0] == "output" else "used"
        have = net_out(conn, task_id, item_id) if kind == "made" else _net(conn, task_id, item_id, kind)
        diff = int(qty) - have
        if diff > 0:
            put(conn, item_id, task_id, out_kind(conn, task_id, item_id) if kind == "made" else kind, diff, "Task finished", by)
        elif diff < 0:
            if kind == "made":
                retract(conn, task_id, item_id, -diff, "Task finished", by)
            else:
                put(conn, item_id, task_id, kind, diff, "Task finished", by)
        if kind == "used" and (left := available(conn, item_id)) < 0:
            short.append((lines[item_id][1], left))
    return short


def item_totals(item_ids) -> pd.DataFrame:
    """Made / scrap / used of the given items (id, made, scrap, used), for 'available' on the task pages."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return pd.DataFrame(columns=["id", "made", "scrap", "used"])
    return db.df("""
        SELECT i.id,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'made'), 0)::int AS made,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'scrap'), 0)::int AS scrap,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'used'), 0)::int AS used
        FROM scope_items i WHERE i.id = ANY(:ids)""", ids=ids)


def step_progress(item_ids) -> dict[int, dict[str, int]]:
    """{item id: {step letter: pieces counted at that step}} (made at the last step and through the earlier ones), for the tree."""
    ids = sorted({int(i) for i in item_ids})
    if not ids:
        return {}
    out: dict[int, dict[str, int]] = {}
    for r in db.df("""SELECT item_id, step, SUM(qty)::int AS qty FROM item_movements
                      WHERE item_id = ANY(:ids) AND kind IN ('made', 'step') AND step IS NOT NULL GROUP BY item_id, step HAVING SUM(qty) <> 0""", ids=ids).itertuples():
        out.setdefault(int(r.item_id), {})[r.step] = int(r.qty)
    return out


def io_progress(tio: pd.DataFrame, counts: pd.DataFrame, task_id: int, role: str) -> str:
    """'P001 6 of 10 · P002 0 of 20' for what a task makes ('output', counted as made, with scrap) or uses ('input', counted as used)."""
    d = tio[(tio["task_id"] == task_id) & (tio["role"] == role)]
    c = counts[counts["task_id"] == task_id].set_index("item_id") if not counts.empty else counts
    out = []
    for r in d.itertuples():
        got = scrap = 0
        if not counts.empty and r.item_id in c.index:
            got, scrap = int(c.loc[r.item_id, "made" if role == "output" else "used"]), int(c.loc[r.item_id, "scrap"])
        out.append(f"{r.part_number} {got} of {int(r.qty)}" + (f" (scrap {scrap})" if scrap and role == "output" else ""))
    return " · ".join(out)


def history(item_id: int, limit: int = 30) -> pd.DataFrame:
    """The latest counts of an item, newest first, with the task and the person."""
    return db.df_fresh("""
        SELECT m.created_at, m.kind, m.qty, m.note, t.name AS task, e.full_name AS person
        FROM item_movements m LEFT JOIN tasks t ON t.id = m.task_id LEFT JOIN employees e ON e.id = m.created_by
        WHERE m.item_id = :i ORDER BY m.id DESC LIMIT :n""", i=int(item_id), n=limit)


# ---------------------------------------------------------------- the assembly tree
# Assemblies at the top, what goes into each below it (sub-assemblies and parts) with the quantity in ONE of its parent, and so on. The quantity
# typed for an item at the top of the tree is what the scope needs; every other item's quantity is calculated: what it needs = the sum over the
# items it goes into of (what that one needs x quantity in one of it). scope_items.qty_needed holds that total (typed for the top, calculated below).
LEVEL_WORDS = {"part": "part", "sub": "subassembly", "sub-assembly": "subassembly", "subassembly": "subassembly", "assembly": "assembly"}
_DEPTH_LEVEL = {0: "assembly", 1: "subassembly", 2: "part"}                  # a pasted line's level when it does not say, by how far it is indented


def links_df(scope_ids: list[int]) -> pd.DataFrame:
    """What goes into what, for the scopes: item_id (the parent), component_id (what goes into it), qty_per (in one of the parent)."""
    return db.df("SELECT scope_id, item_id, component_id, qty_per FROM item_components WHERE scope_id = ANY(:ids)", ids=[int(s) for s in scope_ids])


def parents_of(item_id: int) -> dict[int, int]:
    """The items this one goes into, {parent id: quantity in one of it}."""
    d = db.df_fresh("SELECT item_id, qty_per FROM item_components WHERE component_id = :i", i=int(item_id))
    return {int(r.item_id): int(r.qty_per) for r in d.itertuples()}


def tree_order(df: pd.DataFrame, links: pd.DataFrame) -> list[dict]:
    """The items of ONE scope as the rows of the tree, depth first: assemblies, sub-assemblies and parts that are not inside anything are at the top
    (assemblies first), and under each item what goes into it. An item that goes into several places is listed under each; first=False on the
    repeats. Each row: {"row": the item, "depth", "qty_per" (None at the top), "parent" (id or None), "first"}."""
    by_id = {int(r.id): r for r in df.itertuples()}
    kids: dict[int, list[tuple[int, int]]] = {}
    inside = set()
    for r in links.itertuples():
        if int(r.item_id) in by_id and int(r.component_id) in by_id:
            kids.setdefault(int(r.item_id), []).append((int(r.component_id), int(r.qty_per)))
            inside.add(int(r.component_id))

    def key(i: int):
        return (-RANK[by_id[i].level], by_id[i].part_number.lower())
    out, shown = [], set()

    def walk(i: int, depth: int, qty, parent, path: tuple):
        out.append({"row": by_id[i], "depth": depth, "qty_per": qty, "parent": parent, "first": i not in shown})
        shown.add(i)
        for c, q in sorted(kids.get(i, []), key=lambda cq: key(cq[0])):
            if c not in path:                                                 # (the level rule makes a loop impossible; this is only a guard)
                walk(c, depth + 1, q, i, path + (i,))
    for i in sorted((i for i in by_id if i not in inside), key=key):
        walk(i, 0, None, None, ())
    return out


def expected_needs(rows: list[tuple], links: list[tuple]) -> dict[int, int]:
    """What every item of a scope needs. rows: (id, level, part_number, qty_needed); links: (parent id, component id, qty per one parent).
    An item that is not inside another keeps its typed quantity; the others are calculated from the items they go into. ValueError when a
    total is more than MAX_QTY."""
    parents: dict[int, list[tuple[int, int]]] = {}
    for item, comp, q in links:
        parents.setdefault(comp, []).append((item, q))
    total: dict[int, int] = {}
    for iid, level, number, typed in sorted(rows, key=lambda r: -RANK[r[1]]):               # parents are of a higher level: already worked out
        if iid not in parents:
            total[iid] = int(typed)
        else:
            total[iid] = sum(total.get(p, 0) * int(q) for p, q in parents[iid])
            if total[iid] > MAX_QTY:
                raise ValueError(f"{number}: the tree needs {total[iid]:,} of it in all, more than the {MAX_QTY:,} allowed. Check the quantities above it.")
    return total


def _recalc(conn, scope_id: int) -> list[tuple[int, str, int, int]]:
    """Write the calculated totals of a scope (inside the caller's transaction). Returns [(item id, part number, was, now)] for those that changed."""
    rows = [tuple(r) for r in conn.execute(text("SELECT id, level, part_number, qty_needed FROM scope_items WHERE scope_id = :s"), {"s": scope_id})]
    links = [tuple(r) for r in conn.execute(text("SELECT item_id, component_id, qty_per FROM item_components WHERE scope_id = :s"), {"s": scope_id})]
    want, changed = expected_needs(rows, links), []
    for iid, _level, number, typed in rows:
        if want[iid] != typed:
            conn.execute(text("UPDATE scope_items SET qty_needed = :q WHERE id = :i"), {"q": want[iid], "i": iid})
            changed.append((iid, number, int(typed), want[iid]))
    return changed


def parse_tree(raw: str) -> tuple[list[dict], list[str]]:
    """An indented list: one item per line as 'part number, quantity, description' (description optional; comma, semicolon or tab between), each line
    indented under the one it goes into (tabs, spaces or '-' bullets). The quantity of a top line is what the scope needs, of an indented line what is in
    ONE of the line above it. A line can end with ', part', ', sub-assembly' or ', assembly' to say what it is; otherwise it is an assembly at the top,
    a sub-assembly one step in and a part two steps in. Returns ([{line, depth, number, qty, desc, level, parent}], [what is wrong, by line])
    where parent is the index of the line it goes into (None at the top)."""
    nodes, errors, stack, seen = [], [], [], set()
    for n, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        body = line.lstrip(" \t")
        indent = len(line[:len(line) - len(body)].replace("\t", "    "))
        body = body.lstrip("-*•·> ").strip()
        prev = stack[-1][0] if stack else None
        while stack and stack[-1][0] > indent:
            stack.pop()
        if nodes and not stack:
            errors.append(f"Line {n}: this line is less indented than the first one.")
            continue
        if prev is not None and indent < prev and stack[-1][0] != indent:
            errors.append(f"Line {n}: the indentation does not line up with any line above it.")
            continue
        fields = [p.strip() for p in (body.split("\t", 2) if "\t" in body else re.split(r"[;,]", body, maxsplit=2))]
        number, qty_text, rest = fields[0], (fields[1] if len(fields) > 1 else ""), (fields[2] if len(fields) > 2 else "")
        level = None
        m = re.search(r"(?:^|[;,\t])\s*(part|sub-?assembly|sub|assembly)\s*$", rest, re.I)
        if m:
            level = LEVEL_WORDS[m.group(1).lower()]
            rest = rest[:m.start()].strip()
        if not number:
            errors.append(f"Line {n}: there is no part number.")
            continue
        if len(number) > 60:
            errors.append(f"Line {n}: the part number is too long (60 characters at most).")
            continue
        if not re.fullmatch(r"\d{1,7}", qty_text) or not 1 <= int(qty_text) <= MAX_QTY:
            errors.append(f"Line {n}: {number}: the quantity must be a whole number from 1 to {MAX_QTY:,} (for example: {number}, 2, Base plate).")
            continue
        if stack and stack[-1][0] == indent:
            depth = len(stack) - 1
            stack[-1] = (indent, len(nodes))
        else:
            depth = len(stack)
            stack.append((indent, len(nodes)))
        parent = stack[depth - 1][1] if depth else None
        pair = (None if parent is None else nodes[parent]["number"].lower(), number.lower())
        if pair in seen:
            errors.append(f"Line {n}: {number} is listed twice " + ("at the top." if parent is None else f"under {nodes[parent]['number']}."))
            continue
        seen.add(pair)
        nodes.append({"line": n, "depth": depth, "number": number, "qty": int(qty_text), "desc": rest, "level": level, "parent": parent})
    return nodes, errors


def _apply(conn, scope_id: int, wanted: dict[str, dict], links: list[tuple], roots: dict[str, int]) -> dict:
    """Create what is missing and link everything, inside the caller's transaction (all or none: a ValueError rolls it back).
    wanted: {part number lower: {number, level (for a new item), desc, explicit (the level the person wrote, or None)}};
    links: [(parent key, child key, quantity in one parent, 'Line 4: ' or '')]; roots: {key: quantity needed} for items at the top.
    An item that already exists keeps its level; its description is filled in when it has none."""
    conn.execute(text("SELECT id FROM scopes WHERE id = :s FOR UPDATE"), {"s": scope_id})                   # one change to a scope's tree at a time
    have = {r[1].lower(): {"id": r[0], "number": r[1], "level": r[2], "desc": r[3], "qty": r[4]} for r in conn.execute(text(
        "SELECT id, part_number, level, description, qty_needed FROM scope_items WHERE scope_id = :s"), {"s": scope_id})}
    inside = {r[0] for r in conn.execute(text("SELECT component_id FROM item_components WHERE scope_id = :s"), {"s": scope_id})}
    level, number = {}, {}
    for key, w in wanted.items():
        cur = have.get(key)
        if cur and w.get("explicit") and w["explicit"] != cur["level"]:
            raise ValueError(f"{cur['number']} is already in this scope as a {LEVEL_LABEL[cur['level']].lower()}, not a {LEVEL_LABEL[w['explicit']].lower()}.")
        level[key] = cur["level"] if cur else w["level"]
        number[key] = cur["number"] if cur else w["number"]
    for pk, ck, q, where in links:
        _check_qty(q, number[ck])
        if RANK[level[ck]] >= RANK[level[pk]]:
            raise ValueError(f"{where}{number[ck]} ({LEVEL_LABEL[level[ck]].lower()}) cannot go into {number[pk]} ({LEVEL_LABEL[level[pk]].lower()}): "
                             "a part goes into a sub-assembly or assembly, a sub-assembly into an assembly.")
    inside_now = {ck for _, ck, _, _ in links}
    for key, q in roots.items():
        _check_qty(q, number[key])
        if key in inside_now:
            raise ValueError(f"{number[key]} is listed at the top and also inside another item. Its quantity is calculated from the item it goes into, so list it only there.")
        if key in have and have[key]["id"] in inside:
            raise ValueError(f"{number[key]} already goes into another item, so its quantity is calculated from that one. Add it under the item it goes into instead of at the top.")
    ids, created = {}, []
    for key, w in wanted.items():
        if key in have:
            ids[key] = have[key]["id"]
            if (w.get("desc") or "").strip() and not (have[key]["desc"] or "").strip():
                conn.execute(text("UPDATE scope_items SET description = :d WHERE id = :i"), {"d": w["desc"].strip(), "i": ids[key]})
        else:
            ids[key] = conn.execute(text("INSERT INTO scope_items (scope_id, level, part_number, description, qty_needed) VALUES (:s, :l, :n, :d, :q) RETURNING id"),
                                    {"s": scope_id, "l": level[key], "n": w["number"].strip(), "d": (w.get("desc") or "").strip() or None, "q": roots.get(key, 1)}).scalar()
            created.append(w["number"].strip())
    for key, q in roots.items():
        if key in have:
            conn.execute(text("UPDATE scope_items SET qty_needed = :q WHERE id = :i"), {"q": int(q), "i": ids[key]})
    for pk, ck, q, _ in links:
        conn.execute(text("""INSERT INTO item_components (scope_id, item_id, component_id, qty_per) VALUES (:s, :p, :c, :q)
                             ON CONFLICT (item_id, component_id) DO UPDATE SET qty_per = EXCLUDED.qty_per"""),
                     {"s": scope_id, "p": ids[pk], "c": ids[ck], "q": int(q)})
    changed = [c for c in _recalc(conn, scope_id) if c[0] in {have[k]["id"] for k in have if k in wanted}]          # a new item's first total is no news
    audit.record("item.tree", "scope", scope_id, {"created": created[:50], "linked": len(links), "top": len(roots)}, conn=conn)
    return {"created": created, "linked": len(links), "top": len(roots), "changed": [(n, was, now) for _, n, was, now in changed]}


def add_under(scope_id: int, parent_id: int | None, level: str, rows: list[tuple[str, int, str]], existing: dict[int, int] | None = None) -> dict:
    """Add items under one parent (parent_id None = the top of the tree). rows: [(part number, quantity, description)] typed in; a number the scope
    already has is linked, not created again. existing: {item id: quantity} of items already in the scope to put under the parent. The quantity is
    what is in ONE parent, or what the scope needs when at the top. level: the level of the items that are new. Returns {created, linked, top, changed}
    where changed is [(part number, was, now)] for items that already existed and whose total changed. Raises ValueError."""
    existing = existing or {}
    if level not in RANK:
        raise ValueError("Choose what you are adding: assemblies, sub-assemblies or parts.")
    with db.get_engine().begin() as conn:
        pk = None
        wanted: dict[str, dict] = {}
        if parent_id is not None:
            p = conn.execute(text("SELECT part_number, level FROM scope_items WHERE id = :i AND scope_id = :s"), {"i": int(parent_id), "s": scope_id}).first()
            if p is None:
                raise ValueError("The item you are adding under no longer exists.")
            if p[1] == "part":
                raise ValueError(f"{p[0]} is a part: nothing goes into a part.")
            pk = p[0].lower()
            wanted[pk] = {"number": p[0], "level": p[1], "desc": ""}
        picked = {}
        if existing:
            for r in conn.execute(text("SELECT id, part_number, level FROM scope_items WHERE id = ANY(:ids) AND scope_id = :s"), {"ids": list(existing), "s": scope_id}):
                picked[r[1]] = (r[0], r[2])
            if len(picked) != len(existing):
                raise ValueError("One of the items you picked is no longer in this scope.")
        entries = [(n, q, d) for n, q, d in rows] + [(num, existing[iid], "") for num, (iid, _) in picked.items()]
        links, roots = [], {}
        for number, qty, desc in entries:
            key = number.strip().lower()
            if key in wanted and key == pk:
                raise ValueError(f"{number} cannot go into itself.")
            wanted.setdefault(key, {"number": number.strip(), "level": level, "desc": desc})
            if pk is None:
                roots[key] = int(qty)
            else:
                links.append((pk, key, int(qty), ""))
        return _apply(conn, scope_id, wanted, links, roots)


def add_tree(scope_id: int, nodes: list[dict]) -> dict:
    """Add a whole pasted tree (nodes from parse_tree), all or none. Levels not written are taken from how far a line is indented, unless the scope
    already has that part number (its level stays). Returns the same as add_under. Raises ValueError, with the line number where it can."""
    if not nodes:
        raise ValueError("Type at least one line.")
    wanted: dict[str, dict] = {}
    for nd in nodes:
        key = nd["number"].lower()
        if nd["depth"] > 2 and not nd["level"]:
            raise ValueError(f"Line {nd['line']}: {nd['number']} is too far in. The tree has three levels: assembly, sub-assembly, part.")
        lvl = nd["level"]
        guess = lvl or _DEPTH_LEVEL.get(nd["depth"], "part")
        w = wanted.setdefault(key, {"number": nd["number"], "level": guess, "desc": nd["desc"], "explicit": lvl})
        if lvl and w["explicit"] and lvl != w["explicit"]:
            raise ValueError(f"Line {nd['line']}: {nd['number']} is given as both a {LEVEL_LABEL[w['explicit']].lower()} and a {LEVEL_LABEL[lvl].lower()}.")
        if lvl and not w["explicit"]:
            w["explicit"] = w["level"] = lvl
        if not w["explicit"] and RANK[guess] > RANK[w["level"]]:
            w["level"] = guess
        if not w["desc"] and nd["desc"]:
            w["desc"] = nd["desc"]
    links, roots = [], {}
    for nd in nodes:
        key = nd["number"].lower()
        if nd["parent"] is None:
            roots[key] = nd["qty"]
        else:
            links.append((nodes[nd["parent"]]["number"].lower(), key, nd["qty"], f"Line {nd['line']}: "))
    with db.get_engine().begin() as conn:
        return _apply(conn, scope_id, wanted, links, roots)


# ---------------------------------------------------------------- changing the tree from its lines
def _lock_scope_of(conn, item_id: int) -> int:
    sid = conn.execute(text("SELECT scope_id FROM scope_items WHERE id = :i"), {"i": int(item_id)}).scalar()
    if sid is None:
        raise ValueError("This item no longer exists.")
    conn.execute(text("SELECT id FROM scopes WHERE id = :s FOR UPDATE"), {"s": sid})                          # one change to a scope's tree at a time
    return int(sid)


def set_link_qty(parent_id: int, item_id: int, qty: int) -> list[tuple[str, int, int]]:
    """Change how many of an item go into ONE of its parent. Returns [(part number, was, now)] for the totals that changed."""
    qty = _check_qty(qty, "The quantity")
    with db.get_engine().begin() as conn:
        sid = _lock_scope_of(conn, parent_id)
        if not conn.execute(text("UPDATE item_components SET qty_per = :q WHERE item_id = :p AND component_id = :i"),
                            {"q": qty, "p": int(parent_id), "i": int(item_id)}).rowcount:
            raise ValueError("It is not in that item any more.")
        changed = _recalc(conn, sid)
        audit.record("item.tree", "scope", sid, {"qty_per": {"parent": int(parent_id), "item": int(item_id), "qty": qty}}, conn=conn)
    return [(n, was, now) for _, n, was, now in changed]


def set_top_qty(item_id: int, qty: int) -> list[tuple[str, int, int]]:
    """Change what the scope needs of an item that is at the top of the tree (not inside another item). Returns the totals that changed below it."""
    qty = _check_qty(qty, "The quantity")
    with db.get_engine().begin() as conn:
        sid = _lock_scope_of(conn, item_id)
        number = conn.execute(text("SELECT part_number FROM scope_items WHERE id = :i"), {"i": int(item_id)}).scalar()
        if conn.execute(text("SELECT EXISTS (SELECT 1 FROM item_components WHERE component_id = :i)"), {"i": int(item_id)}).scalar():
            raise ValueError(f"{number} goes into another item, so its quantity is calculated from that one. Change how many go into one of it instead.")
        conn.execute(text("UPDATE scope_items SET qty_needed = :q WHERE id = :i"), {"q": qty, "i": int(item_id)})
        changed = _recalc(conn, sid)
        audit.record("item.tree", "scope", sid, {"top_qty": {"item": int(item_id), "qty": qty}}, conn=conn)
    return [(n, was, now) for _, n, was, now in changed]


def unlink(parent_id: int, item_id: int) -> dict:
    """Take an item out of one parent (the item stays in the scope; if it goes into no other item it is at the top again with the quantity it
    had). Returns {number, needed, inside_other}. ValueError when it is not in that parent."""
    with db.get_engine().begin() as conn:
        sid = _lock_scope_of(conn, parent_id)
        if not conn.execute(text("DELETE FROM item_components WHERE item_id = :p AND component_id = :i"), {"p": int(parent_id), "i": int(item_id)}).rowcount:
            raise ValueError("It is not in that item any more.")
        _recalc(conn, sid)
        number, needed = conn.execute(text("SELECT part_number, qty_needed FROM scope_items WHERE id = :i"), {"i": int(item_id)}).first()
        other = bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM item_components WHERE component_id = :i)"), {"i": int(item_id)}).scalar())
        audit.record("item.tree", "scope", sid, {"unlink": {"parent": int(parent_id), "item": int(item_id)}}, conn=conn)
    return {"number": number, "needed": int(needed), "inside_other": other}
