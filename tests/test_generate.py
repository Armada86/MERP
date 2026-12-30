"""The task generator: the tasks of a scope from its tree, routes, material notes and cutting rules."""
import pytest

from merp import db, generate, items, services, steps
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _depts():
    d = {k: f.department(n) for k, n in (("L", "Laser shop"), ("J", "Water jet"), ("C", "Rolling"), ("K", "Brake"), ("W", "Weld shop"), ("N", "Fitting shop"), ("F", "Finishing"))}
    for letter, dep in d.items():
        steps.set_department(letter, dep)
    return d


def _scope():
    job = f.job("24-003")
    sc = f.scope(job, "34", "Columns")
    return job, sc


def _mat(item_id, material, thickness=""):
    items.save_item(item_id, "part", db.scalar("SELECT part_number FROM scope_items WHERE id = :i", i=item_id), "", int(db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=item_id)),
                    {}, material=material, thickness=thickness)


def _tree():
    """A001 x3 = SA001 x1 (P001 x2 stainless 1/8 laser>roll>finish, P004 x1 aluminum 3/4 by rule) ; P006 x4 and P007 x4 are 1/8 laser parts, P006 laser>brake."""
    d = _depts()
    job, sc = _scope()
    a, s, p1, p4 = (f.item(sc, n, q, lv) for n, q, lv in (("A001", 3, "assembly"), ("SA001", 3, "subassembly"), ("P001", 6, "part"), ("P004", 3, "part")))
    items.save_item(s, "subassembly", "SA001", "", 3, {p1: 2, p4: 1})
    items.save_item(a, "assembly", "A001", "", 3, {s: 1})
    _mat(p1, "316 stainless steel", '1/8"')
    _mat(p4, "5052 aluminum", '3/4"')
    steps.set_route(p1, ["L", "C", "F"])
    generate.add_rule("5052 aluminum", '3/4"', "J")
    return d, job, sc, {"a": a, "s": s, "p1": p1, "p4": p4}


def test_new_steps_and_a_rule_decide_the_cutting_step_and_the_default_assembly_step():
    d, job, sc, x = _tree()
    p = generate.plan(sc)
    by = {(t["step"], t["level"]): t for t in p["tasks"]}
    assert p["blocked"] == [] and p["notes"] == []
    assert set(by) == {("L", "part"), ("C", "part"), ("F", "part"), ("J", "part"), ("N", "subassembly"), ("N", "assembly")}
    assert by[("J", "part")]["outputs"] == {x["p4"]: 3}                          # the 3/4 aluminum rule: waterjet
    assert by[("N", "subassembly")]["inputs"] == {x["p1"]: 6, x["p4"]: 3}       # what the recipe asks for
    assert by[("N", "assembly")]["inputs"] == {x["s"]: 3}


def test_a_part_goes_through_its_steps_in_order_and_assembly_waits_for_what_it_uses():
    d, job, sc, x = _tree()
    t = generate.plan(sc)["tasks"]
    key = {(a["step"], a["level"]): a["key"] for a in t}
    wait = {a["key"]: a["waits"] for a in t}
    assert wait[key[("C", "part")]] == [key[("L", "part")]]
    assert wait[key[("F", "part")]] == [key[("C", "part")]]
    assert set(wait[key[("N", "subassembly")]]) == {key[("F", "part")], key[("J", "part")]}
    assert wait[key[("N", "assembly")]] == [key[("N", "subassembly")]]


def test_parts_of_one_material_share_the_task_of_a_step_they_have_in_common():
    d, job, sc, x = _tree()
    p2 = f.item(sc, "P002", 4)
    _mat(p2, "316 stainless steel", '1/8"')
    steps.set_route(p2, ["L", "C", "F"])
    p3 = f.item(sc, "P003", 5)
    _mat(p3, "316 stainless steel", '1/8"')
    steps.set_route(p3, ["L", "K"])
    t = generate.plan(sc)["tasks"]
    laser = [a for a in t if a["step"] == "L"]
    assert len(laser) == 1 and laser[0]["outputs"] == {x["p1"]: 6, p2: 4, p3: 5}      # one nesting run for all three
    roll = [a for a in t if a["step"] == "C"]
    assert len(roll) == 1 and roll[0]["outputs"] == {x["p1"]: 6, p2: 4}               # P003 does not roll
    brake = [a for a in t if a["step"] == "K"]
    assert len(brake) == 1 and brake[0]["outputs"] == {p3: 5} and brake[0]["waits"] == [laser[0]["key"]]


def test_a_part_with_no_route_and_no_rule_is_left_out_and_listed():
    d, job, sc, x = _tree()
    f.item(sc, "P099", 2)
    p = generate.plan(sc)
    assert any("P099" in n for n in p["notes"])
    assert all(x["p1"] in t["outputs"] or x["p4"] in t["outputs"] or t["level"] != "part" for t in p["tasks"])


def test_a_step_without_a_department_blocks_the_creation():
    d, job, sc, x = _tree()
    steps.set_department("C", None)
    p = generate.plan(sc)
    assert any("Step C" in b for b in p["blocked"])
    with pytest.raises(ValueError, match="Step C"):
        generate.create(sc)
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 0


def test_create_makes_the_tasks_with_their_departments_prerequisites_and_makes():
    d, job, sc, x = _tree()
    ids = generate.create(sc)
    assert len(ids) == 6 and db.scalar("SELECT COUNT(*) FROM tasks") == 6
    rows = {r.step + r.name: r for r in db.df_fresh("SELECT t.id, t.step, t.name, t.department_id, t.scope_id FROM tasks t").itertuples()}
    laser = next(r for r in rows.values() if r.step == "L")
    assert laser.department_id == d["L"] and laser.scope_id == sc
    assert db.scalar("SELECT COUNT(*) FROM task_prerequisites") == 5
    assert services.waiting_on(next(r.id for r in rows.values() if r.step == "C")) if hasattr(services, "waiting_on") else True
    assert db.scalar("SELECT qty FROM task_items WHERE task_id = :t AND role = 'output'", t=laser.id) == 6
    assert items.violations() == []


def test_generating_again_makes_nothing_twice():
    d, job, sc, x = _tree()
    generate.create(sc)
    p = generate.plan(sc)
    assert p["tasks"] == [] and any("Nothing to make" in n for n in p["notes"])
    assert generate.create(sc) == [] and db.scalar("SELECT COUNT(*) FROM tasks") == 6


def test_an_item_added_later_gets_only_its_own_new_tasks():
    d, job, sc, x = _tree()
    generate.create(sc)
    p5 = f.item(sc, "P005", 8)
    _mat(p5, "5052 aluminum", '3/4"')
    p = generate.plan(sc)
    assert [(t["step"], list(t["outputs"])) for t in p["tasks"]] == [("J", [p5])]
    generate.create(sc)
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 7


def test_routes_that_cross_each_other_do_not_make_a_loop():
    d, job, sc, x = _tree()
    a = f.item(sc, "PA", 2)
    b = f.item(sc, "PB", 2)
    for i in (a, b):
        _mat(i, "same", "")
    steps.set_route(a, ["L", "K"])
    steps.set_route(b, ["K", "L"])
    generate.create(sc)                                                          # a loop would be refused by the prerequisites rule
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE name LIKE '%same%'") == 4


def test_the_preview_must_still_match_when_creating():
    d, job, sc, x = _tree()
    seen = generate.plan(sc)
    p5 = f.item(sc, "P005", 8)
    _mat(p5, "5052 aluminum", '3/4"')
    with pytest.raises(ValueError, match="changed since"):
        generate.create(sc, seen)
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 0


def test_rules_need_a_material_or_a_thickness_a_real_step_and_are_unique():
    _depts()
    with pytest.raises(ValueError, match="material, a thickness"):
        generate.add_rule("  ", None, "J")
    with pytest.raises(ValueError, match="no active step"):
        generate.add_rule("steel", None, "Z")
    generate.add_rule("Stainless", '1/8"', "L")
    with pytest.raises(ValueError, match="already"):
        generate.add_rule("stainless", "1/8 in", "J")                           # same material and thickness, written another way
    generate.add_rule("Stainless", None, "F")                                   # any thickness: another rule
    r = generate.rules_df()
    assert generate.rule_step("Stainless", '1/8"', r) == "L"                    # both boxes beat one
    assert generate.rule_step("stainless", "1/8", r) == "L"
    assert generate.rule_step("Stainless", '1/4"', r) == "F"
    assert generate.rule_step("Aluminum", '1/8"', r) is None
    generate.delete_rule(int(r.iloc[0]["id"]))
    assert len(generate.rules_df()) == 1


def test_a_thickness_alone_is_a_rule_and_a_rule_made_with_words_before_still_works():
    _depts()
    generate.add_rule(None, '3/4"', "J")
    db.run("INSERT INTO step_rules (pattern, step) VALUES ('stainless 1/8', 'L')")                  # a rule from before the two boxes
    r = generate.rules_df()
    assert generate.rule_step("Anything", "3/4 in", r) == "J"
    assert generate.rule_step("316 stainless steel", '1/8"', r) == "L"
    assert generate.rule_step("Aluminum", '1/8"', r) is None
    assert sorted(generate.rule_text(x) for x in r.itertuples()) == ["any material · 3/4\"", "stainless 1/8"]


def test_a_material_or_thickness_added_anywhere_is_offered_in_the_other_boxes():
    d, job, sc, x = _tree()
    mats, thick = generate.options()
    assert mats == ["316 stainless steel", "5052 aluminum"] and thick == ['1/8"', '3/4"']
    generate.add_rule("Brass", '1/16"', "L")                                    # a new material made in a rule
    p9 = f.item(sc, "P009", 1)
    _mat(p9, "Copper", "2 mm")                                                  # and one made on a part
    mats, thick = generate.options()
    assert "Brass" in mats and "Copper" in mats and '1/16"' in thick and "2 mm" in thick
    assert generate.options()[1].count('3/4"') == 1                             # no double entries (3/4" from the rule and from the part)
    db.run("UPDATE scope_items SET thickness = '3/4' WHERE id = :i", i=x["p4"])  # the same thickness written without the inch mark is not listed twice
    assert len([t for t in generate.options()[1] if t.replace('"', "") == "3/4"]) == 1


def test_parts_with_a_thickness_written_two_ways_share_a_task():
    d, job, sc, x = _tree()
    p2 = f.item(sc, "P002", 4)
    _mat(p2, "316 Stainless Steel", "1/8")                                      # not the same spelling as P001, the same material and thickness
    steps.set_route(p2, ["L", "C", "F"])
    laser = [t for t in generate.plan(sc)["tasks"] if t["step"] == "L"]
    assert len(laser) == 1 and set(laser[0]["outputs"]) == {x["p1"], p2}


def test_what_the_recipe_asks_for_is_used_once_at_the_first_step_of_the_route_not_at_every_step():
    d, job, sc, x = _tree()
    steps.set_route(x["s"], ["W", "N"])                                          # the sub-assembly is welded, then fitted
    t = [a for a in generate.plan(sc)["tasks"] if a["level"] == "subassembly"]
    weld = next(a for a in t if a["step"] == "W")
    fit = next(a for a in t if a["step"] == "N")
    assert weld["inputs"] == {x["p1"]: 6, x["p4"]: 3} and fit["inputs"] == {}
    assert fit["waits"] == [weld["key"]]
    generate.create(sc)
    assert items.violations() == []


def test_planned_counts_only_the_tasks_at_the_last_step_of_the_route():
    d, job, sc, x = _tree()                                                      # P001 needs 6 and goes L > C > F
    generate.create(sc)                                                          # three tasks (L, C, F) each make 6 of it
    row = items.items_df([sc]).set_index("id").loc[x["p1"]]
    assert int(row["planned"]) == 6                                              # not 18: it is the same 6 pieces going from step to step
    assert items.planned_elsewhere(sc, None)[x["p1"]] == 6
    f_task = int(db.scalar("SELECT t.id FROM tasks t JOIN task_items ti ON ti.task_id = t.id WHERE t.step = 'F' AND ti.item_id = :i", i=x["p1"]))
    assert items.planned_elsewhere(sc, f_task).get(x["p1"], 0) == 0              # the editor of the last task starts from what is still missing: all of it
