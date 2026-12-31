"""Setup health (Setups > Health): what stops the app from working by itself, in words for the person."""
import pytest

from merp import backup, db, generate, health, steps
from tests import factories as f
from tests.test_drawings import _sheet_material
from tests.test_pages import signed_in
from tests.test_shop_layout import _save, _shape

pytestmark = pytest.mark.usefixtures("clean")


def _by_key(issues=None) -> dict:
    return {i["key"]: i for i in (health.check() if issues is None else issues)}


def _all_steps_in_one_department():
    d = f.department("Shop")
    for r in steps.steps_df().itertuples():
        steps.set_department(r.letter, d)
    return d


def test_steps_with_no_department_block_work_and_the_issue_goes_when_they_have_one():
    got = _by_key()["step_no_department"]
    assert got["severity"] == "blocks" and got["area"] == "Steps" and "L · Laser" in got["items"]
    _all_steps_in_one_department()
    assert "step_no_department" not in _by_key()
    db.run("UPDATE process_steps SET active = FALSE, department_id = NULL WHERE letter = 'B'")            # a switched-off step is not asked for
    assert "step_no_department" not in _by_key()


def test_a_missing_or_switched_off_role_is_told_for_each_of_rolling_press_brake_and_assembly():
    _all_steps_in_one_department()
    assert not [k for k in _by_key() if k.startswith("role_")]
    steps.set_role("C", None)
    db.run("UPDATE process_steps SET active = FALSE WHERE letter = 'K'")
    steps.set_role("N", None)
    got = _by_key()
    assert got["role_roll_none"]["items"] == [] and "no rolling step" in got["role_roll_none"]["why"]
    assert got["role_brake_off"]["items"] == ["K"] and got["role_brake_off"]["severity"] == "check"
    assert "role_assembly_none" in got and "no route and no fitting task" in got["role_assembly_none"]["why"]


def test_a_cutting_rule_on_a_switched_off_step_blocks_routes():
    _all_steps_in_one_department()
    generate.add_rule("5052 aluminum", '3/4"', "J")
    assert "rule_step_off" not in _by_key()
    db.run("UPDATE process_steps SET active = FALSE WHERE letter = 'J'")
    got = _by_key()["rule_step_off"]
    assert got["severity"] == "blocks" and got["items"] == ['5052 aluminum 3/4" → J']


def test_materials_that_cannot_be_matched_or_have_no_cutting_rule_or_disagree_are_listed():
    _all_steps_in_one_department()
    _sheet_material("316SS ok", "316 Stainless Steel", 3.175, step="L")
    _sheet_material("316SS twin", "316 Stainless Steel", 0.125, "in", step="J")                          # the same sheet, another step
    _sheet_material("5052 no rule", "5052 Aluminum", 19.05)
    f.material("Steel plate")                                                                           # (no substrate, no thickness: not a sheet for drawings)
    mid = f.material("Half set")
    db.run("UPDATE raw_materials SET thickness = 2 WHERE id = :i", i=mid)
    got = _by_key()
    assert got["material_no_rule"]["items"] == ["5052 no rule"]
    assert got["material_incomplete"]["items"] == ["Half set (no substrate)"]
    assert len(got["material_conflict"]["items"]) == 1 and "316SS ok → L" in got["material_conflict"]["items"][0] and "316SS twin → J" in got["material_conflict"]["items"][0]
    generate.set_material_rule("316SS twin", "L")
    generate.set_material_rule("5052 no rule", "J")
    got = _by_key()
    assert "material_conflict" not in got and "material_no_rule" not in got


def test_loose_rules_and_stock_that_does_not_match_its_history_are_told():
    _all_steps_in_one_department()
    generate.add_rule("A36 steel", '1/8"', "L")
    assert _by_key()["rule_loose"]["items"] == ['A36 steel 1/8" → L']
    f.material("A36 steel")
    assert "rule_loose" not in _by_key()
    mid = f.material("Brass plate", stock=5)
    db.run("UPDATE raw_materials SET stock_qty = 9 WHERE id = :i", i=mid)
    assert _by_key()["stock_mismatch"]["items"] == ["Brass plate (stock 9, history 5)"]


def test_a_department_with_steps_but_nobody_and_a_shop_floor_person_with_no_department_are_listed():
    d = _all_steps_in_one_department()
    got = _by_key()
    assert got["dept_no_people"]["items"][0].startswith("Shop (steps ")
    e = f.employee("ann")
    got = _by_key()
    assert got["person_no_department"]["items"] == ["Ann"]
    steps.set_employee_departments(e, [d])
    got = _by_key()
    assert "dept_no_people" not in got and "person_no_department" not in got
    office = f.employee("boss", "admin", shop_floor=False)
    assert office and "person_no_department" not in _by_key()                                         # (office accounts do not work on the floor)


def test_stations_and_steps_are_told_only_when_they_do_not_fit_together():
    d = _all_steps_in_one_department()
    assert _by_key()["no_stations"]["severity"] == "info"                                              # no shape is a station of a department yet
    _save([_shape(1, "LASER 1", d), _shape(2, "SPARE", d, x=200.0)])
    steps.set_station_steps("s1", ["L"])
    got = _by_key()
    assert "no_stations" not in got
    assert got["station_no_steps"]["items"] == ["SPARE (Shop)"]
    assert "L · Laser (Shop)" not in got["step_no_station"]["items"] and "J · Water jet (Shop)" in got["step_no_station"]["items"]
    steps.set_station_steps("s2", [r.letter for r in steps.steps_df().itertuples() if r.letter != "L"])
    got = _by_key()
    assert "station_no_steps" not in got and "step_no_station" not in got


def test_open_tasks_that_could_have_a_station_or_an_operator_are_counted_and_done_ones_are_not():
    d = _all_steps_in_one_department()
    _save([_shape(1, "LASER 1", d)])
    steps.set_station_steps("s1", ["L"])
    steps.set_employee_departments(f.employee("ann"), [d])
    job = f.job()
    t1, t2, t3 = (f.task(job, d, n) for n in ("a", "b", "c"))
    db.run("UPDATE tasks SET step = 'L' WHERE id = ANY(:i)", i=[t1, t2, t3])
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :i", i=t3)
    f.task(job, d, "no step", assignees=[])
    got = _by_key()
    assert got["tasks_no_station"]["items"] == ["2 tasks"] and got["tasks_no_operator"]["items"] == ["3 tasks"]
    assert got["tasks_no_station"]["area"] is None


def test_a_shop_with_everything_set_up_has_no_issue_and_one_failing_check_does_not_hide_the_others(monkeypatch):
    d = _all_steps_in_one_department()
    steps.set_employee_departments(f.employee("ann"), [d])
    _save([_shape(1, "BENCH", d)])
    steps.set_station_steps("s1", [r.letter for r in steps.steps_df().itertuples()])
    assert [i["key"] for i in health.check()] == ["backup_old"]                                        # (the one thing left: nobody has made a backup yet)
    backup.record_download({"tables": {"jobs": {"rows": 1}}}, 10)
    assert health.check() == []
    assert health.counts([]) == {"blocks": 0, "check": 0, "info": 0}

    def broken():
        raise RuntimeError("boom")
    monkeypatch.setattr(health, "CHECKS", [broken, health.steps_without_department])
    db.run("UPDATE process_steps SET department_id = NULL WHERE letter = 'L'")
    got = health.check()
    assert [i["severity"] for i in got] == ["blocks", "check"] and got[1]["title"] == "A check could not run" and "broken" in got[1]["why"]


def test_a_backup_older_than_thirty_days_or_none_is_a_check_and_a_fresh_one_is_not():
    got = _by_key()["backup_old"]
    assert got["severity"] == "check" and got["area"] == "Backup" and got["items"] == ["No backup has been made in the app yet"]
    backup.record_download({"tables": {"jobs": {"rows": 1}}}, 10)
    assert "backup_old" not in _by_key()
    db.run("UPDATE audit_log SET at = now() - interval '45 days' WHERE action = 'backup.download'")
    got = _by_key()["backup_old"]
    assert got["items"][0].startswith("Last backup: ") and "45 days ago" in got["items"][0]


def test_issues_come_most_serious_first_with_their_counts():
    got = health.check()
    sev = [i["severity"] for i in got]
    assert sev == sorted(sev, key=health.ORDER.get) and sev[0] == "blocks"
    assert sum(health.counts(got).values()) == len(got)


def test_the_health_area_opens_for_an_admin_shows_the_counts_and_its_button_goes_to_the_section():
    admin = f.employee("ada", "admin")
    at = signed_in("views/setups.py", admin)
    at.session_state["setups_area"] = "Health"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert [m.label for m in at.metric] == ["Block work", "To check", "Good to know"]
    assert int(at.metric[0].value) >= 1
    at.button(key="health-step_no_department").click().run()
    assert not at.exception and at.session_state["setups_area"] == "Steps"
    ok = signed_in("views/setups.py", admin)
    _all_steps_in_one_department()
    dept = db.scalar("SELECT id FROM departments LIMIT 1")
    steps.set_employee_departments(admin, [dept])
    _save([_shape(1, "BENCH", dept)])
    steps.set_station_steps("s1", [r.letter for r in steps.steps_df().itertuples()])
    backup.record_download({"tables": {"jobs": {"rows": 1}}}, 10)
    ok.session_state["setups_area"] = "Health"
    ok.run()
    assert not ok.exception and any("Everything the app needs is set up" in s.value for s in ok.success)
