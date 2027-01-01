"""Material lots: one label per delivery (LT000123), what is left of each lot, and taking material out of a lot by scanning its label on a task.
A lot is a ledger too: what is left is the sum of its rows. merp/services.py re-exports these names, so services.receive_lot and the others work as before."""
from sqlalchemy import text

from merp import audit, db, util
from merp.stock import move_stock


# ---- material lots: one per delivery, with a barcode label; scanning a label at a task takes material out of that lot ----
LOT_LEFT_SQL = "COALESCE((SELECT SUM(s.qty) FROM stock_movements s WHERE s.lot_id = l.id), 0)"


def normalize_code(code: str) -> str:
    """What a person or a scanner typed, as a lot code: no spaces, capitals (a scanner may add a line break)."""
    return "".join(str(code or "").split()).upper()


def unlabelled_stock(material_id: int) -> float:
    """Stock of a material that is not in any lot (counted before lots existed, or adjusted by hand): stock minus what the lots hold."""
    return float(db.scalar("""SELECT m.stock_qty - COALESCE((SELECT SUM(s.qty) FROM stock_movements s WHERE s.material_id = m.id AND s.lot_id IS NOT NULL), 0)
                              FROM raw_materials m WHERE m.id = :m""", m=material_id) or 0)


def receive_lot(material_id: int, qty: float, supplier: str = "", reference: str = "", note: str = "", by: int | None = None,
                from_stock: bool = False) -> dict:
    """A delivery arrives: a lot with its code (LT000123) and its quantity goes into stock. from_stock=True makes the lot from stock that is already
    counted (not a new delivery), so the material's stock does not change. Returns {id, code}."""
    qty = round(float(qty or 0), 3)
    if qty <= 0:
        raise ValueError("Enter the quantity received.")
    with db.get_engine().begin() as conn:
        mat = conn.execute(text("SELECT name, unit, active FROM raw_materials WHERE id = :m FOR UPDATE"), {"m": material_id}).first()
        if mat is None or not mat[2]:
            raise ValueError("Choose a material that is in use.")
        if from_stock:
            free = float(conn.execute(text("""SELECT m.stock_qty - COALESCE((SELECT SUM(s.qty) FROM stock_movements s WHERE s.material_id = m.id AND s.lot_id IS NOT NULL), 0)
                                              FROM raw_materials m WHERE m.id = :m"""), {"m": material_id}).scalar() or 0)
            if qty > free + 1e-9:
                raise ValueError(f"Only {free:g} {mat[1]} of {mat[0]} is not in a lot yet.")
        row = conn.execute(text("""
            WITH n AS (SELECT nextval(pg_get_serial_sequence('material_lots', 'id')) AS id)
            INSERT INTO material_lots (id, code, material_id, qty_received, supplier, reference, note, relabel, received_by)
            SELECT id, 'LT' || lpad(id::text, 6, '0'), :m, :q, :s, :r, :n, :rl, :b FROM n RETURNING id, code"""),
            {"m": material_id, "q": qty, "s": (supplier or "").strip() or None, "r": (reference or "").strip() or None,
             "n": (note or "").strip() or None, "rl": from_stock, "b": by}).mappings().first()
        if from_stock:                                      # the same quantity leaves the unlabelled stock and enters the lot: the total stays
            for lot, q in ((None, -qty), (row["id"], qty)):
                conn.execute(text("INSERT INTO stock_movements (material_id, qty, kind, note, created_by, lot_id) VALUES (:m, :q, 'relabel', :n, :b, :l)"),
                             {"m": material_id, "q": q, "n": f"Labelled as lot {row['code']}", "b": by, "l": lot})
        else:
            move_stock(conn, material_id, qty, "receipt", note=f"Lot {row['code']}" + (f": {reference.strip()}" if (reference or "").strip() else ""),
                       by=by, lot_id=row["id"])
        audit.record("lot.receive" if not from_stock else "lot.label", "material", material_id,
                     {"lot": row["code"], "material": mat[0], "qty": qty, "supplier": supplier or None, "reference": reference or None}, conn=conn,
                     actor=None if by is None else {"id": by, "full_name": conn.execute(text("SELECT full_name FROM employees WHERE id = :i"), {"i": by}).scalar()})
    return {"id": int(row["id"]), "code": row["code"]}


def lots_for_material(material_id: int):
    """The lots of a material, newest first, with the quantity left in each."""
    return db.df_fresh(f"""SELECT l.id, l.code, l.qty_received, {LOT_LEFT_SQL} AS qty_left, l.supplier, l.reference, l.note, l.relabel,
                                  l.received_at, e.full_name AS received_by
                           FROM material_lots l LEFT JOIN employees e ON e.id = l.received_by
                           WHERE l.material_id = :m ORDER BY l.id DESC""", m=material_id)


def lot_info(lot_id: int | None = None, code: str | None = None) -> dict | None:
    """One lot with its material and what is left, found by id or by the code that was scanned or typed."""
    where, params = ("l.id = :i", {"i": lot_id}) if lot_id is not None else ("l.code = :c", {"c": normalize_code(code or "")})
    r = db.df_fresh(f"""SELECT l.id, l.code, l.material_id, l.qty_received, {LOT_LEFT_SQL} AS qty_left, l.supplier, l.reference, l.note, l.received_at,
                               m.name AS material, m.unit, m.thickness, m.length, m.width, m.size_unit, m.active
                        FROM material_lots l JOIN raw_materials m ON m.id = l.material_id WHERE {where}""", **params)
    return None if r.empty else {k: util.nn(v) for k, v in r.iloc[0].to_dict().items()}


def _drawn(conn, task_id: int, material_id: int) -> float:
    """Net quantity of a material the task has taken from lots so far."""
    return float(conn.execute(text("SELECT COALESCE(-SUM(qty), 0) FROM stock_movements WHERE task_id = :t AND material_id = :m AND lot_id IS NOT NULL"),
                              {"t": task_id, "m": material_id}).scalar())


def _put_back_to_lots(conn, task_id: int, material_id: int, qty: float, by: int | None, kind: str, note: str) -> float:
    """Return qty to the lots the task took this material from (the lot it took from last first). Returns what could not be put back."""
    left = qty
    for lot_id, net in conn.execute(text("SELECT lot_id, -SUM(qty) AS net FROM stock_movements WHERE task_id = :t AND material_id = :m AND lot_id IS NOT NULL "
                                         "GROUP BY lot_id HAVING SUM(qty) < 0 ORDER BY MAX(id) DESC"), {"t": task_id, "m": material_id}).all():
        if left <= 0:
            break
        back = min(left, float(net))
        move_stock(conn, material_id, back, kind if kind != "task_use" else "lot_return", task_id=task_id, lot_id=lot_id, note=note, by=by)
        left = round(left - back, 3)
    return left


def draw_from_lot(task_id: int, code: str, qty: float, employee_id: int) -> dict:
    """The task holder scans a lot's label and says how much they take: it comes out of that lot (and the material's stock) now. Allowed before or after the
    task has started, not after it is finished. A material the task did not list is added to it as the person's own addition. The lot may go below zero
    (the work was done): the result says so. Returns {ok, error, lot, material, unit, left, added}."""
    qty = round(float(qty or 0), 3)
    code = normalize_code(code)
    if qty <= 0:
        return {"ok": False, "error": "Enter how much you are taking."}
    if not code:
        return {"ok": False, "error": "Scan the lot label or type its code."}
    with db.get_engine().begin() as conn:
        lot = conn.execute(text("SELECT l.id, l.material_id, m.name, m.unit, m.active FROM material_lots l JOIN raw_materials m ON m.id = l.material_id "
                                "WHERE l.code = :c FOR UPDATE OF l"), {"c": code}).first()
        if lot is None:
            return {"ok": False, "error": f"No lot with the code {code}. Check the label."}
        if not lot[4]:
            return {"ok": False, "error": f"{lot[2]} is switched off in the materials list."}
        task = conn.execute(text("""SELECT t.status, EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :e)
                                    FROM tasks t WHERE t.id = :t FOR UPDATE OF t"""), {"t": task_id, "e": employee_id}).first()
        if task is None or task[0] == "completed" or not task[1]:
            return {"ok": False, "error": "You cannot take material for this task now: it may be finished, or you are not assigned to it."}
        listed = conn.execute(text("SELECT 1 FROM task_materials WHERE task_id = :t AND material_id = :m"), {"t": task_id, "m": lot[1]}).scalar()
        if not listed:
            conn.execute(text("INSERT INTO task_materials (task_id, material_id, qty_required, added_by) VALUES (:t, :m, :q, :e) "
                              "ON CONFLICT (task_id, material_id, (COALESCE(added_by, 0))) DO UPDATE SET qty_required = task_materials.qty_required + EXCLUDED.qty_required"),
                         {"t": task_id, "m": lot[1], "q": qty, "e": employee_id})
        move_stock(conn, lot[1], -qty, "lot_draw", task_id=task_id, lot_id=lot[0], note=f"Lot {code}", by=employee_id)
        left = float(conn.execute(text("SELECT COALESCE(SUM(qty), 0) FROM stock_movements WHERE lot_id = :l"), {"l": lot[0]}).scalar())
    return {"ok": True, "error": None, "lot": code, "material": lot[2], "unit": lot[3], "left": round(left, 3), "added": not listed}


def put_back_to_lot(task_id: int, lot_id: int, qty: float, employee_id: int) -> bool:
    """Undo a scan: give some of what the task took back to the lot (not more than it took; not once the task is finished)."""
    qty = round(float(qty or 0), 3)
    if qty <= 0:
        return False
    with db.get_engine().begin() as conn:
        row = conn.execute(text("""SELECT s.material_id, -SUM(s.qty) FROM stock_movements s JOIN tasks t ON t.id = s.task_id
                                   WHERE s.task_id = :t AND s.lot_id = :l AND t.status <> 'completed'
                                     AND EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :e)
                                   GROUP BY s.material_id"""), {"t": task_id, "l": lot_id, "e": employee_id}).first()
        if row is None or qty > float(row[1]) + 1e-9:
            return False
        move_stock(conn, row[0], qty, "lot_return", task_id=task_id, lot_id=lot_id, note="Put back by the task holder", by=employee_id)
    return True


def lot_draws(task_ids):
    """What the tasks have taken from lots so far (net of anything put back): one row per task, material and lot."""
    ids = [int(i) for i in task_ids]
    if not ids:
        return db.df_fresh("SELECT NULL::int AS task_id, NULL::int AS material_id, NULL::bigint AS lot_id, NULL AS code, NULL AS material, NULL AS unit, "
                           "NULL::numeric AS qty WHERE FALSE")
    return db.df_fresh("""SELECT s.task_id, s.material_id, s.lot_id, l.code, m.name AS material, m.unit, -SUM(s.qty) AS qty
                          FROM stock_movements s JOIN material_lots l ON l.id = s.lot_id JOIN raw_materials m ON m.id = s.material_id
                          WHERE s.task_id = ANY(:ids) AND s.lot_id IS NOT NULL GROUP BY s.task_id, s.material_id, s.lot_id, l.code, m.name, m.unit
                          HAVING SUM(s.qty) <> 0 ORDER BY s.task_id, MAX(s.id)""", ids=ids)


def drawn_by_material(task_ids) -> dict[tuple[int, int], float]:
    """(task id, material id) -> quantity already taken from lots (so the finish form does not count it twice)."""
    d = lot_draws(task_ids)
    out: dict[tuple[int, int], float] = {}
    for r in d.itertuples():
        out[(int(r.task_id), int(r.material_id))] = out.get((int(r.task_id), int(r.material_id)), 0.0) + float(r.qty)
    return out
