"""The parts, sub-assemblies and assemblies of a scope, their recipes, and what each task makes and uses.

Four levels in the shop: raw material (task_materials and lots, not here), parts, sub-assemblies, assemblies. A task turns the level below into the level
it makes: raw material into parts, parts into sub-assemblies, sub-assemblies (and loose parts) into assemblies. Items belong to one scope.
Quantities are whole pieces. This module is business logic only; the screens are in items_ui.py."""
import re

import pandas as pd
from sqlalchemy import text

from merp import audit, db

LEVELS = ["part", "subassembly", "assembly"]
LEVEL_LABEL = {"part": "Part", "subassembly": "Sub-assembly", "assembly": "Assembly"}
RANK = {level: i for i, level in enumerate(LEVELS)}
MAX_QTY = 1_000_000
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
    planned = what the tasks are set to make; made_of = the recipe as text."""
    return db.df(f"""
        SELECT i.id, i.scope_id, i.level, i.part_number, i.description, i.qty_needed,
               COALESCE((SELECT SUM(ti.qty) FROM task_items ti WHERE ti.item_id = i.id AND ti.role = 'output'), 0)::int AS planned,
               COALESCE((SELECT string_agg(c.qty_per || ' × ' || ci.part_number, ', ' ORDER BY ci.part_number)
                         FROM item_components c JOIN scope_items ci ON ci.id = c.component_id WHERE c.item_id = i.id), '') AS made_of
        FROM scope_items i WHERE i.scope_id = ANY(:ids)
        ORDER BY i.scope_id, {_LEVEL_ORDER}, lower(i.part_number)""", ids=[int(s) for s in scope_ids])


def components_of(item_id: int) -> dict[int, int]:
    d = db.df_fresh("SELECT component_id, qty_per FROM item_components WHERE item_id = :i", i=int(item_id))
    return {int(r.component_id): int(r.qty_per) for r in d.itertuples()}


def task_items_df(task_ids: list[int]) -> pd.DataFrame:
    """What the tasks make and use, with the item's part number and level."""
    return db.df("""
        SELECT ti.task_id, ti.item_id, ti.role, ti.qty, i.part_number, i.level, i.description
        FROM task_items ti JOIN scope_items i ON i.id = ti.item_id WHERE ti.task_id = ANY(:ids)
        ORDER BY ti.task_id, ti.role DESC, lower(i.part_number)""", ids=[int(t) for t in task_ids])


def io_text(df: pd.DataFrame, task_id: int, role: str) -> str:
    """'10 × P001, 4 × P002' for what a task makes (role 'output') or uses ('input')."""
    d = df[(df["task_id"] == task_id) & (df["role"] == role)]
    return ", ".join(f"{int(r.qty)} × {r.part_number}" for r in d.itertuples())


def task_io(task_id: int) -> tuple[dict[int, int], dict[int, int]]:
    """(inputs, outputs) of a task as {item_id: qty}."""
    d = db.df_fresh("SELECT item_id, role, qty FROM task_items WHERE task_id = :t", t=int(task_id))
    ins = {int(r.item_id): int(r.qty) for r in d.itertuples() if r.role == "input"}
    outs = {int(r.item_id): int(r.qty) for r in d.itertuples() if r.role == "output"}
    return ins, outs


def planned_elsewhere(scope_id: int, task_id: int | None) -> dict[int, int]:
    """What the scope's other tasks are already set to make, per item: the editor starts from what is still missing."""
    d = db.df_fresh("SELECT item_id, SUM(qty)::int AS q FROM task_items WHERE role = 'output' AND item_id IN "
                    "(SELECT id FROM scope_items WHERE scope_id = :s) AND task_id IS DISTINCT FROM :t GROUP BY item_id", s=int(scope_id), t=task_id)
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
        "OR EXISTS (SELECT 1 FROM task_items WHERE item_id = :i)"), {"i": item_id}).scalar())


def save_item(item_id: int, level: str, number: str, description: str, qty_needed: int, components: dict[int, int]) -> None:
    """Change an item and its recipe in one go. components: {component item id: quantity per one unit of this item}.
    Raises ValueError for anything the rules refuse; IntegrityError for a part number the scope already has."""
    if level not in RANK:
        raise ValueError("Choose a level.")
    number = number.strip()
    if not number:
        raise ValueError("Enter a part number.")
    qty_needed = _check_qty(qty_needed, number)
    with db.get_engine().begin() as conn:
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
        conn.execute(text("DELETE FROM item_components WHERE item_id = :i"), {"i": item_id})
        for cid, qty in components.items():
            conn.execute(text("INSERT INTO item_components (scope_id, item_id, component_id, qty_per) VALUES (:s, :i, :c, :q)"),
                         {"s": scope_id, "i": item_id, "c": cid, "q": int(qty)})
        audit.record("item.edit", "scope_item", item_id, {"part_number": number, "level": level, "qty_needed": qty_needed,
                                                          "made_of": {str(k): v for k, v in components.items()}}, conn=conn)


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
    with db.get_engine().begin() as conn:
        row = conn.execute(text("DELETE FROM scope_items WHERE id = :i RETURNING scope_id, part_number"), {"i": item_id}).first()
        if row:
            audit.record("item.delete", "scope", row[0], {"part_number": row[1]}, conn=conn)


def set_task_items(conn, task_id: int, inputs: dict[int, int], outputs: dict[int, int]) -> None:
    """Replace what a task makes and uses (inside the caller's transaction). Raises ValueError when a rule is broken:
    the task needs a scope, every item must be of that scope, an item cannot be both used and made, and what a task uses is of a lower
    level than what it makes (raw material -> parts -> sub-assemblies -> assemblies)."""
    scope_id = conn.execute(text("SELECT scope_id FROM tasks WHERE id = :t FOR UPDATE"), {"t": task_id}).scalar()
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


def violations() -> list[str]:
    """Rows that break the rules, written as queries so the checks can be run any time (empty = all good)."""
    q = {
        "a recipe uses an item of the same or a higher level": """
            SELECT c.item_id FROM item_components c JOIN scope_items a ON a.id = c.item_id JOIN scope_items b ON b.id = c.component_id
            WHERE CASE b.level WHEN 'part' THEN 0 WHEN 'subassembly' THEN 1 ELSE 2 END >= CASE a.level WHEN 'part' THEN 0 WHEN 'subassembly' THEN 1 ELSE 2 END""",
        "a task has items of another scope than its own": """
            SELECT ti.task_id FROM task_items ti JOIN scope_items i ON i.id = ti.item_id JOIN tasks t ON t.id = ti.task_id
            WHERE t.scope_id IS DISTINCT FROM i.scope_id""",
    }
    return [name for name, sql in q.items() if not db.df_fresh(sql).empty]
