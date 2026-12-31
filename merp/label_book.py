"""The list of every label (skid labels and material labels): the numbers, the list, finding one by its number and the fields of a skid's label.
The screen that draws it is screens/label_book_ui.py."""
import re

import pandas as pd

from merp import db, services, util

_SPLIT = re.compile(r"^(SK|LT)?(\d+)$")


def count() -> int:
    return int(db.scalar("SELECT (SELECT COUNT(*) FROM skids) + (SELECT COUNT(*) FROM material_lots)") or 0)


def labels_df() -> pd.DataFrame:
    """Every label, newest first. id is the skid's id, or minus the lot's id (the two tables count separately)."""
    return db.df("""
        SELECT * FROM (
            SELECT s.id::bigint AS id, s.code, 'skid' AS kind, j.job_number AS title, COALESCE(p.name, '') AS sub,
                   CASE WHEN t.id IS NULL THEN '' ELSE COALESCE(s.step || ' · ', '') || 'TK' || lpad(t.id::text, 6, '0') || ' · ' || t.name END AS what,
                   s.part_numbers AS detail, s.created_at AS at, COALESCE(e.full_name, '') AS who, (s.voided_at IS NOT NULL) AS voided
            FROM skids s JOIN jobs j ON j.id = s.job_id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN tasks t ON t.id = s.task_id
                 LEFT JOIN employees e ON e.id = s.created_by
            UNION ALL
            SELECT -l.id, l.code, 'lot', m.name, COALESCE(l.supplier, ''), COALESCE(l.reference, ''),
                   trim(trailing '.' FROM trim(trailing '0' FROM l.qty_received::text)) || ' ' || m.unit, l.received_at, COALESCE(e.full_name, ''), FALSE
            FROM material_lots l JOIN raw_materials m ON m.id = l.material_id LEFT JOIN employees e ON e.id = l.received_by
        ) x ORDER BY at DESC, code DESC LIMIT 3000""")


def find(text: str) -> tuple[int | None, str]:
    """(id, '') of the label with this number, or (None, why not). Takes what a scanner or a person types: SK000003, sk000003, SK3, a plain 3
    (when a skid and a lot both have that number the letters are needed)."""
    code = services.normalize_code(text)
    m = _SPLIT.match(code)
    if m:
        n = f"{int(m.group(2)):06d}"
        cands = [m.group(1) + n] if m.group(1) else [f"SK{n}", f"LT{n}"]
    else:
        cands = [code]
    hits = []
    for c in cands:
        sid = db.scalar("SELECT id FROM skids WHERE code = :c", c=c)
        if sid is not None:
            hits.append((int(sid), c))
        lid = db.scalar("SELECT id FROM material_lots WHERE code = :c", c=c)
        if lid is not None:
            hits.append((-int(lid), c))
    if not hits:
        return None, f"No label is numbered {code}."
    if len(hits) > 1:
        return None, f"{' and '.join(c for _, c in hits)} both exist: type the letters too."
    return hits[0][0], ""


def skid_fields(skid_id: int) -> dict | None:
    """What the label of a skid shows, from what is stored (the person who finished the task; the date it was made)."""
    r = db.df_fresh("""
        SELECT s.id, s.code, s.part_numbers, s.created_at, j.id AS job_id, j.job_number, p.name AS project, t.name AS task,
               CASE WHEN t.id IS NULL THEN NULL ELSE 'TK' || lpad(t.id::text, 6, '0') END AS task_code, d.name AS department,
               sc.number || ' · ' || sc.title AS scope, COALESCE(ce.full_name, e.full_name) AS finished_by,
               s.voided_at, s.void_reason, ve.full_name AS voided_by, s.step, ps.name AS step_name
        FROM skids s JOIN jobs j ON j.id = s.job_id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN tasks t ON t.id = s.task_id
             LEFT JOIN departments d ON d.id = t.department_id LEFT JOIN scopes sc ON sc.id = t.scope_id
             LEFT JOIN employees ce ON ce.id = t.completed_by LEFT JOIN employees e ON e.id = s.created_by LEFT JOIN employees ve ON ve.id = s.voided_by
             LEFT JOIN process_steps ps ON ps.letter = s.step
        WHERE s.id = :i""", i=int(skid_id))
    return None if r.empty else {k: util.nn(v) for k, v in r.iloc[0].to_dict().items()}
