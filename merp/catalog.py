"""Material levels, categories and substrates. Each level is normally made from the one before it:
raw material -> part -> sub-assembly -> assembly. The lists live in the database so more can be added."""
from . import util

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






