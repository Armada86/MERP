"""What the Find page asks: matches for a number or a name, and the facts of the one thing that is opened. Read only."""
from merp import db

# The full code of a part (part number, scope number, job number), as merp.items.full_code writes it.
_CODE = "i.part_number || '-' || sc.number || '-' || j.job_number"


def jobs_matching(term, limit):
    """Jobs whose number, project or customer contains the text; the job with exactly this number first."""
    return db.df("""
        SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.status, (lower(j.job_number) = lower(:t)) AS exact
        FROM jobs j LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
        WHERE position(lower(:t) in lower(j.job_number)) > 0 OR position(lower(:t) in lower(COALESCE(p.name, ''))) > 0
              OR position(lower(:t) in lower(COALESCE(c.name, ''))) > 0
        ORDER BY exact DESC, (j.status IN ('completed', 'cancelled')), j.created_at DESC, j.id DESC LIMIT :n""", t=term, n=limit)


def parts_matching(term, limit):
    """Parts, sub-assemblies and assemblies whose full code or description contains the text; an exact full code or part number first."""
    return db.df(f"""
        SELECT i.id, i.level, i.part_number, i.description, j.job_number, sc.number AS scope_number, {_CODE} AS code,
               (lower({_CODE}) = lower(:t) OR lower(i.part_number) = lower(:t)) AS exact
        FROM scope_items i JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id
        WHERE position(lower(:t) in lower({_CODE})) > 0 OR position(lower(:t) in lower(COALESCE(i.description, ''))) > 0
        ORDER BY exact DESC, (j.status IN ('completed', 'cancelled')), lower(i.part_number), j.job_number, sc.number LIMIT :n""", t=term, n=limit)


def materials_matching(term, limit):
    """Materials whose name or short code contains the text."""
    return db.df("""
        SELECT id, name, sku, unit, stock_qty, active, (lower(name) = lower(:t) OR lower(COALESCE(sku, '')) = lower(:t)) AS exact
        FROM raw_materials WHERE position(lower(:t) in lower(name)) > 0 OR position(lower(:t) in lower(COALESCE(sku, ''))) > 0
        ORDER BY exact DESC, active DESC, lower(name) LIMIT :n""", t=term, n=limit)


def labels_with_codes(codes):
    """The skid and material labels that carry one of these codes. id: the skid's id, or minus the lot's id (the two are counted apart)."""
    return db.df("""
        SELECT s.id::bigint AS id, s.code, 'Skid label' AS what, 'job ' || j.job_number AS sub, (s.voided_at IS NOT NULL) AS voided
        FROM skids s JOIN jobs j ON j.id = s.job_id WHERE s.code = ANY(:c)
        UNION ALL
        SELECT -l.id, l.code, 'Material label', m.name, FALSE FROM material_lots l JOIN raw_materials m ON m.id = l.material_id WHERE l.code = ANY(:c)
        ORDER BY code DESC""", c=list(codes))


def job_facts(job_id):
    return db.df("""
        SELECT j.id, j.job_number, j.description, j.status, j.priority, j.due_date, p.name AS project, c.name AS customer
        FROM jobs j LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id WHERE j.id = :j""", j=job_id)


def task_facts(task_id):
    """One task with its job, scope, department and who is on it."""
    return db.df("""
        SELECT t.id, t.name, t.status, t.step, t.scope_id, t.due_date, t.description, t.department_id, t.station_id, d.name AS department,
               j.id AS job_id, j.job_number, j.priority, p.name AS project, sc.number AS scope_number, sc.title AS scope_title,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{}') AS assignee_ids,
               COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name) FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                         WHERE a.task_id = t.id), '') AS people
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
        LEFT JOIN scopes sc ON sc.id = t.scope_id LEFT JOIN projects p ON p.id = j.project_id
        WHERE t.id = :t""", t=task_id)


def part_facts(item_id):
    """One part, sub-assembly or assembly with its scope and job, and what was counted of it."""
    return db.df(f"""
        SELECT i.id, i.scope_id, i.level, i.part_number, i.description, i.qty_needed, i.material, i.thickness, {_CODE} AS code,
               j.id AS job_id, j.job_number, p.name AS project, sc.number AS scope_number, sc.title AS scope_title,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'made'), 0)::int AS made,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'used'), 0)::int AS used,
               COALESCE((SELECT SUM(m.qty) FROM item_movements m WHERE m.item_id = i.id AND m.kind = 'scrap'), 0)::int AS scrap
        FROM scope_items i JOIN scopes sc ON sc.id = i.scope_id JOIN jobs j ON j.id = sc.job_id LEFT JOIN projects p ON p.id = j.project_id
        WHERE i.id = :i""", i=item_id)


def skid_facts(skid_id):
    return db.df("""
        SELECT s.id, s.code, s.part_numbers, s.step, s.created_at, s.voided_at, s.void_reason, j.id AS job_id, j.job_number, p.name AS project,
               t.id AS task_id, t.name AS task, e.full_name AS made_by
        FROM skids s JOIN jobs j ON j.id = s.job_id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN tasks t ON t.id = s.task_id
        LEFT JOIN employees e ON e.id = s.created_by WHERE s.id = :k""", k=skid_id)


def material_facts(mat_id):
    return db.df("""
        SELECT m.id, m.name, m.sku, m.unit, m.stock_qty, m.reorder_level, m.active, m.thickness, m.length, m.width, m.size_unit,
               ty.name AS type_name, ca.name AS category_name, su.name AS substrate_name
        FROM raw_materials m LEFT JOIN material_types ty ON ty.id = m.type_id LEFT JOIN material_categories ca ON ca.id = m.category_id
        LEFT JOIN material_substrates su ON su.id = m.substrate_id WHERE m.id = :m""", m=mat_id)
