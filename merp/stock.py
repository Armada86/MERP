"""The stock ledger of raw materials, and adding or editing a material. Every change of raw_materials.stock_qty is one row of stock_movements, so stock_qty is the
sum of its movements. merp/services.py re-exports these names, so services.move_stock and the others work as before."""
from sqlalchemy import text

from merp import audit, db, notifications, permissions, util


# ---- the stock ledger: every change of raw_materials.stock_qty is one row of stock_movements, so stock_qty = the sum of its movements ----
def move_stock(conn, material_id: int, qty: float, kind: str, *, task_id: int | None = None, note: str | None = None,
               by: int | None = None, lot_id: int | None = None) -> float:
    """Change a material's stock by qty (negative = out) and write it in the ledger, in the caller's transaction. Returns the new stock.
    Stock is allowed to go below zero (the work was done); callers tell the person."""
    qty = float(qty)
    if qty != 0:
        conn.execute(text("INSERT INTO stock_movements (material_id, qty, kind, task_id, note, created_by, lot_id) "
                          "VALUES (:m, :q, :k, :t, :n, :b, :l)"),
                     {"m": material_id, "q": qty, "k": kind, "t": task_id, "n": note or None, "b": by, "l": lot_id})
    row = conn.execute(text("UPDATE raw_materials SET stock_qty = stock_qty + :q WHERE id = :m RETURNING stock_qty, reorder_level, name, unit"),
                       {"q": qty, "m": material_id}).first()
    new, reorder = round(float(row[0]), 3), float(row[1])
    old = round(new - qty, 3)
    if qty < 0 and old >= 0 > new:
        notifications.notify(conn, "negative_stock", f"Stock below zero: {row[2]}", f"Now {new:g} {row[3]}. The count is probably out of date: check it.",
                             material_id=material_id)
    elif qty < 0 and old > reorder >= new:
        notifications.notify(conn, "low_stock", f"Low stock: {row[2]}", f"{new:g} {row[3]} left (reorder at {reorder:g}).", material_id=material_id)
    return new


def adjust_stock(material_id: int, delta: float, note: str, by: int | None) -> float:
    """Receive (positive) or issue (negative) stock by hand. A reason or reference is required. Returns the new stock."""
    if not delta:
        raise ValueError("Enter an amount other than zero.")
    if not (note or "").strip():
        raise ValueError("Write the reason or reference (a delivery note, a count, a PO number ...).")
    with db.get_engine().begin() as conn:
        return move_stock(conn, material_id, delta, "receipt" if delta > 0 else "issue", note=note.strip(), by=by)


@permissions.guard("setup.materials")
def create_material(name: str, unit: str, stock: float, reorder: float, type_id, category_id, substrate_id, thickness, length, width,
                    by: int | None = None, size_unit: str = "mm") -> int:
    """Add a material. thickness, length and width are typed in size_unit ('mm' or 'in'). ValueError for any other unit."""
    if size_unit not in ("mm", "in"):
        raise ValueError("The size unit is millimeters (mm) or inches (in).")
    with db.get_engine().begin() as conn:
        mid = conn.execute(text(
            "INSERT INTO raw_materials (name, unit, stock_qty, reorder_level, type_id, category_id, substrate_id, thickness, length, width, size_unit) "
            "VALUES (:n, :u, 0, :r, :t, :c, :s, :th, :ln, :wd, :su) RETURNING id"),
            dict(n=name, u=unit, r=reorder, t=type_id, c=category_id, s=substrate_id, th=thickness, ln=length, wd=width, su=size_unit)).scalar()
        if stock:
            move_stock(conn, mid, stock, "opening", note="Opening stock", by=by)
        audit.record("material.add", "material", mid, {"name": name, "unit": unit, "size_unit": size_unit, "opening_stock": stock}, conn=conn)
    return mid


@permissions.guard("setup.materials")
def update_material(material_id: int, name: str, unit: str, reorder: float, active: bool, type_id, category_id, substrate_id, thickness, length, width,
                    size_unit: str = "mm", by: int | None = None) -> None:
    """Save a material's details (its stock is not changed here). The cutting rules inside it follow a new name. ValueError for any size unit but mm or in."""
    from merp import generate
    if size_unit not in ("mm", "in"):
        raise ValueError("The size unit is millimeters (mm) or inches (in).")
    before = db.df_fresh("SELECT name, unit, reorder_level, active, size_unit FROM raw_materials WHERE id = :i", i=int(material_id))
    if before.empty:
        raise ValueError("That material does not exist any more.")
    b = before.iloc[0]
    unit = unit.strip() or "pcs"
    db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a, type_id=:t, category_id=:c, "
           "substrate_id=:s, thickness=:th, length=:ln, width=:wd, size_unit=:su WHERE id=:i",
           n=name.strip(), u=unit, r=reorder, a=active, t=type_id, c=category_id, s=substrate_id,
           th=thickness, ln=length, wd=width, su=size_unit, i=int(material_id))
    audit.record("material.edit", "material", int(material_id), {"before": {"name": b["name"], "unit": b["unit"], "reorder_level": float(b["reorder_level"]),
                                                                           "active": bool(b["active"]), "size_unit": util.nn(b["size_unit"]) or "mm"},
                                                                 "after": {"name": name.strip(), "unit": unit, "reorder_level": reorder, "active": active,
                                                                           "size_unit": size_unit}})
    generate.rename_material(b["name"], name.strip())


def stock_mismatches():
    """Materials whose stock_qty is not the sum of their ledger rows (someone changed the number outside the app)."""
    return db.df_fresh("""SELECT m.id, m.name, m.unit, m.stock_qty, COALESCE(SUM(s.qty), 0) AS ledger_qty
                          FROM raw_materials m LEFT JOIN stock_movements s ON s.material_id = m.id
                          GROUP BY m.id HAVING m.stock_qty <> COALESCE(SUM(s.qty), 0) ORDER BY m.name""")


def _restore_task_stock(conn, task_ids, note: str, by: int | None) -> int:
    """Put back into stock what these tasks took out and forget the quantities used: what was drawn from a lot goes back to that lot, the rest
    (what was confirmed as used when the task was finished, beyond the lots) goes back to the material's unlabelled stock. Returns how many were put back."""
    ids, n, drawn = list(task_ids), 0, {}
    for task_id, mid, lot_id, net in conn.execute(text(
            "SELECT task_id, material_id, lot_id, -SUM(qty) FROM stock_movements WHERE task_id = ANY(:ids) AND lot_id IS NOT NULL "
            "GROUP BY task_id, material_id, lot_id HAVING SUM(qty) <> 0 ORDER BY task_id, lot_id"), {"ids": ids}).all():
        move_stock(conn, mid, float(net), "task_reopen", task_id=task_id, lot_id=lot_id, note=note, by=by)
        drawn[(task_id, mid)] = drawn.get((task_id, mid), 0.0) + float(net)
        n += 1
    rows = conn.execute(text("SELECT task_id, material_id, SUM(qty_used) FROM task_materials WHERE task_id = ANY(:ids) AND qty_used IS NOT NULL "
                             "GROUP BY task_id, material_id ORDER BY task_id, material_id"), {"ids": ids}).all()
    for task_id, mid, used in rows:
        rest = float(used or 0) - drawn.get((task_id, mid), 0.0)
        if rest > 0:
            move_stock(conn, mid, rest, "task_reopen", task_id=task_id, note=note, by=by)
            n += 1
    conn.execute(text("UPDATE task_materials SET qty_used = NULL WHERE task_id = ANY(:ids) AND qty_used IS NOT NULL"), {"ids": ids})
    return n
