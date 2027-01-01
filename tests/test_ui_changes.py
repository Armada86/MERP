"""Editing the preview table of Generate tasks, the side menu's groups, Health and Backup apart from the Setups tabs, level / category / substrate
beside Add material with their own screen, and the tasks of a scope folded away on the job page."""
import datetime as dt
from pathlib import Path

import pytest

from merp import catalog, db, generate, services
from screens import item_dialogs
from tests import factories as f
from tests.test_generate import _tree
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")


def test_the_tasks_are_created_with_what_was_typed_in_the_preview():
    d, job, sc, x = _tree()
    ann = f.employee("Ann", dept=d["L"])
    p = generate.plan(sc)
    laser = next(t for t in p["tasks"] if t["step"] == "L")
    ids = generate.create(sc, p, {laser["key"]: {"name": "Cut the sheets", "description": "Use the new nozzle", "start_date": dt.date(2027, 2, 1),
                                                "due_date": dt.date(2027, 2, 3), "est_hours": 4.5, "employee_ids": [ann]}})
    got = db.df_fresh("SELECT * FROM tasks WHERE id = :i", i=ids[laser["key"]]).iloc[0]
    assert (got["name"], got["description"], float(got["estimated_hours"])) == ("Cut the sheets", "Use the new nozzle", 4.5)
    assert (got["start_date"], got["due_date"]) == (dt.date(2027, 2, 1), dt.date(2027, 2, 3))
    assert db.df_fresh("SELECT employee_id FROM task_assignments WHERE task_id = :i", i=ids[laser["key"]])["employee_id"].tolist() == [ann]
    # a task nobody edited keeps the plan's values
    other = next(t for t in p["tasks"] if t["step"] == "J")
    row = db.df_fresh("SELECT name, description, due_date FROM tasks WHERE id = :i", i=ids[other["key"]]).iloc[0]
    assert row["name"] == other["name"] and row["description"] == generate.default_description(other) and row["due_date"] is None


@pytest.mark.parametrize("typed, message", [({"name": "  "}, "enter a task name"),
                                            ({"start_date": dt.date(2027, 2, 3), "due_date": dt.date(2027, 2, 1)}, "before the start date"),
                                            ({"est_hours": -1}, "0 or more"), ({"station_id": "nowhere"}, "does not belong"),
                                            ({"employee_ids": [999999]}, "no longer an active")])
def test_a_wrong_entry_in_the_preview_creates_no_task_at_all(typed, message):
    d, job, sc, x = _tree()
    p = generate.plan(sc)
    last = p["tasks"][-1]
    with pytest.raises(ValueError, match=message):
        generate.create(sc, p, {last["key"]: typed})
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 0


def test_the_table_of_the_preview_is_read_back_with_the_edits():
    rows = [{"#": 1, "Task": "Laser", "Station": "Any station", "Operators": ["Ann (Laser)"], "Hours": None, "Start": None, "Due": None, "Instructions": "a"},
            {"#": 2, "Task": "Bend", "Station": "BRAKE", "Operators": [], "Hours": float("nan"), "Start": None, "Due": None, "Instructions": "b"}]
    edited = {0: {"Task": "Cut", "Station": "LASER", "Due": "2027-02-03", "Hours": 2}, 1: {"Operators": ["Bob (Brake)"]}}
    got = item_dialogs.table_details(rows, edited, {"s1": "LASER", "s2": "BRAKE"}, {7: "Ann (Laser)", 8: "Bob (Brake)"})
    assert got[0] == {"name": "Cut", "description": "a", "start_date": None, "due_date": dt.date(2027, 2, 3), "est_hours": 2.0, "station_id": "s1", "employee_ids": [7]}
    assert got[1]["station_id"] == "s2" and got[1]["employee_ids"] == [8] and got[1]["est_hours"] is None


def test_the_menu_has_a_settings_group_for_setups_accounts_and_audit_log_and_shows_every_page():
    src = (Path(__file__).parent.parent / "app.py").read_text()
    assert '"Reference": ["employees", "departments", "materials", "reports"],' in src
    assert '"Settings": ["setups", "accounts", "audit"]}' in src and "expanded=True" in src


def _admin_setups():
    db.run("INSERT INTO material_types (name, position) VALUES ('Raw material', 1)")
    boss = f.employee("boss", "admin", dept=None, shop_floor=False)
    return signed_in("views/setups.py", boss).run()


def test_health_and_backup_are_general_buttons_apart_from_the_setup_tabs():
    at = _admin_setups()
    tabs, general = at.segmented_control(key="setups_area"), at.segmented_control(key="setups_general")
    assert [o.split(": ")[-1] for o in tabs.options] == ["Materials", "Departments", "Stations", "Steps", "Employees", "Assignment"]
    assert [o.split(": ")[-1] for o in general.options] == ["Health", "Backup"]
    general.set_value("Health").run()
    assert not at.exception and at.session_state["setups_area"] is None
    assert any(m.label == "Block work" for m in at.metric) or any("Block" in str(x.value) for x in at.markdown)
    at.segmented_control(key="setups_area").set_value("Departments").run()
    assert not at.exception and at.session_state["setups_general"] is None


def test_the_lists_are_their_own_screen_beside_add_material_and_show_everything():
    at = _admin_setups()
    cat = catalog.add_entry("category", "Sheet", _id("material_types", "Raw material"))
    catalog.add_entry("substrate", "Bronze", cat)
    at.segmented_control(key="setups_area").set_value("Materials").run()
    labels = [b.label for b in at.button]
    assert "Add material" in labels and "Levels, categories, substrates" in labels
    next(b for b in at.button if b.label == "Add material").click().run()
    assert not at.exception and not any(e.label.startswith("Advanced") for e in at.expander) and not any(r.label == "Add a new" for r in at.radio)
    at2 = _again(at)
    next(b for b in at2.button if b.label == "Levels, categories, substrates").click().run()
    assert not at2.exception
    shown = " ".join(m.value for m in at2.markdown)
    assert "Raw material" in shown and "Sheet" in shown and "Bronze" in shown and "not used" in shown
    bronze = _id("material_substrates", "Bronze")
    assert at2.button(key=f"lst_ren_substrate_{bronze}") and at2.button(key=f"lst_del_substrate_{bronze}")
    at2.button(key=f"lst_ren_substrate_{bronze}").click().run()
    at2.text_input[-1].set_value("Brass")
    next(b for b in at2.button if b.label == "Save").click().run()
    assert not at2.exception and db.scalar("SELECT name FROM material_substrates WHERE id = :i", i=bronze) == "Brass"


def _id(table, name):
    return int(db.scalar(f"SELECT id FROM {table} WHERE name = :n", n=name))


def test_setups_opens_on_health_keeps_what_is_chosen_and_still_goes_where_it_is_asked():
    at = _admin_setups()
    assert at.segmented_control(key="setups_general").value == "Health" and at.segmented_control(key="setups_area").value is None
    at.segmented_control(key="setups_area").set_value("Departments").run()
    at.run()
    assert at.segmented_control(key="setups_area").value == "Departments" and at.segmented_control(key="setups_general").value is None
    boss = int(db.scalar("SELECT id FROM employees WHERE username = 'boss'"))
    asked = signed_in("views/setups.py", boss)
    asked.session_state["_setups_area_pref"] = "Steps"                             # "Edit in Setups" on a status page
    asked.run()
    assert not asked.exception and asked.segmented_control(key="setups_area").value == "Steps"


def _again(at):
    boss = db.scalar("SELECT id FROM employees WHERE username = 'boss'")
    new = signed_in("views/setups.py", int(boss)).run()
    new.segmented_control(key="setups_area").set_value("Materials").run()
    return new


def test_the_tasks_of_a_scope_are_folded_away_on_the_job_page():
    d, job, sc, x = _tree()
    services.add_task(job, "Cut", "", d["L"], None, None, None, [], [], scope_id=sc)
    boss = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", boss)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    folded = [e for e in at.expander if e.label == "Tasks (1)"]
    assert len(folded) == 1 and not folded[0].proto.expanded
    assert any("Cut" in m.value for m in folded[0].markdown) or any(b.label in ("Start", "Finish task") for b in folded[0].button)
