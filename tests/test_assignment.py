"""Setups > Assignment: department -> its stations (shapes of the shop plan) -> the steps done at each station; and a step's letter can be changed."""
import pytest

from merp import db, items, steps
from tests import factories as f
from tests.test_pages import signed_in
from tests.test_shop_layout import _save, _shape

pytestmark = pytest.mark.usefixtures("clean")


def _shop():
    laser, plasma = f.department("Laser"), f.department("Plasma")
    _save([_shape(1, "LASER 1", laser), _shape(2, "LASER 2", laser, x=200.0), _shape(3, "PLASMA", plasma), _shape(4, "STOCK", None)])
    return laser, plasma


def test_steps_put_at_a_station_become_steps_of_its_department_and_can_sit_at_several_stations():
    laser, plasma = _shop()
    assert steps.set_station_steps("s1", ["L", "J"]) == ["L", "J"]
    assert steps.set_station_steps("s2", ["L"]) == ["L"]                                       # the same step at a second station of the same department
    assert steps.station_steps() == {"s1": ["J", "L"], "s2": ["L"]}
    got = steps.steps_df().set_index("letter")["department_id"]
    assert int(got["L"]) == laser and int(got["J"]) == laser
    steps.set_station_steps("s1", ["L"])                                                        # J taken off the station: the row goes, the department stays
    assert steps.station_steps() == {"s1": ["L"], "s2": ["L"]}
    assert int(steps.steps_df().set_index("letter")["department_id"]["J"]) == laser


def test_a_step_cannot_be_at_stations_of_two_departments_nor_at_a_station_with_no_department():
    laser, plasma = _shop()
    steps.set_station_steps("s1", ["L"])
    with pytest.raises(ValueError, match="already done at a station of the Laser department"):
        steps.set_station_steps("s3", ["L"])
    with pytest.raises(ValueError, match="no longer linked to a department"):
        steps.set_station_steps("s4", ["M"])
    with pytest.raises(ValueError, match="no longer linked"):
        steps.set_station_steps("nope", ["M"])
    assert steps.station_steps() == {"s1": ["L"]}                                              # nothing of the refused saves stayed


def test_an_unknown_or_switched_off_step_is_refused_but_a_switched_off_one_already_there_stays():
    _shop()
    with pytest.raises(ValueError, match="is not a step"):
        steps.set_station_steps("s1", ["Z"])
    steps.save_step("Q", "Quality check")
    steps.set_station_steps("s1", ["Q"])
    steps.save_step("Q", "Quality check", active=False)
    with pytest.raises(ValueError, match="switched off"):
        steps.set_station_steps("s2", ["Q"])
    assert steps.set_station_steps("s1", ["Q", "L"]) == ["Q", "L"]


def test_the_department_of_a_step_cannot_be_changed_away_from_the_stations_it_is_assigned_to():
    laser, plasma = _shop()
    steps.set_station_steps("s1", ["L"])
    with pytest.raises(ValueError, match="Setups > Assignment"):
        steps.set_department("L", plasma)
    with pytest.raises(ValueError, match="Setups > Assignment"):
        steps.set_department("L", None)
    steps.set_department("L", laser)                                                            # the same department is fine
    steps.set_department("B", plasma)                                                           # a step at no station: free
    _save([_shape(1, "LASER 1", None)])                                                         # the shape is unlinked in the plan: the assignment no longer counts
    assert steps.station_steps() == {}
    steps.set_department("L", plasma)


def test_a_station_removed_from_the_plan_is_ignored():
    _shop()
    steps.set_station_steps("s2", ["L"])
    _save([_shape(1, "LASER 1", f.department("Laser2"))])
    assert steps.station_steps() == {} and steps.station_ids("L") == []


def test_the_letter_of_a_step_can_be_changed_and_everything_follows():
    laser, plasma = _shop()
    job = f.job("24-003")
    sc = f.scope(job, "34", "Columns")
    p1 = f.item(sc, "P001", 4)
    steps.set_route(p1, ["L", "W"])
    t = f.task(job, laser, "Cut")
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=t)
    from merp import generate
    generate.add_rule("5052 aluminum", '3/4"', "L")
    steps.set_station_steps("s1", ["L"])
    assert steps.rename("l", "Y") == "Y"
    assert steps.routes([p1]) == {p1: ["Y", "W"]}
    assert db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "Y"
    assert generate.rules_df().iloc[0]["step"] == "Y"
    assert steps.station_steps() == {"s1": ["Y"]}
    assert "L" not in steps.steps_df(active_only=False)["letter"].tolist()
    assert db.scalar("SELECT name FROM process_steps WHERE letter = 'Y'") == "Laser"
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'step.letter'") == 1
    assert items.violations() == []


def test_a_new_letter_must_be_one_free_letter():
    with pytest.raises(ValueError, match="already a step"):
        steps.rename("L", "J")
    for bad in ("", "AB", "1", "\u00e9"):
        with pytest.raises(ValueError, match="one letter"):
            steps.rename("L", bad)
    assert steps.rename("L", "L") == "L"
    with pytest.raises(ValueError, match="no longer exists"):
        steps.rename("Z", "Q")


def test_every_reference_to_a_step_follows_a_new_letter_in_the_database():
    rows = db.df("""SELECT conrelid::regclass::text AS tbl, confupdtype FROM pg_constraint
                    WHERE contype = 'f' AND confrelid = 'process_steps'::regclass""")
    assert len(rows) >= 6 and set(rows["confupdtype"]) == {"c"}, rows


def test_the_assignment_page_shows_the_stations_and_saves_their_steps():
    laser, plasma = _shop()
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Assignment").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Laser · 2 stations" in e.label for e in at.expander) and any("Plasma · 1 station" in e.label for e in at.expander)
    box = next(m for m in at.multiselect if m.label == "LASER 1")
    assert box.options[:2] == ["J - Water jet", "L - Laser"]                                   # the letter, a dash and the full name
    box.set_value(["L - Laser"])
    next(b for b in at.button if b.label == "Save Laser").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.station_steps() == {"s1": ["L"]}
    other = next(m for m in at.multiselect if m.label == "PLASMA")
    assert "L - Laser" not in other.options                                                    # L is at a Laser station: not offered to another department
    assert "B - Beam cut (plasma)" in other.options


def test_a_step_page_lets_the_letter_be_changed():
    _shop()
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Steps")
    at.session_state["su_step_forced"] = ord("L")
    at.session_state["su_step_mode"] = None
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    box = next(t for t in at.text_input if t.label == "Letter")
    box.set_value("Y")
    next(b for b in at.button if b.label == "Save changes").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Y" in steps.steps_df(active_only=False)["letter"].tolist() and "L" not in steps.steps_df(active_only=False)["letter"].tolist()
