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


# ---------------------------------------------------------------- the station of a generated task
def _laser_shop(stations=2):
    """The Laser shop (step L) with `stations` laser stations s1.. and the Water jet department (step J) with one station s9, as Setups > Assignment would make them."""
    from tests.test_shop_layout import _save, _shape
    d = _depts()
    shapes = [_shape(i, f"LASER {i}", d["L"], x=100.0 * i) for i in range(1, stations + 1)] + [_shape(9, "WATER JET", d["J"], x=900.0)]
    _save(shapes)
    steps.set_station_steps("s9", ["J"])
    for i in range(1, stations + 1):
        steps.set_station_steps(f"s{i}", ["L"])
    return d


def _laser_parts(n=3):
    """n parts of different materials, each going through the laser only: n laser tasks, in the order of their material names."""
    job, sc = _scope()
    ids = []
    for i, mat in enumerate(("Aluminum", "Brass", "Copper", "Dural")[:n]):
        p = f.item(sc, f"P00{i + 1}", 2)
        _mat(p, mat, '1/8"')
        steps.set_route(p, ["L"])
        ids.append(p)
    return job, sc, ids


def _stations_of(plan_):
    return [t["station_id"] for t in plan_["tasks"]]


def test_a_step_done_at_one_station_puts_its_task_there_and_a_step_at_no_station_leaves_any_station():
    d = _laser_shop(stations=1)
    job, sc = _scope()
    p = f.item(sc, "P001", 4)
    _mat(p, "5052 aluminum", '3/4"')
    generate.add_rule("5052 aluminum", '3/4"', "J")
    q = f.item(sc, "P002", 4)
    _mat(q, "Brass", '1/8"')
    steps.set_route(q, ["F"])                                                           # finishing is at no station
    got = {t["step"]: (t["station_id"], t["station"]) for t in generate.plan(sc)["tasks"]}
    assert got == {"J": ("s9", "WATER JET"), "F": (None, None)}
    ids = generate.create(sc)
    assert {r.step: generate.util_nn(r.station_id) for r in db.df_fresh("SELECT step, station_id FROM tasks WHERE id = ANY(:i)", i=ids).itertuples()} == {"J": "s9", "F": None}
    assert d


def test_of_several_stations_a_free_one_is_taken_then_the_one_with_the_least_work_and_the_tasks_made_together_spread():
    d = _laser_shop(stations=2)
    job, sc, _ = _laser_parts(3)
    busy = f.task(job, d["L"], "Old job")                                              # an open task already at s1
    db.run("UPDATE tasks SET station_id = 's1', status = 'in_progress', step = 'L' WHERE id = :t", t=busy)
    assert _stations_of(generate.plan(sc)) == ["s2", "s1", "s2"]                          # s2 is free; then both have one (the first of the plan); then s2 again
    ids = generate.create(sc)
    assert [r.station_id for r in db.df_fresh("SELECT station_id FROM tasks WHERE id = ANY(:i) ORDER BY id", i=ids).itertuples()] == ["s2", "s1", "s2"]


def test_the_least_work_is_the_fewest_open_tasks_then_the_fewest_hours_and_a_completed_task_is_no_work():
    d = _laser_shop(stations=2)
    job, sc, _ = _laser_parts(1)
    for sid, hours, status in (("s1", 8, "pending"), ("s1", 1, "pending"), ("s2", 30, "pending"), ("s2", 0, "completed"), ("s2", 0, "completed")):
        t = f.task(job, d["L"], f"x{sid}{hours}")
        db.run("UPDATE tasks SET station_id = :s, estimated_hours = :h, status = :st WHERE id = :t", s=sid, h=hours, st=status, t=t)
    assert _stations_of(generate.plan(sc)) == ["s2"]                                      # s1: 2 open tasks, s2: 1 (the completed ones count for nothing)
    t = f.task(job, d["L"], "one more")
    db.run("UPDATE tasks SET station_id = 's2', estimated_hours = 1 WHERE id = :t", t=t)
    assert _stations_of(generate.plan(sc)) == ["s1"]                                      # 2 open tasks each: s1 has 9 hours, s2 has 31
    db.run("UPDATE tasks SET estimated_hours = 1 WHERE station_id = 's2' AND status = 'pending'")
    db.run("UPDATE tasks SET estimated_hours = 20 WHERE station_id = 's1' AND estimated_hours = 8")
    assert _stations_of(generate.plan(sc)) == ["s2"]                                      # 2 vs 2 open tasks, 2 hours vs 21 hours


def test_a_station_of_another_department_or_a_step_not_assigned_to_it_is_never_chosen():
    d = _laser_shop(stations=2)
    steps.set_station_steps("s2", [])                                                    # only s1 does the laser step now
    job, sc, _ = _laser_parts(2)
    assert _stations_of(generate.plan(sc)) == ["s1", "s1"]
    from tests.test_shop_layout import _save, _shape
    _save([_shape(1, "LASER 1", d["L"]), _shape(2, "LASER 2", d["L"], x=200.0), _shape(9, "WATER JET", d["J"], x=900.0)])
    assert generate.station_candidates("L", d["J"]) == [] and generate.station_candidates("L", None) == [] and generate.station_candidates(None, d["L"]) == []


def test_tasks_made_before_get_their_station_afterwards_and_only_the_open_ones_that_have_none():
    _laser_shop(stations=1)
    steps.set_station_steps("s1", [])                                                    # (made before the step was put at a station)
    job, sc, _ = _laser_parts(3)
    ids = generate.create(sc)
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=ids[0])              # one is done already
    assert generate.tasks_without_station(sc) == 0 and generate.assign_stations(sc) == 0
    steps.set_station_steps("s1", ["L"])
    assert generate.tasks_without_station(sc) == 2
    assert generate.assign_stations(sc) == 2 and generate.tasks_without_station(sc) == 0 and generate.assign_stations(sc) == 0
    got = {int(r.id): generate.util_nn(r.station_id) for r in db.df_fresh("SELECT id, station_id FROM tasks WHERE id = ANY(:i)", i=ids).itertuples()}
    assert got == {ids[0]: None, ids[1]: "s1", ids[2]: "s1"}
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'tasks.stations'") == 1


# ---------------------------------------------------------------- the operator of a generated task
def _people(dept, *names, shop_floor=True):
    """People who work in the department (Setups > Employees): their ids."""
    out = []
    for n in names:
        e = f.employee(n)
        steps.set_employee_departments(e, [dept])
        if not shop_floor:
            db.run("UPDATE employees SET shop_floor = FALSE WHERE id = :e", e=e)
        out.append(e)
    return out


def _operators_of(plan_):
    return [t["employee_id"] for t in plan_["tasks"]]


def test_a_task_goes_to_a_free_person_of_its_department_then_to_the_one_with_the_fewest_open_tasks_and_hours():
    d = _laser_shop(stations=1)
    ann, bob, cy = _people(d["L"], "ann", "bob", "cy")
    _people(d["J"], "dina")                                                              # (another department)
    _people(d["L"], "eve", shop_floor=False)                                              # (not on the shop floor)
    job, sc, _ = _laser_parts(4)
    old = f.task(job, d["L"], "Old job", assignees=[ann])                               # ann has an open task, bob and cy none
    assert _operators_of(generate.plan(sc)) == [bob, cy, ann, bob]                        # the free ones first (by name), then all have one: the first again
    db.run("UPDATE tasks SET estimated_hours = 5 WHERE id = :t", t=old)
    other = f.task(job, d["L"], "Other", assignees=[bob, cy])
    db.run("UPDATE tasks SET estimated_hours = 2 WHERE id = :t", t=other)
    assert _operators_of(generate.plan(sc))[0] == bob                                      # everyone has 1 open task or more: ann 1 (5 h), bob 1 (2 h), cy 1 (2 h): bob comes first of the two
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=other)
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=old)
    assert _operators_of(generate.plan(sc)) == [ann, bob, cy, ann]                        # nothing open: all free


def test_the_created_tasks_have_their_operator_and_a_department_with_nobody_leaves_the_task_without():
    d = _laser_shop(stations=1)
    ann, = _people(d["L"], "ann")
    job, sc = _scope()
    p, q = f.item(sc, "P001", 2), f.item(sc, "P002", 2)
    _mat(p, "Aluminum", '1/8"')
    _mat(q, "Brass", '1/8"')
    steps.set_route(p, ["L"])
    steps.set_route(q, ["J"])                                                            # the water jet department has nobody
    got = {t["step"]: t["employee"] for t in generate.plan(sc)["tasks"]}
    assert got == {"L": "Ann", "J": None}
    ids = generate.create(sc)
    rows = {r.step: r for r in db.df_fresh("SELECT t.step, (SELECT COUNT(*) FROM task_assignments a WHERE a.task_id = t.id) AS n, "
                                          "(SELECT MIN(employee_id) FROM task_assignments a WHERE a.task_id = t.id) AS e FROM tasks t WHERE t.id = ANY(:i)", i=ids).itertuples()}
    assert (int(rows["L"].n), int(rows["L"].e), int(rows["J"].n)) == (1, ann, 0)


def test_tasks_made_before_get_their_operator_afterwards_and_only_the_open_ones_that_have_nobody():
    d = _laser_shop(stations=1)
    job, sc, _ = _laser_parts(3)
    ids = generate.create(sc)                                                            # (nobody works in the department yet)
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=ids[0])
    assert generate.tasks_without_operator(sc) == 0 and generate.assign_operators(sc) == 0
    ann, bob = _people(d["L"], "ann", "bob")
    db.run("INSERT INTO task_assignments VALUES (:t, :e)", t=ids[2], e=ann)              # one of them has somebody already
    assert generate.tasks_without_operator(sc) == 1
    assert generate.assign_operators(sc) == 1 and generate.tasks_without_operator(sc) == 0 and generate.assign_operators(sc) == 0
    got = {int(r.task_id): int(r.employee_id) for r in db.df_fresh("SELECT task_id, employee_id FROM task_assignments WHERE task_id = ANY(:i)", i=ids).itertuples()}
    assert got == {ids[1]: bob, ids[2]: ann}                                              # bob was free, ann was not
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'tasks.operators'") == 1
