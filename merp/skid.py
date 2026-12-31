"""What is on a skid label: which parts and how many of each, so that a label, the task that made it and the parts it carries stay connected.
A label is made from part-number lines ("P001-01-24-003 x10"); every line that names a part of the job and has a quantity is linked to that part
(table skid_items). Voiding a label takes back exactly those pieces. A line that names nothing known, or has no quantity, stays text on the label."""
import pandas as pd
from sqlalchemy import text

from merp import audit, db, items, labels, permissions


def resolve(conn, task_id: int | None, job_id: int, part_text: str) -> tuple[dict[int, int], list[str]]:
    """({item id: pieces}, [lines that could not be linked]). A line matches by its full code (part-scope-job) or, inside the task's own scope, by the
    short part number. A line without a quantity is not linked."""
    rows = conn.execute(text("""
        SELECT i.id, upper(i.part_number), upper(i.part_number || '-' || sc.number || '-' || j.job_number),
               (i.scope_id = (SELECT scope_id FROM tasks WHERE id = :t)) AS own
        FROM scope_items i JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id WHERE j.id = :j"""), {"t": task_id, "j": job_id}).all()
    full = {r[2]: int(r[0]) for r in rows}
    short = {r[1]: int(r[0]) for r in rows if r[3]}
    linked: dict[int, int] = {}
    unlinked: list[str] = []
    for code, pieces in labels.parse_parts(part_text):
        item = full.get(code.upper()) or short.get(code.upper())
        if item is None or not pieces or pieces <= 0:
            unlinked.append(code)
            continue
        linked[item] = linked.get(item, 0) + int(pieces)
    return linked, unlinked


def sync(conn, skid_id: int, task_id: int | None, job_id: int, part_text: str) -> tuple[dict[int, int], list[str]]:
    """Write the links of a label (a reprint replaces them) and return what resolve found."""
    linked, unlinked = resolve(conn, task_id, job_id, part_text)
    conn.execute(text("DELETE FROM skid_items WHERE skid_id = :s"), {"s": skid_id})
    for item_id, qty in linked.items():
        conn.execute(text("INSERT INTO skid_items (skid_id, item_id, qty) VALUES (:s, :i, :q)"), {"s": skid_id, "i": item_id, "q": qty})
    return linked, unlinked


def over_counted(conn, task_id: int | None) -> list[str]:
    """Codes of the parts that the live labels of a task carry more of than the task has counted as made (a label made before counting, or a typo)."""
    if task_id is None:
        return []
    rows = conn.execute(text("""
        SELECT i.part_number || '-' || sc.number || '-' || j.job_number, l.carried, m.made
        FROM (SELECT si.item_id, SUM(si.qty)::int AS carried FROM skid_items si JOIN skids s ON s.id = si.skid_id
              WHERE s.task_id = :t AND s.voided_at IS NULL GROUP BY si.item_id) l
        JOIN scope_items i ON i.id = l.item_id JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id
        LEFT JOIN LATERAL (SELECT COALESCE(SUM(qty), 0)::int AS made FROM item_movements WHERE task_id = :t AND item_id = l.item_id AND kind IN ('made', 'step')) m ON TRUE
        WHERE l.carried > m.made ORDER BY 1"""), {"t": task_id}).all()
    return [f"{r[0]} (labels carry {r[1]}, counted {r[2]})" for r in rows]


def lines(conn, skid_id: int) -> tuple[list[dict], list[str]]:
    """What a label carries: [{item_id, code, qty}] and the text lines that are not linked. A label made before links existed is read from its text."""
    rows = conn.execute(text("""
        SELECT si.item_id, i.part_number || '-' || sc.number || '-' || j.job_number, si.qty
        FROM skid_items si JOIN scope_items i ON i.id = si.item_id JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id
        WHERE si.skid_id = :s ORDER BY i.part_number"""), {"s": skid_id}).all()
    s = conn.execute(text("SELECT task_id, job_id, part_numbers FROM skids WHERE id = :s"), {"s": skid_id}).first()
    if s is None:
        return [], []
    linked, unlinked = resolve(conn, s[0], s[1], s[2])
    if rows:
        return [{"item_id": int(r[0]), "code": r[1], "qty": int(r[2])} for r in rows], unlinked
    codes = {int(r[0]): r[1] for r in conn.execute(text(
        "SELECT i.id, i.part_number || '-' || sc.number || '-' || j.job_number FROM scope_items i JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id "
        "WHERE i.id = ANY(:ids)"), {"ids": list(linked)})}
    return [{"item_id": i, "code": codes[i], "qty": q} for i, q in sorted(linked.items(), key=lambda kv: codes[kv[0]])], unlinked


def _take(conn, skid_task: int | None, item_id: int, qty: int) -> tuple[int, int]:
    """(how many of the label's pieces can be taken back, how many of those are in stock): not more than the task counted as made (not more than exists,
    if the task is gone). Pieces counted before the last step of the item's route are not in stock yet, so taking them back does not change the stock."""
    rows = {k: (items.net(conn, skid_task, item_id, k) if skid_task is not None else
                int(conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE item_id = :i AND kind = :k"), {"i": item_id, "k": k}).scalar()))
            for k in ("made", "step")}
    made, step = max(0, rows["made"]), max(0, rows["step"])
    take = max(0, min(qty, made + step))
    return take, min(take, made)


def preview(skid_id: int) -> dict | None:
    """For the question put before a label is voided: the parts on it, what the task counted, the stock of each now and if they are taken back."""
    with db.get_engine().connect() as conn:
        s = conn.execute(text("SELECT code, task_id, voided_at FROM skids WHERE id = :s"), {"s": skid_id}).first()
        if s is None:
            return None
        ls, unlinked = lines(conn, skid_id)
        rows = []
        for ln in ls:
            take, in_stock = _take(conn, s[1], ln["item_id"], ln["qty"])
            stock = items.available(conn, ln["item_id"])
            rows.append({"item_id": ln["item_id"], "code": ln["code"], "on_label": ln["qty"], "taken_back": take, "stock": stock, "stock_after": stock - in_stock})
    return {"code": s[0], "voided": s[2] is not None, "parts": pd.DataFrame(rows, columns=["item_id", "code", "on_label", "taken_back", "stock", "stock_after"]),
            "unlinked": unlinked}


@permissions.guard("label.void")
def void(skid_id: int, by: int | None, parts: str = "take_back", reason: str = "") -> bool:
    """Void a label (it stays in the list, marked voided, and is not printed again) and, with parts='take_back', take back the pieces it carries from
    the stock of made parts (new rows: the old ones stay). parts='keep' voids only the label. False if the label is unknown or already voided."""
    if parts not in ("keep", "take_back"):
        raise ValueError("Choose to take the parts back or to keep them.")
    reason = " ".join((reason or "").split())[:300]
    with db.get_engine().begin() as conn:
        s = conn.execute(text("SELECT task_id FROM skids WHERE id = :s FOR UPDATE"), {"s": skid_id}).first()
        if s is None:
            return False
        if s[0] is not None:
            conn.execute(text("SELECT 1 FROM tasks WHERE id = :t FOR UPDATE"), {"t": s[0]})            # counts of one task are entered one at a time
        row = conn.execute(text("UPDATE skids SET voided_at = now(), voided_by = :b, void_reason = :r WHERE id = :s AND voided_at IS NULL RETURNING code"),
                           {"s": skid_id, "b": by, "r": reason or None}).first()
        if row is None:
            return False
        taken = []
        if parts == "take_back":
            ls, _ = lines(conn, skid_id)
            for ln in ls:
                q, _ = items.retract(conn, s[0], ln["item_id"], ln["qty"], f"Label {row[0]} voided: parts taken back" + (f" ({reason})" if reason else ""), by)
                if q:
                    taken.append(f"{ln['code']} x{q}")
        audit.record("skid.void", "skid", skid_id, {"label": row[0], "parts": "taken back" if parts == "take_back" else "kept", "taken_back": taken, "reason": reason or None}, conn=conn)
    return True
