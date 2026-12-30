"""Employees: a person works in one or several departments (Setups > Employees), and each step at a station gets the people who do it, chosen from the people
of that department (Setups > Assignment)."""
import pytest

from merp import db, steps
from tests import factories as f
from tests.test_pages import _html, signed_in
from tests.test_shop_layout import _save, _shape

pytestmark = pytest.mark.usefixtures("clean")


def _setup():
    """A laser department with a station s1 doing L and J, and a welding department with a station s2 doing W."""
    laser, weld = f.department("Laser"), f.department("Welding")
    _save([_shape(1, "LASER 1", laser), _shape(2, "WELD 1", weld, x=200.0)])
    steps.set_station_steps("s1", ["L", "J"])
    steps.set_station_steps("s2", ["W"])
    return laser, weld


def test_a_person_can_work_in_several_departments_and_the_list_is_replaced_each_time():
    laser, weld = _setup()
    ann = f.employee("ann", dept=None)
    assert steps.employee_departments() == {}
    assert steps.set_employee_departments(ann, [weld, laser, laser]) == sorted([laser, weld])
    assert steps.employee_departments() == {ann: sorted([laser, weld])}
    steps.set_employee_departments(ann, [weld])
    assert steps.employee_departments() == {ann: [weld]}
    steps.set_employee_departments(ann, [])
    assert steps.employee_departments() == {}
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'employee.departments'") == 3
    steps.set_employee_departments(ann, [])                                                      # nothing changed: nothing recorded
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'employee.departments'") == 3


def test_unknown_people_and_departments_are_refused_and_a_switched_off_department_is_kept_but_not_added():
    laser, _ = _setup()
    ann = f.employee("ann", dept=laser)
    with pytest.raises(ValueError, match="no longer exists"):
        steps.set_employee_departments(999999, [laser])
    with pytest.raises(ValueError, match="no longer exists"):
        steps.set_employee_departments(ann, [laser, 999999])
    db.run("UPDATE departments SET active = FALSE WHERE id = :d", d=laser)
    assert steps.set_employee_departments(ann, [laser]) == [laser]                               # she was in it already
    with pytest.raises(ValueError, match="switched off"):
        steps.set_employee_departments(f.employee("bob", dept=None), [laser])
    assert steps.employee_departments() == {ann: [laser]}


def test_people_are_chosen_for_a_step_at_a_station_from_the_people_of_its_department():
    laser, weld = _setup()
    ann, bob, cy = f.employee("ann", dept=laser), f.employee("bob", dept=[laser, weld]), f.employee("cy", dept=weld)
    assert steps.set_station_step_employees("s1", "L", [bob, ann, ann]) == sorted([ann, bob])
    steps.set_station_step_employees("s1", "J", [ann])
    assert steps.station_step_employees() == {("s1", "L"): sorted([ann, bob]), ("s1", "J"): [ann]}
    with pytest.raises(ValueError, match="work in the department"):
        steps.set_station_step_employees("s1", "L", [cy])                                       # cy is only in Welding
    with pytest.raises(ValueError, match="not a step of this station"):
        steps.set_station_step_employees("s1", "W", [ann])
    with pytest.raises(ValueError, match="not a station"):
        steps.set_station_step_employees("zz", "L", [ann])
    with pytest.raises(ValueError, match="no longer exists"):
        steps.set_station_step_employees("s1", "L", [999999])
    off = f.employee("off", dept=laser, active=False)
    with pytest.raises(ValueError, match="switched off"):
        steps.set_station_step_employees("s1", "L", [off])
    assert steps.station_step_employees()[("s1", "L")] == sorted([ann, bob])                     # a refusal changes nothing
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'station.employees'") == 2


def test_taking_a_person_out_of_a_department_takes_them_off_its_steps_and_the_other_departments_stay():
    laser, weld = _setup()
    bob = f.employee("bob", dept=[laser, weld])
    steps.set_station_step_employees("s1", "L", [bob])
    steps.set_station_step_employees("s2", "W", [bob])
    steps.set_employee_departments(bob, [weld])                                                  # leaves Laser
    assert steps.station_step_employees() == {("s2", "W"): [bob]}


def test_a_step_taken_off_a_station_a_removed_station_a_changed_letter_and_a_deleted_person_take_their_rows_along():
    laser, weld = _setup()
    ann, bob = f.employee("ann", dept=laser), f.employee("bob", dept=laser)
    steps.set_station_step_employees("s1", "L", [ann])
    steps.set_station_step_employees("s1", "J", [bob])
    steps.rename("L", "Y")
    assert steps.station_step_employees() == {("s1", "Y"): [ann], ("s1", "J"): [bob]}
    steps.set_station_steps("s1", ["Y"])                                                         # J taken off the station
    assert steps.station_step_employees() == {("s1", "Y"): [ann]}
    db.run("DELETE FROM employees WHERE id = :e", e=ann)
    assert steps.station_step_employees() == {}
    steps.set_station_step_employees("s1", "Y", [bob])
    steps.remove_station("s1")
    assert db.scalar("SELECT COUNT(*) FROM station_step_employees") == 0


def test_the_migration_gives_everybody_the_department_they_had():
    laser, weld = _setup()
    a, b = f.employee("a", dept=None), f.employee("b", dept=None)
    db.run("UPDATE employees SET department_id = :d WHERE id = :e", d=laser, e=a)
    with db.get_engine().begin() as conn:
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "015_employee_departments.sql").read_text())
    assert steps.employee_departments() == {a: [laser]}
    with db.get_engine().begin() as conn:
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "015_employee_departments.sql").read_text())    # safe to run again
    assert steps.employee_departments() == {a: [laser]} and b not in steps.employee_departments()


def test_my_work_shows_the_queue_of_every_department_of_the_person():
    laser, weld = _setup()
    paint = f.department("Paint")
    job = f.job("J-1")
    for d, n in ((laser, "Cut"), (weld, "Weld"), (paint, "Paint")):
        f.task(job, d, n)
    op = f.employee("omar", "operator", dept=None)
    at = signed_in("views/my_tasks.py", op).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("no department" in w.value.lower() for w in at.warning)
    steps.set_employee_departments(op, [laser, weld])
    at = signed_in("views/my_tasks.py", op).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Department queue (2)" in _html(at)                                                   # Laser and Welding, not Paint


def test_the_job_page_offers_a_task_the_people_of_its_department_including_those_in_several():
    laser, weld = _setup()
    job = f.job("J-1")
    t = f.task(job, weld, "Weld")
    f.employee("ann", "operator", dept=[laser, weld])
    f.employee("bob", "operator", dept=laser)
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.multiselect(key=f"asg_{t}").options == ["Ann (Laser, Welding)"]                  # Bob is only in Laser


def test_the_employees_page_in_setups_saves_several_departments():
    laser, weld = _setup()
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    ann = f.employee("ann", "operator", dept=laser)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Employees")
    at.session_state["su_emp_forced"] = ann
    at.session_state["su_emp_mode"] = None
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    box = at.multiselect(key=f"edit_emp_depts_{ann}")
    assert box.value == [laser]
    box.set_value([laser, weld])
    next(b for b in at.button if b.label == "Save changes").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.employee_departments() == {ann: sorted([laser, weld])}


def test_the_assignment_tab_offers_the_people_of_the_department_under_each_saved_step_and_saves_them():
    laser, weld = _setup()
    ann, bob = f.employee("ann", dept=laser), f.employee("bob", dept=weld)
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Assignment").run()
    assert not at.exception, [e.value for e in at.exception]
    box = at.multiselect(key=f"asg-emp-{laser}-s1-L")
    assert box.options == ["Ann"]                                                                # Bob works in Welding, so he is not offered under Laser
    assert at.multiselect(key=f"asg-emp-{weld}-s2-W").options == ["Bob"]
    box.set_value([ann])
    next(b for b in at.button if b.label == "Save Laser").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.station_step_employees() == {("s1", "L"): [ann]} and bob


def test_the_other_pages_that_list_people_open_and_show_their_departments():
    laser, weld = _setup()
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    ann = f.employee("ann", "operator", dept=[laser, weld])
    for page in ("employees", "departments", "accounts", "setups"):
        at = signed_in(f"views/{page}.py", admin).run()
        assert not at.exception, (page, [e.value for e in at.exception])
    assert "Laser, Welding" in _html(signed_in("views/employees.py", admin).run())
    dep = signed_in("views/departments.py", admin)
    dep.session_state["dept_forced"] = weld
    dep.run()
    assert not dep.exception
    assert steps.employee_departments() == {ann: sorted([laser, weld])}


def test_a_task_offers_the_people_chosen_for_its_step_and_the_whole_department_while_nobody_is_chosen():
    laser, weld = _setup()
    ann = f.employee("ann", "operator", dept=laser)
    f.employee("bob", "operator", dept=laser)
    f.employee("cy", "operator", dept=weld)
    job = f.job("J-1")
    on_l, on_j, no_step = f.task(job, laser, "Cut"), f.task(job, laser, "Jet"), f.task(job, laser, "Odd")
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=on_l)
    db.run("UPDATE tasks SET step = 'J' WHERE id = :t", t=on_j)
    steps.set_station_step_employees("s1", "L", [ann])                                            # only Ann is chosen for laser; nobody for water jet
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.multiselect(key=f"asg_{on_l}").options == ["Ann (Laser)"]                           # chosen for L: Bob is not offered
    assert at.multiselect(key=f"asg_{on_j}").options == ["Ann (Laser)", "Bob (Laser)"]            # nobody chosen for J yet: the department
    assert at.multiselect(key=f"asg_{no_step}").options == ["Ann (Laser)", "Bob (Laser)"]         # no step: the department
    at.toggle(key=f"anyd_{on_l}").set_value(True).run()
    assert at.multiselect(key=f"asg_{on_l}").options == ["Ann (Laser)", "Bob (Laser)", "Cy (Welding)"]   # "Show everyone" still lists everybody


def test_a_person_already_on_a_task_stays_in_its_list_even_when_not_chosen_for_the_step():
    laser, _ = _setup()
    ann, bob = f.employee("ann", "operator", dept=laser), f.employee("bob", "operator", dept=laser)
    job = f.job("J-1")
    t = f.task(job, laser, "Cut", assignees=[bob])
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=t)
    steps.set_station_step_employees("s1", "L", [ann])
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.multiselect(key=f"asg_{t}").options == ["Ann (Laser)", "Bob (Laser)"]              # Bob was there before: he is kept, so saving does not drop him
