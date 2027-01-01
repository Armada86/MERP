"""Levels, categories and substrates (Setups > Materials): add, rename, delete, and that the starting entries do not come back."""
from pathlib import Path

import pytest

from merp import catalog, db, services
from tests import factories as f
from tests.conftest import needs_db

pytestmark = needs_db

SCHEMA = Path(__file__).parent.parent / "merp" / "schema.sql"


def _run_schema():
    """What every start of the app does."""
    with db.get_engine().begin() as conn:
        conn.exec_driver_sql(SCHEMA.read_text())


def _names(table):
    return db.df_fresh(f"SELECT name FROM {table} ORDER BY id")["name"].tolist()


def _tree():
    level = catalog.add_entry("level", "Raw material")
    sheet = catalog.add_entry("category", "Sheet", level)
    steel = catalog.add_entry("substrate", "Steel", sheet)
    return level, sheet, steel


def _material(name, level, category, substrate):
    return services.create_material(name, "pcs", 0, 0, level, category, substrate, None, None, None)


def test_a_new_database_gets_the_starting_entries(clean):
    _run_schema()
    assert _names("material_types") == ["Raw material", "Part", "Sub-assembly", "Assembly"]
    assert _names("material_categories") == ["Sheet"]
    assert "Steel" in _names("material_substrates")


def test_what_was_renamed_or_deleted_does_not_come_back_when_the_app_starts_again(clean):
    _run_schema()
    ids = {n: int(db.scalar("SELECT id FROM material_substrates WHERE name = :n", n=n)) for n in ("Bronze", "Brass")}
    catalog.delete_entry("substrate", ids["Bronze"])
    catalog.rename_entry("substrate", ids["Brass"], "Brass C260")
    catalog.rename_entry("level", int(db.scalar("SELECT id FROM material_types WHERE name = 'Part'")), "Component")
    before = [_names(t) for t in ("material_types", "material_categories", "material_substrates")]
    _run_schema()
    assert [_names(t) for t in ("material_types", "material_categories", "material_substrates")] == before
    assert "Bronze" not in before[2] and "Brass" not in before[2] and "Part" not in before[0]


def test_add_and_rename_clean_the_name_and_refuse_an_empty_or_taken_one(clean):
    level, sheet, steel = _tree()
    other = catalog.add_entry("substrate", "  Brass   C260 ", sheet)
    assert _names("material_substrates") == ["Steel", "Brass C260"]
    for bad in ("", "   ", "x" * 61, "steel"):
        with pytest.raises(ValueError):
            catalog.add_entry("substrate", bad, sheet)
    with pytest.raises(ValueError, match="already"):
        catalog.rename_entry("substrate", other, "STEEL")
    catalog.rename_entry("substrate", other, "Brass")
    assert _names("material_substrates") == ["Steel", "Brass"]
    with pytest.raises(ValueError, match="no longer"):
        catalog.add_entry("category", "Tube", 999999)


def test_an_entry_in_use_cannot_be_deleted_and_the_materials_are_named(clean):
    level, sheet, steel = _tree()
    _material("Plate 10", level, sheet, steel)
    for kind, entry in (("substrate", steel), ("category", sheet), ("level", level)):
        assert catalog.used_by(kind, entry) == ["Plate 10"]
        with pytest.raises(ValueError, match="Plate 10"):
            catalog.delete_entry(kind, entry)
    assert _names("material_substrates") == ["Steel"] and _names("material_categories") == ["Sheet"]


def test_deleting_an_unused_entry_takes_what_is_under_it_but_one_level_always_stays(clean):
    level, sheet, steel = _tree()
    with pytest.raises(ValueError, match="at least one level"):
        catalog.delete_entry("level", level)
    catalog.add_entry("level", "Part")
    catalog.delete_entry("level", level)
    assert _names("material_types") == ["Part"] and _names("material_categories") == [] and _names("material_substrates") == []
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action LIKE 'material_list.%'") == 5
    with pytest.raises(ValueError, match="no longer"):
        catalog.delete_entry("level", level)


def test_only_an_administrator_may_change_the_lists(clean):
    level, sheet, steel = _tree()
    boss = f.employee("sue", "supervisor", dept=None, shop_floor=False)
    for call in (lambda: catalog.add_entry("level", "Part", by=boss), lambda: catalog.rename_entry("level", level, "X", by=boss),
                 lambda: catalog.delete_entry("substrate", steel, by=boss)):
        with pytest.raises(PermissionError):
            call()
    assert _names("material_types") == ["Raw material"] and _names("material_substrates") == ["Steel"]
