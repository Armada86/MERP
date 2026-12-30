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
    """Choose the department that does a step (None: none). The task generator puts the tasks of the step there."""
    letter = str(letter).strip().upper()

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


def save_step(letter: str, name: str, active: bool = True) -> None:
    """Add a step (a new letter) or rename / switch off an existing one (the letter itself never changes)."""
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
