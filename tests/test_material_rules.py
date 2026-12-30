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


def test_a_material_page_lists_its_rules_and_adds_one_and_the_list_shows_rules_in_no_material():
    generate.add_rule("5052 aluminum", '3/4"', "J")
    generate.add_rule("A36 steel", '1/8"', "L")                                                   # a material nobody defined yet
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
    assert any(h.value == "Cutting rules" for h in at.subheader)
    assert any('3/4"' in m.value and "J - Water jet" in m.value for m in at.markdown)
    assert not any("A36 steel" in m.value for m in at.markdown)                                   # another material's rule is not here
    at.selectbox(key=f"rule_thk_{alu}").set_value('1/8"')
    at.selectbox(key=f"rule_step_{alu}").set_value("L")
    next(b for b in at.button if b.label == "Add rule").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert sorted(generate.rules_of("5052 aluminum")["step"]) == ["J", "L"]
    at.button(key=f"rule-del-{int(generate.rules_of('5052 aluminum').iloc[0]['id'])}").click().run()
    assert len(generate.rules_of("5052 aluminum")) == 1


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
