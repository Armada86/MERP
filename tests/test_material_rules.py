"""Cutting rules are inside the materials (Setups > Materials): a rule belongs to the material with the same name as the part's material."""
import pytest

from merp import db, generate
from tests import factories as f
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")


def test_the_rules_of_a_material_are_those_with_its_name_and_the_others_are_listed_apart():
    f.department("Laser")
    generate.add_rule("5052 aluminum", '3/4"', "J")
    generate.add_rule("A36 steel", '1/8"', "L")
    generate.add_rule(None, '1/2"', "L")                                                          # a thickness alone: in no material
    inside = generate.rules_of(" 5052  Aluminum ")
    assert list(inside["step"]) == ["J"] and list(inside["thickness"]) == ['3/4"']
    assert generate.rules_of("Brass").empty and generate.rules_of(None).empty
    outside = generate.rules_outside(["5052 aluminum"])
    assert sorted(outside["step"]) == ["L", "L"] and set(outside["material"].fillna("")) == {"A36 steel", ""}
    assert generate.rules_outside(["5052 aluminum", "a36 STEEL"]).shape[0] == 1                  # now only the thickness-only one


def test_renaming_a_material_moves_its_rules_and_the_generator_keeps_finding_them():
    generate.add_rule("5052 aluminum", '3/4"', "J")
    generate.add_rule("A36 steel", '1/8"', "L")
    assert generate.rename_material("5052 aluminum", "5052 alu") == 1
    assert generate.rename_material("5052 alu", "5052 alu") == 0
    assert generate.rename_material("Brass", "Bronze") == 0
    r = generate.rules_df()
    assert generate.rule_step("5052 alu", '3/4"', r) == "J" and generate.rule_step("5052 aluminum", '3/4"', r) is None
    assert sorted(r["material"]) == ["5052 alu", "A36 steel"]
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'step_rule.rename'") == 1


def test_the_materials_of_the_catalog_are_offered_as_the_material_of_a_part():
    f.material("Brass plate")
    assert "Brass plate" in generate.options()[0]


def _catalog():
    """(The test database starts with an empty catalog: the page that edits a material needs at least one level.)"""
    db.run("INSERT INTO material_types (name, position) VALUES ('Raw material', 1)")


def test_a_material_has_one_cutting_step_that_is_set_changed_and_removed_with_no_thickness():
    f.department("Laser")
    assert generate.material_rule("5052 aluminum") is None
    generate.set_material_rule("5052 aluminum", "J")
    r = generate.material_rule(" 5052  Aluminum ")
    assert r["step"] == "J" and not generate.util_nn(r["thickness"])
    generate.set_material_rule("5052 ALUMINUM", "L")                                              # the same material: the step is replaced, not a second rule
    assert len(generate.rules_df()) == 1 and generate.material_rule("5052 aluminum")["step"] == "L"
    generate.set_material_rule("5052 aluminum", "L")                                              # nothing changed: nothing recorded
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'step_rule.set'") == 2
    with pytest.raises(ValueError, match="no active step"):
        generate.set_material_rule("5052 aluminum", "Z")
    with pytest.raises(ValueError, match="no name"):
        generate.set_material_rule("  ", "L")
    generate.add_rule("5052 aluminum", '3/4"', "J")                                               # an older rule with a thickness is not "the" rule of the material
    assert generate.material_rule("5052 aluminum")["step"] == "L"
    assert generate.rule_step("5052 aluminum", '3/4"', generate.rules_df()) == "J"                # ... and still wins for its thickness
    assert generate.rule_step("5052 aluminum", '1/8"', generate.rules_df()) == "L"                # the material's own rule fits every other thickness
    generate.delete_rule(int(generate.material_rule("5052 aluminum")["id"]))
    assert generate.material_rule("5052 aluminum") is None


def test_a_material_page_has_only_the_step_to_choose_and_the_list_shows_rules_in_no_material():
    generate.add_rule("A36 steel", '1/8"', "L")                                                   # a material nobody defined yet
    generate.add_rule("5052 aluminum", '3/4"', "J")                                               # an older rule with a thickness
    _catalog()
    alu = f.material("5052 aluminum")
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Materials").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Cutting rules that are in no material yet (1)" in e.label for e in at.expander)
    assert any('A36 steel · 1/8"' in m.value for m in at.markdown)
    at.session_state["su_mat_forced"] = alu
    at.session_state["su_mat_mode"] = None
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(h.value == "Cutting rule" for h in at.subheader)
    assert not any(k.key == f"rule_thk_{alu}" for k in at.selectbox)                              # no thickness box: it is part of the material
    assert any('3/4"' in m.value and "J - Water jet" in m.value for m in at.markdown)             # the older rule is listed
    assert not any("A36 steel" in m.value for m in at.markdown)                                   # another material's rule is not here
    at.selectbox(key=f"rule_step_{alu}").set_value("L")
    next(b for b in at.button if b.label == "Save rule").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert generate.material_rule("5052 aluminum")["step"] == "L"
    at.button(key=f"rule-del-{int(generate.material_rule('5052 aluminum')['id'])}").click().run()
    assert generate.material_rule("5052 aluminum") is None and len(generate.rules_of("5052 aluminum")) == 1


def test_saving_a_renamed_material_on_its_page_moves_its_rules():
    generate.add_rule("5052 aluminum", '3/4"', "J")
    _catalog()
    alu = f.material("5052 aluminum")
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Materials")
    at.session_state["su_mat_forced"] = alu
    at.session_state["su_mat_mode"] = None
    at.run()
    next(t for t in at.text_input if t.label == "Name").set_value("5052 H32 aluminum")
    next(b for b in at.button if b.label == "Save changes").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert list(generate.rules_of("5052 H32 aluminum")["step"]) == ["J"] and generate.rules_of("5052 aluminum").empty


def test_a_material_with_no_rule_at_all_still_opens_and_its_lists_are_empty_frames_with_their_columns():
    assert list(generate.rules_of("Brass").columns) == list(generate.rules_df().columns) and generate.rules_of("Brass").empty
    assert list(generate.rules_outside(["Brass"]).columns) == list(generate.rules_df().columns)
    _catalog()
    brass = f.material("Brass")
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Materials")
    at.session_state["su_mat_forced"] = brass
    at.session_state["su_mat_mode"] = None
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.selectbox(key=f"rule_step_{brass}").value is None
    next(b for b in at.button if b.label == "Save rule").click().run()
    assert any("Choose a step" in e.value for e in at.error) and generate.material_rule("Brass") is None
