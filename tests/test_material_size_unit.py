"""A material's size (thickness, length, width) is typed in millimeters or in inches, as chosen on the material."""
import pytest

from merp import catalog, db, services
from tests import factories as f
from tests.test_material_rules import _catalog
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")


def test_a_size_is_shown_with_its_unit_and_a_material_without_a_unit_is_in_millimeters():
    assert catalog.dims({"thickness": 3, "width": 1220, "length": 2440}) == "3 x 1220 x 2440 mm"                  # (old rows and callers: millimeters)
    assert catalog.dims({"thickness": 3, "width": 1220, "length": 2440, "size_unit": "mm"}) == "3 x 1220 x 2440 mm"
    assert catalog.dims({"thickness": 0.125, "width": 48, "length": 96, "size_unit": "in"}) == "0.125 x 48 x 96 in"
    assert catalog.dims({"thickness": None, "width": None, "length": None, "size_unit": "in"}) == ""                # no size: nothing to show, whatever the unit
    assert catalog.dims({"thickness": float("nan"), "width": 48, "length": None, "size_unit": "in"}) == "48 in"


def test_a_material_is_made_in_millimeters_or_inches_and_keeps_four_decimals():
    mm = services.create_material("Plate mm", "sheet", 0, 0, None, None, None, 3, 2440, 1220)
    inch = services.create_material("Plate in", "sheet", 0, 0, None, None, None, 0.0625, 96, 48, size_unit="in")
    got = db.df_fresh("SELECT id, thickness, length, width, size_unit FROM raw_materials ORDER BY id").set_index("id")
    assert got.loc[mm, "size_unit"] == "mm" and float(got.loc[mm, "thickness"]) == 3.0
    assert got.loc[inch, "size_unit"] == "in" and float(got.loc[inch, "thickness"]) == 0.0625                    # 1/16 in is not rounded to 0.063
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'material.add' AND detail->>'size_unit' = 'in'") == 1


def test_any_other_unit_is_refused_by_the_app_and_by_the_database():
    with pytest.raises(ValueError, match="millimeters"):
        services.create_material("Bad", "sheet", 0, 0, None, None, None, 1, 1, 1, size_unit="cm")
    m = f.material("Steel")
    with pytest.raises(Exception):
        db.run("UPDATE raw_materials SET size_unit = 'cm' WHERE id = :i", i=m)
    assert db.scalar("SELECT size_unit FROM raw_materials WHERE id = :i", i=m) == "mm"


def test_a_lot_of_an_inch_material_prints_its_size_in_inches():
    m = services.create_material("Alu sheet", "sheet", 0, 0, None, None, None, 0.125, 96, 48, size_unit="in")
    lot = services.receive_lot(m, 10)
    info = services.lot_info(code=lot["code"])
    assert info["size_unit"] == "in" and catalog.dims(info) == "0.125 x 48 x 96 in"


def test_the_material_page_changes_the_labels_with_the_unit_and_saves_inches():
    _catalog()
    m = f.material("Alu sheet")
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Materials").run()
    at.session_state["su_mat_forced"] = m
    at.session_state["su_mat_mode"] = None
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.radio(key=f"edit_mat_size_unit_{m}").value == "mm"
    assert [n.label for n in at.number_input if (n.key or "").startswith("dim_")] == ["Thickness (mm)", "Length (mm)", "Width (mm)"]
    at.radio(key=f"edit_mat_size_unit_{m}").set_value("in").run()
    assert not at.exception, [e.value for e in at.exception]
    assert [n.label for n in at.number_input if (n.key or "").startswith("dim_")] == ["Thickness (in)", "Length (in)", "Width (in)"]      # the boxes follow the choice at once
    at.number_input(key=f"dim_thickness_{m}").set_value(0.125)
    at.number_input(key=f"dim_length_{m}").set_value(96.0)
    at.number_input(key=f"dim_width_{m}").set_value(48.0)
    next(b for b in at.button if b.label == "Save changes").click().run()
    assert not at.exception, [e.value for e in at.exception]
    row = db.df_fresh("SELECT size_unit, thickness, length, width FROM raw_materials WHERE id = :i", i=m).iloc[0]
    assert row["size_unit"] == "in" and (float(row["thickness"]), float(row["length"]), float(row["width"])) == (0.125, 96.0, 48.0)
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'material.edit' AND detail->'after'->>'size_unit' = 'in'") == 1
    assert catalog.dims(row) == "0.125 x 48 x 96 in"
