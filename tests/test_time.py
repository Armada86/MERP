"""Per-person time: a task runs exactly while somebody is on its clock, and a person is on one task at a time."""
import pytest

from merp import db, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture
def crew():
    dept = f.department()
    people = {n: f.employee(n, dept=dept) for n in ("ann", "bob", "cy")}
    job = f.job()
    return dept, people, job


def task_status(t):
    return db.scalar("SELECT status FROM tasks WHERE id = :t", t=t)


def on_clock(t):
    d = db.df_fresh("SELECT employee_id FROM time_entries WHERE task_id = :t AND ended_at IS NULL ORDER BY employee_id", t=t)
    return [None if str(i) in ("nan", "None") else int(i) for i in d["employee_id"]]


def check_invariant():
    """A task is in progress exactly when somebody is on its clock, and its clock runs exactly then."""
    bad = db.df_fresh("""SELECT t.id FROM tasks t WHERE
        (t.status = 'in_progress') <> EXISTS (SELECT 1 FROM time_entries e WHERE e.task_id = t.id AND e.ended_at IS NULL)
        OR (t.status = 'in_progress') <> (t.run_started_at IS NOT NULL)""")
    assert bad.empty, f"tasks whose clock and status disagree: {bad['id'].tolist()}"


def test_starting_puts_the_person_on_the_clock_and_the_task_runs(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"], p["bob"]])
    assert services.clock_in(t, p["ann"]) == {"result": "started", "left": []}
    assert task_status(t) == "in_progress" and on_clock(t) == [p["ann"]]
    check_invariant()


def test_a_second_person_joins_and_each_leaves_on_their_own(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"], p["bob"]])
    services.clock_in(t, p["ann"])
    assert services.clock_in(t, p["bob"])["result"] == "joined"
    assert on_clock(t) == sorted([p["ann"], p["bob"]])
    assert services.on_the_clock([t])[t] == ["Ann", "Bob"]
    assert services.clock_out(t, p["ann"]) is True
    assert task_status(t) == "in_progress" and on_clock(t) == [p["bob"]]          # the task keeps running for Bob
    assert services.clock_out(t, p["bob"]) is True
    assert task_status(t) == "paused" and db.scalar("SELECT run_started_at IS NULL FROM tasks WHERE id = :t", t=t)
    assert services.clock_out(t, p["bob"]) is False                                 # not on it any more
    check_invariant()


def test_only_people_assigned_can_join_a_running_task(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"]])
    services.clock_in(t, p["ann"])
    assert services.clock_in(t, p["cy"]) == {"result": "refused", "left": []}
    assert on_clock(t) == [p["ann"]]


def test_a_person_is_on_one_task_at_a_time(crew):
    dept, p, job = crew
    a = f.task(job, dept, "A", assignees=[p["ann"], p["bob"]])
    b = f.task(job, dept, "B", assignees=[p["ann"]])
    services.clock_in(a, p["ann"])
    services.clock_in(a, p["bob"])
    res = services.clock_in(b, p["ann"])
    assert res == {"result": "started", "left": ["A"]}
    assert on_clock(a) == [p["bob"]] and task_status(a) == "in_progress"            # Bob is still on A
    assert on_clock(b) == [p["ann"]]
    services.clock_in(a, p["ann"])                                                  # back to A: B has nobody left, so it is paused
    assert task_status(b) == "paused" and on_clock(a) == sorted([p["ann"], p["bob"]])
    check_invariant()


def test_a_task_that_waits_for_another_cannot_be_clocked_into(crew):
    dept, p, job = crew
    first = f.task(job, dept, "First")
    second = f.task(job, dept, "Second", prereqs=[first], assignees=[p["ann"]])
    assert services.clock_in(second, p["ann"])["result"] == "waiting"
    assert on_clock(second) == [] and task_status(second) == "pending"


def test_a_supervisor_starting_a_task_puts_everybody_assigned_on_it_and_pausing_takes_them_all_off(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"], p["bob"]])
    assert services.set_task_status(t, "in_progress", crew=True)
    assert on_clock(t) == sorted([p["ann"], p["bob"]])
    assert services.set_task_status(t, "paused")
    assert on_clock(t) == [] and task_status(t) == "paused"
    check_invariant()


def test_a_task_started_with_nobody_assigned_has_one_unnamed_person_on_the_clock(crew):
    dept, p, job = crew
    t = f.task(job, dept)
    assert services.set_task_status(t, "in_progress")
    assert on_clock(t) == [None]
    assert services.on_the_clock([t])[t] == ["Someone"]
    services.set_task_status(t, "in_progress", crew=True)                            # already running: nothing doubles
    assert on_clock(t) == [None]
    check_invariant()


def test_finishing_blocking_resetting_and_cancelling_take_everybody_off_the_clock(crew):
    dept, p, job = crew
    done, blocked, reset, cancelled = (f.task(job, dept, n, assignees=[p["ann"], p["bob"]]) for n in "wxyz")
    for t in (done, blocked, reset, cancelled):
        services.clock_in(t, p["ann"])
        services.clock_in(t, p["bob"]) if False else None                            # (a person is on one task at a time: start each with a new crew)
        services.set_task_status(t, "paused")
    for t, how in ((done, lambda t: services.complete_task(t, {})), (blocked, lambda t: services.set_task_status(t, "blocked")),
                   (reset, services.reset_task)):
        services.set_task_status(t, "in_progress", crew=True)
        assert len(on_clock(t)) == 2
        how(t)
        assert on_clock(t) == [], t
    services.set_task_status(cancelled, "in_progress", crew=True)
    services.cancel_job(job)
    assert on_clock(cancelled) == [] and task_status(cancelled) == "paused"
    check_invariant()


def test_somebody_switched_off_or_deleted_leaves_the_clock_and_their_hours_stay(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"]])
    services.clock_in(t, p["ann"])
    services.stop_work_of(p["ann"])
    assert on_clock(t) == [] and task_status(t) == "paused"
    db.run("DELETE FROM employees WHERE id = :i", i=p["ann"])
    assert db.scalar("SELECT COUNT(*) FROM time_entries WHERE task_id = :t", t=t) == 1          # the hours stay (as 'Not named')
    check_invariant()


# ---------------------------------------------------------------- hours
def _man_hours(t):
    return float(db.scalar(f"SELECT {services.MAN_HOURS_SQL} FROM tasks t WHERE t.id = :t", t=t))


def test_man_hours_add_up_the_time_of_each_person_not_clock_time_times_people(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"], p["bob"], p["cy"]])
    services.clock_in(t, p["ann"])
    services.clock_in(t, p["bob"])
    db.run("UPDATE time_entries SET started_at = now() - interval '2 hours' WHERE employee_id = :e", e=p["ann"])   # Ann: 2 h
    db.run("UPDATE time_entries SET started_at = now() - interval '30 minutes' WHERE employee_id = :e", e=p["bob"])  # Bob joined late: 0.5 h
    assert _man_hours(t) == pytest.approx(2.5, abs=0.01)            # three people are assigned, but Cy never clocked in
    services.complete_task(t, {})
    assert _man_hours(t) == pytest.approx(2.5, abs=0.01)            # stopped: it no longer grows


def test_time_counted_before_people_clocked_themselves_is_kept_as_it_was(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"], p["bob"]])
    db.run("UPDATE tasks SET legacy_seconds = 7200 WHERE id = :t", t=t)           # 2 clock hours, two people assigned: 4 man-hours, as before
    assert _man_hours(t) == pytest.approx(4.0)
    services.clock_in(t, p["ann"])
    db.run("UPDATE time_entries SET started_at = now() - interval '1 hour'")
    assert _man_hours(t) == pytest.approx(5.0, abs=0.01)


def test_resetting_a_task_clears_its_hours(crew):
    dept, p, job = crew
    t = f.task(job, dept, assignees=[p["ann"]])
    db.run("UPDATE tasks SET legacy_seconds = 3600 WHERE id = :t", t=t)
    services.clock_in(t, p["ann"])
    services.reset_task(t)
    assert _man_hours(t) == 0
