"""Material levels, categories and substrates. Each level is normally made from the one before it:
raw material -> part -> sub-assembly -> assembly. The lists live in the database so more can be added."""
from sqlalchemy import exc, text

from . import audit, db, permissions, util

# SQL pieces that put the three names next to a material (alias m = raw_materials).
JOIN = """LEFT JOIN material_types mt ON mt.id = m.type_id
          LEFT JOIN material_categories mc ON mc.id = m.category_id
          LEFT JOIN material_substrates ms ON ms.id = m.substrate_id"""
NAMES = "mt.name AS type_name, mc.name AS category_name, ms.name AS substrate_name"


def describe(type_name, category, substrate) -> str:
    """One line such as 'Raw material · Sheet · Steel'."""
    return " · ".join(p for p in (type_name, category, substrate) if isinstance(p, str) and p) or "No type"


SIZE_UNITS = {"mm": "Millimeters (mm)", "in": "Inches (in)"}       # the unit a material's thickness, width and length are typed in


def dims(r) -> str:
    """'3 x 1220 x 2440 mm' (or '0.125 x 48 x 96 in') from thickness, width and length in the material's size unit, or an empty string."""
    vals = [util.nn(r.get(k)) for k in ("thickness", "width", "length")]
    vals = [f"{float(v):g}" for v in vals if v is not None]
    unit = util.nn(r.get("size_unit")) or "mm"
    return " x ".join(vals) + f" {unit}" if vals else ""








# ---- the three lists themselves (Setups > Materials > Levels, categories and substrates) ---------
_TABLES = {"level": "material_types", "category": "material_categories", "substrate": "material_substrates"}
_PARENT = {"category": ("type_id", "material_types"), "substrate": ("category_id", "material_categories")}
# which materials (alias m) sit on an entry, directly or through what is under it
_USES = {
    "level": "m.type_id = :i OR m.category_id IN (SELECT id FROM material_categories WHERE type_id = :i) OR m.substrate_id IN "
             "(SELECT s.id FROM material_substrates s JOIN material_categories c ON c.id = s.category_id WHERE c.type_id = :i)",
    "category": "m.category_id = :i OR m.substrate_id IN (SELECT id FROM material_substrates WHERE category_id = :i)",
    "substrate": "m.substrate_id = :i",
}
NAME_MAX = 60


def _clean(name) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("Enter a name.")
    if len(name) > NAME_MAX:
        raise ValueError(f"That name is too long ({NAME_MAX} characters at most).")
    return name


def used_by(kind: str, entry_id: int) -> list[str]:
    """The names of the materials filed under a level, category or substrate (inactive ones too)."""
    return db.df_fresh(f"SELECT m.name FROM raw_materials m WHERE {_USES[kind]} ORDER BY m.name", i=int(entry_id))["name"].tolist()


@permissions.guard("setup.materials")
def add_entry(kind: str, name: str, parent_id: int | None = None, by: int | None = None) -> int:
    """Add a level, a category under a level, or a substrate under a category. ValueError for an empty or taken name, or a parent that is gone."""
    name, table = _clean(name), _TABLES[kind]
    try:
        with db.get_engine().begin() as conn:
            if kind == "level":
                new = conn.execute(text("INSERT INTO material_types (name, position) VALUES (:n, "
                                        "(SELECT COALESCE(MAX(position), 0) + 1 FROM material_types)) RETURNING id"), {"n": name}).scalar()
            else:
                column, parent_table = _PARENT[kind]
                if parent_id is None or not conn.execute(text(f"SELECT 1 FROM {parent_table} WHERE id = :p FOR SHARE"), {"p": int(parent_id)}).first():
                    raise ValueError("What it goes under is no longer there.")
                new = conn.execute(text(f"INSERT INTO {table} ({column}, name) VALUES (:p, :n) RETURNING id"), {"p": int(parent_id), "n": name}).scalar()
            audit.record("material_list.add", "material_list", new, {"kind": kind, "name": name}, conn=conn)
    except exc.IntegrityError:
        raise ValueError(f"There is already a {kind} called {name} here.") from None
    return new


@permissions.guard("setup.materials")
def rename_entry(kind: str, entry_id: int, name: str, by: int | None = None) -> None:
    """Give an entry another name. Materials stay filed under it. ValueError for an empty or taken name, or an entry that is gone."""
    name, table = _clean(name), _TABLES[kind]
    try:
        with db.get_engine().begin() as conn:
            old = conn.execute(text(f"SELECT name FROM {table} WHERE id = :i FOR UPDATE"), {"i": int(entry_id)}).scalar()
            if old is None:
                raise ValueError(f"That {kind} is no longer there.")
            if old == name:
                return
            conn.execute(text(f"UPDATE {table} SET name = :n WHERE id = :i"), {"n": name, "i": int(entry_id)})
            audit.record("material_list.edit", "material_list", entry_id, {"kind": kind, "name": name, "was": old}, conn=conn)
    except exc.IntegrityError:
        raise ValueError(f"There is already a {kind} called {name} here.") from None


@permissions.guard("setup.materials")
def delete_entry(kind: str, entry_id: int, by: int | None = None) -> None:
    """Delete an entry and what is under it. ValueError (nothing deleted) when a material is filed under any of it, or it is the only level."""
    table, i = _TABLES[kind], {"i": int(entry_id)}
    with db.get_engine().begin() as conn:
        levels = conn.execute(text("SELECT id FROM material_types ORDER BY id FOR UPDATE")).all() if kind == "level" else []
        name = conn.execute(text(f"SELECT name FROM {table} WHERE id = :i FOR UPDATE"), i).scalar()
        if name is None:
            raise ValueError(f"That {kind} is no longer there.")
        # hold what is under it too, so no material can be filed there between the check and the delete
        if kind == "level":
            conn.execute(text("SELECT id FROM material_categories WHERE type_id = :i FOR UPDATE"), i)
            conn.execute(text("SELECT s.id FROM material_substrates s JOIN material_categories c ON c.id = s.category_id WHERE c.type_id = :i FOR UPDATE OF s"), i)
        elif kind == "category":
            conn.execute(text("SELECT id FROM material_substrates WHERE category_id = :i FOR UPDATE"), i)
        used = [r[0] for r in conn.execute(text(f"SELECT m.name FROM raw_materials m WHERE {_USES[kind]} ORDER BY m.name"), i)]
        if used:
            raise ValueError(f"{name} is used by {len(used)} material{'s' if len(used) != 1 else ''}: {', '.join(used[:8])}{'...' if len(used) > 8 else ''}.")
        if kind == "level" and len(levels) <= 1:
            raise ValueError("There has to be at least one level.")
        conn.execute(text(f"DELETE FROM {table} WHERE id = :i"), i)
        audit.record("material_list.delete", "material_list", entry_id, {"kind": kind, "name": name}, conn=conn)
