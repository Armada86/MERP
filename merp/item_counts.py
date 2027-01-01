"""Counting what a task really made, used and scrapped. It is a ledger like the stock ledger: one row of item_movements per count, and an undo adds a cancelling row.
A piece counted at a step that is not the last of its item's route is "through its step", not made. merp/items.py re-exports these names, so items.record and the
others work as before."""
import pandas as pd
from sqlalchemy import text

from merp import db

MAX_QTY = 1_000_000                                                  # (also the limit of every quantity of the tree, see items.py)


# ---------------------------------------------------------------- counting what was really made, used and scrapped
KINDS = {"made": "output", "step": "output", "scrap": "output", "used": "input"}           # which line of the task each count belongs to


KIND_LABEL = {"made": "Made", "step": "Through its step", "scrap": "Scrapped", "used": "Used"}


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
