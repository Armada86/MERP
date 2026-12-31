"""Employees: a person works in one or several departments (Setups > Employees). People belong to the whole department: anybody of it can do any station or step
of it, so Setups > Assignment has no people boxes and a task offers the people of its department."""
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
    with db.get_engine().begin() as conn:                                                        # (migration 016 takes the per-step table away again; twice is fine)
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "016_two_letter_steps_people_by_department.sql").read_text())
        conn.exec_driver_sql((db.MIGRATIONS_DIR / "016_two_letter_steps_people_by_department.sql").read_text())
    assert db.scalar("SELECT to_regclass('station_step_employees')") is None
    with pytest.raises(Exception):
        db.run("INSERT INTO process_steps (letter, name, sequence) VALUES ('ABC', 'x', 99)")           # the letter rule is still there after running it twice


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


def test_the_assignment_tab_has_no_people_boxes_because_people_belong_to_the_whole_department():
    laser, weld = _setup()
    f.employee("ann", dept=laser), f.employee("bob", dept=weld)
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/setups.py", admin).run()
    at.segmented_control(key="setups_area").set_value("Assignment").run()
    assert not at.exception, [e.value for e in at.exception]
    assert not any(m.label.startswith("People for") for m in at.multiselect)                     # nothing to choose per step
    assert {m.label for m in at.multiselect} >= {"LASER 1", "WELD 1"}                            # the steps of each station are still here
    assert any("any of them can work at any station" in c.value for c in at.caption)               # and the page says so
    assert db.scalar("SELECT to_regclass('station_step_employees')") is None                     # the per-step table is gone (migration 016)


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


def test_a_task_offers_the_people_of_its_department_whatever_its_station_or_step():
    laser, weld = _setup()
    f.employee("ann", "operator", dept=laser)
    f.employee("bob", "operator", dept=laser)
    f.employee("cy", "operator", dept=weld)
    f.employee("dee", "operator", dept=[laser, weld])
    job = f.job("J-1")
    on_l, on_j, no_step = f.task(job, laser, "Cut"), f.task(job, laser, "Jet"), f.task(job, laser, "Odd")
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=on_l)
    db.run("UPDATE tasks SET step = 'J' WHERE id = :t", t=on_j)
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    everybody_of_laser = ["Ann (Laser)", "Bob (Laser)", "Dee (Laser, Welding)"]
    for t in (on_l, on_j, no_step):                                                               # any step, or none: the same people of the department
        assert at.multiselect(key=f"asg_{t}").options == everybody_of_laser
    at.toggle(key=f"anyd_{on_l}").set_value(True).run()
    assert at.multiselect(key=f"asg_{on_l}").options == ["Ann (Laser)", "Bob (Laser)", "Cy (Welding)", "Dee (Laser, Welding)"]      # "Show everyone" still lists everybody


def test_a_person_already_on_a_task_stays_in_its_list_even_when_no_longer_in_the_department():
    laser, weld = _setup()
    ann, bob = f.employee("ann", "operator", dept=laser), f.employee("bob", "operator", dept=weld)
    job = f.job("J-1")
    t = f.task(job, laser, "Cut", assignees=[bob])
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = job
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.multiselect(key=f"asg_{t}").options == ["Ann (Laser)", "Bob (Welding)"]            # Bob was there before: he is kept, so saving does not drop him
    assert ann
