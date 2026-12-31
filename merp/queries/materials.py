"""The Materials page and Setups > Materials."""
from merp import db, catalog


def material_list():
    """The materials list with stock, lots and what is on order."""
    return db.df("""
    SELECT m.id, m.name, m.unit, m.thickness, m.length, m.width, m.size_unit, m.stock_qty, m.reorder_level, m.active, m.type_id,
           m.stock_qty <= m.reorder_level AS low_stock, mt.name AS type_name, mc.name AS category_name, ms.name AS substrate_name
    FROM raw_materials m LEFT JOIN material_types mt ON mt.id = m.type_id
         LEFT JOIN material_categories mc ON mc.id = m.category_id
         LEFT JOIN material_substrates ms ON ms.id = m.substrate_id
    ORDER BY m.active DESC, m.name""")


def material_used_by(mat_id):
    """The tasks a material was used for."""
    return db.df("""
            SELECT j.job_number, t.name AS task, d.name AS department, t.status, tm.qty_required AS qty,
                   tm.added_by IS NOT NULL AS added_by_operator
            FROM task_materials tm JOIN tasks t ON t.id = tm.task_id JOIN jobs j ON j.id = t.job_id
            JOIN departments d ON d.id = t.department_id
            WHERE tm.material_id = :m AND j.status <> 'cancelled' ORDER BY (t.status = 'completed'), j.id, t.sequence""",
                     m=int(mat_id))


def material_history(mat_id):
    """The stock history of one material."""
    return db.df("""
            SELECT s.created_at, s.kind, s.qty, s.note, e.full_name AS who, j.job_number, t.name AS task, l.code AS lot
            FROM stock_movements s LEFT JOIN material_lots l ON l.id = s.lot_id LEFT JOIN employees e ON e.id = s.created_by
                 LEFT JOIN tasks t ON t.id = s.task_id LEFT JOIN jobs j ON j.id = t.job_id
            WHERE s.material_id = :m ORDER BY s.created_at DESC, s.id DESC LIMIT 300""", m=int(mat_id))


def setup_materials():
    """The materials of Setups > Materials with their type, category and substrate."""
    return db.df(f"""SELECT m.id, m.name, m.unit, m.thickness, m.length, m.width, m.size_unit, m.stock_qty, m.reorder_level, m.active,
                            m.type_id, m.category_id, m.substrate_id, {catalog.NAMES}
                     FROM raw_materials m {catalog.JOIN} ORDER BY m.active DESC, m.name""")

