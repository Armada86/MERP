import threading

import pytest
from sqlalchemy.exc import IntegrityError

from merp import audit, db, labels, services, util
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _setup(stock=10.0, qty=4.0):
    dept = f.department()
    mat = f.material(stock=stock)
    j = f.job()
    t = f.task(j, dept, materials=[(mat, qty)])
    return dept, mat, j, t


def _finish(t, used, by=None):
    ids = f.task_material_ids(t)
    return services.complete_task(t, {tm: used for tm in ids.values()}, by=by)


# ---------------------------------------------------------------- finishing a task and the stock ledger
def test_finishing_a_task_takes_the_used_quantity_out_of_stock_and_writes_the_ledger():
    _, mat, _, t = _setup(stock=10, qty=4)
    f.start(t)
    done = _finish(t, 3.5)
    assert done is not None and done.short == []
    assert f.stock(mat) == 6.5
    rows = db.df_fresh("SELECT kind, qty, task_id FROM stock_movements WHERE material_id = :m ORDER BY id", m=mat)
    assert rows["kind"].tolist() == ["opening", "task_use"]
    assert [float(q) for q in rows["qty"]] == [10.0, -3.5]
    assert int(rows.iloc[1]["task_id"]) == t


def test_finishing_twice_does_not_take_stock_out_twice():
    _, mat, _, t = _setup()
    f.start(t)
    assert _finish(t, 4) is not None
    assert _finish(t, 4) is None
    assert f.stock(mat) == 6


def test_stock_may_go_below_zero_and_the_short_materials_are_reported():
    _, mat, _, t = _setup(stock=2, qty=5)
    f.start(t)
    done = _finish(t, 5)
    assert done is not None
    assert f.stock(mat) == -3
    assert len(done.short) == 1 and done.short[0][0].startswith("Steel plate") and done.short[0][1] == -3


def test_the_ledger_always_adds_up_to_the_stock():
    dept, mat, j, t = _setup(stock=10, qty=4)
    services.adjust_stock(mat, 5, "Delivery note 17", None)
    services.adjust_stock(mat, -1.25, "Scrap", None)
    f.start(t)
    _finish(t, 4)
    services.reopen_task(t)
    assert services.stock_mismatches().empty
    assert f.stock(mat) == 13.75


def test_a_task_that_waits_for_another_cannot_be_started_or_finished():
    dept = f.department()
    j = f.job()
    first = f.task(j, dept, "Cut")
    second = f.task(j, dept, "Weld", prereqs=[first])
    assert services.set_task_status(second, "in_progress") is False
    assert services.complete_task(second, {}) is None
    f.start(first)
    assert services.complete_task(first, {}) is not None
    assert services.set_task_status(second, "in_progress") is True


# ---------------------------------------------------------------- reopening, deleting
def test_reopening_a_finished_task_puts_the_material_back_and_pauses_it():
    dept, mat, j, t = _setup(stock=10, qty=4)
    emp = f.employee("boss", "admin")
    f.start(t)
    _finish(t, 4, by=emp)
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "completed"
    assert services.reopen_task(t, by=emp) is True
    assert f.stock(mat) == 10
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=t) == "paused"
    assert db.scalar("SELECT completed_at IS NULL AND completed_by IS NULL AND run_started_at IS NULL FROM tasks WHERE id = :t", t=t)
    assert db.scalar("SELECT qty_used IS NULL FROM task_materials WHERE task_id = :t", t=t)
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "in_progress"
    kinds = db.df_fresh("SELECT kind FROM stock_movements WHERE material_id = :m ORDER BY id", m=mat)["kind"].tolist()
    assert kinds == ["opening", "task_use", "task_reopen"]
    assert db.scalar("SELECT detail->>'task' FROM audit_log WHERE action = 'task.reopen'") == "Cut"


def test_only_a_finished_task_can_be_reopened():
    _, mat, _, t = _setup()
    assert services.reopen_task(t) is False
    f.start(t)
    assert services.reopen_task(t) is False
    assert f.stock(mat) == 10


def test_the_task_can_be_finished_again_after_reopening_and_stock_is_taken_once():
    _, mat, _, t = _setup(stock=10, qty=4)
    f.start(t)
    _finish(t, 4)
    services.reopen_task(t)
    assert services.set_task_status(t, "in_progress")
    _finish(t, 3)
    assert f.stock(mat) == 7


def test_deleting_a_finished_task_returns_its_material_to_stock():
    _, mat, _, t = _setup(stock=10, qty=4)
    f.start(t)
    _finish(t, 4)
    services.delete_task(t)
    assert f.stock(mat) == 10
    assert services.stock_mismatches().empty
    assert db.scalar("SELECT detail->>'materials_returned_to_stock' FROM audit_log WHERE action = 'task.delete'") == "1"


def test_deleting_a_job_returns_the_material_of_its_finished_tasks_and_keeps_the_ledger():
    _, mat, j, t = _setup(stock=10, qty=4)
    f.start(t)
    _finish(t, 4)
    services.delete_job(j)
    assert f.stock(mat) == 10
    assert db.scalar("SELECT COUNT(*) FROM jobs") == 0
    assert db.scalar("SELECT COUNT(*) FROM stock_movements WHERE material_id = :m", m=mat) == 3
    assert services.stock_mismatches().empty


def test_deleting_an_unfinished_task_leaves_stock_alone():
    _, mat, _, t = _setup()
    services.delete_task(t)
    assert f.stock(mat) == 10


# ---------------------------------------------------------------- stock by hand
def test_adjusting_stock_needs_an_amount_and_a_reason():
    mat = f.material(stock=1)
    with pytest.raises(ValueError):
        services.adjust_stock(mat, 0, "nothing", None)
    with pytest.raises(ValueError):
        services.adjust_stock(mat, 5, "   ", None)
    assert f.stock(mat) == 1
    assert services.adjust_stock(mat, 5, "Delivery 12", None) == 6
    assert services.adjust_stock(mat, -2, "Count", None) == 4
    kinds = db.df_fresh("SELECT kind FROM stock_movements WHERE material_id = :m ORDER BY id", m=mat)["kind"].tolist()
    assert kinds == ["opening", "receipt", "issue"]


def test_a_new_material_with_opening_stock_starts_the_ledger_and_one_without_writes_nothing():
    a = f.material("A", stock=5)
    b = f.material("B", stock=0)
    assert db.scalar("SELECT COUNT(*) FROM stock_movements WHERE material_id = :m", m=a) == 1
    assert db.scalar("SELECT COUNT(*) FROM stock_movements WHERE material_id = :m", m=b) == 0


def test_stock_found_without_a_ledger_gets_one_opening_balance_at_start_and_only_once(clean):
    with clean.begin() as conn:
        conn.exec_driver_sql("INSERT INTO raw_materials (name, unit, stock_qty) VALUES ('Old', 'kg', 42)")
    schema = (db.Path(db.__file__).parent / "schema.sql").read_text()
    for _ in range(2):                                   # the schema is run at every start, so it must be safe to repeat
        with clean.begin() as conn:
            conn.exec_driver_sql(schema)
    rows = db.df_fresh("SELECT kind, qty FROM stock_movements")
    assert rows["kind"].tolist() == ["opening"] and float(rows.iloc[0]["qty"]) == 42
    assert services.stock_mismatches().empty


def test_a_stock_number_changed_outside_the_app_is_found():
    mat = f.material(stock=5)
    db.run("UPDATE raw_materials SET stock_qty = 99 WHERE id = :m", m=mat)
    bad = services.stock_mismatches()
    assert bad["id"].tolist() == [mat] and float(bad.iloc[0]["ledger_qty"]) == 5


# ---------------------------------------------------------------- jobs, clocks
def test_job_status_follows_its_tasks():
    dept = f.department()
    j = f.job()
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "pending"
    a, b = f.task(j, dept, "A"), f.task(j, dept, "B")
    f.start(a)
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "in_progress"
    services.complete_task(a, {})
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "in_progress"
    f.start(b)
    services.complete_task(b, {})
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "completed"


def test_pause_keeps_the_time_worked_and_resume_continues_it():
    dept = f.department()
    t = f.task(f.job(), dept)
    f.start(t)
    db.run("UPDATE tasks SET run_started_at = now() - interval '10 minutes' WHERE id = :t", t=t)
    assert services.set_task_status(t, "paused")
    row = db.df_fresh("SELECT worked_seconds, run_started_at FROM tasks WHERE id = :t", t=t).iloc[0]
    assert 598 <= row["worked_seconds"] <= 605 and str(row["run_started_at"]) in ("None", "NaT")
    assert services.set_task_status(t, "in_progress")
    assert db.scalar("SELECT run_started_at IS NOT NULL FROM tasks WHERE id = :t", t=t)


def test_cancelling_a_job_stops_the_running_clocks_and_reopening_restores_its_status():
    dept = f.department()
    j = f.job()
    t = f.task(j, dept)
    f.start(t)
    services.cancel_job(j)
    assert db.scalar("SELECT run_started_at IS NULL FROM tasks WHERE id = :t", t=t)
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "cancelled"
    services.reopen_job(j)
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "in_progress"
    actions = db.df_fresh("SELECT action FROM audit_log ORDER BY id")["action"].tolist()
    assert actions == ["job.cancel", "job.reopen"]


def test_a_project_belongs_to_one_customer_and_a_job_number_is_unique():
    f.job("J-1", project="Bridge", customer="Acme")
    with pytest.raises(ValueError):
        f.job("J-2", project="Bridge", customer="Other Co")
    with pytest.raises(IntegrityError):
        f.job("J-1", project="Tower", customer="Acme")


# ---------------------------------------------------------------- the audit log and time zone
def test_the_audit_log_names_who_did_it():
    emp = f.employee("boss", "admin", name="The Boss")
    audit.record("stock.adjust", "material", 7, {"qty": 3}, actor={"id": emp, "full_name": "The Boss"})
    row = db.df_fresh("SELECT actor_id, actor_name, action, entity, entity_id, detail FROM audit_log").iloc[0]
    assert (int(row["actor_id"]), row["actor_name"], row["action"], row["entity"], row["entity_id"]) == (emp, "The Boss", "stock.adjust", "material", "7")
    assert row["detail"] == {"qty": 3}
    db.run("DELETE FROM employees WHERE id = :i", i=emp)             # the name stays even when the account is gone
    row = db.df_fresh("SELECT actor_id, actor_name FROM audit_log").iloc[0]
    assert str(row["actor_id"]) in ("None", "nan") and row["actor_name"] == "The Boss"


def test_today_is_the_date_in_toronto_not_utc(monkeypatch):
    from datetime import datetime, timezone

    class Evening(datetime):
        @classmethod
        def now(cls, tz=None):                      # 02:30 UTC on Dec 9 is 21:30 on Dec 8 in Toronto
            return datetime(2026, 12, 9, 2, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(util, "datetime", Evening)
    assert str(util.today()) == "2026-12-08"
    stamp = util.local(datetime(2026, 7, 1, 3, 0, tzinfo=timezone.utc))      # summer: UTC-4
    assert (stamp.day, stamp.hour) == (30, 23) and stamp.month == 6
    assert util.local(None) is None


# ---------------------------------------------------------------- a job has no title; a scope has a number and a title
def test_a_scope_number_is_unique_within_its_job_but_not_between_jobs():
    j1, j2 = f.job("J-1"), f.job("J-2", project="P2")
    sc = services.add_scope(j1, " 01 ", " Base frame ", "")
    assert db.df_fresh("SELECT number, title FROM scopes WHERE id = :s", s=sc).iloc[0].to_dict() == {"number": "01", "title": "Base frame"}   # trimmed
    assert services.scope_number_taken(j1, "01") and services.scope_number_taken(j1, "01 ")
    assert services.scope_number_taken(j1, "A") is False and services.scope_number_taken(j2, "01") is False
    services.add_scope(j2, "01", "Same number, other job", "")
    services.add_scope(j1, "a", "Letters work too", "")
    assert services.scope_number_taken(j1, "A")                                   # not case-sensitive
    with pytest.raises(IntegrityError):                                           # the database refuses a duplicate even when two people add at once
        services.add_scope(j1, "A", "Duplicate", "")


def test_a_scope_can_keep_its_own_number_when_it_is_edited():
    j = f.job()
    a = services.add_scope(j, "1", "One", "")
    services.add_scope(j, "2", "Two", "")
    assert services.scope_number_taken(j, "1", scope_id=a) is False                # its own number is not "taken"
    assert services.scope_number_taken(j, "2", scope_id=a)                         # another scope's is
    services.update_scope(a, "10", "One, renamed", "")
    assert db.df_fresh("SELECT number, title FROM scopes WHERE id = :s", s=a).iloc[0].to_dict() == {"number": "10", "title": "One, renamed"}


def test_the_label_shows_the_scope_as_number_and_title_and_the_job_has_no_title():
    dept = f.department()
    j = f.job("J-7", project="Bridge")
    sc = services.add_scope(j, "03", "Deck plates", "")
    t = f.task(j, dept)
    db.run("UPDATE tasks SET scope_id = :s WHERE id = :t", s=sc, t=t)
    info = services.label_info(t)
    assert info["job_number"] == "J-7" and info["project"] == "Bridge" and info["scope"] == "03 · Deck plates"
    assert "title" not in info
    html = labels.label_html("SK000001", {**info, "date": "", "finished_by": "", "parts": "P-1"})[0]
    assert "SCOPE" in html and "03 · Deck plates" in html and "TITLE" not in html


# ---------------------------------------------------------------- prerequisites in any order
def _prereqs(task):
    return sorted(r[0] for r in db.df("SELECT prerequisite_id FROM task_prerequisites WHERE task_id = :t", t=task).itertuples(index=False))


def _edit(task, prereqs):
    row = db.df("SELECT name, department_id FROM tasks WHERE id = :t", t=task).iloc[0]
    return services.update_task(task, row["name"], "", int(row["department_id"]), None, None, None, [], prereq_ids=prereqs)


def test_a_task_added_later_can_be_made_the_prerequisite_of_one_added_earlier():
    dept = f.department()
    j = f.job()
    assembly = f.task(j, dept, "Assembly")                      # added first, so it has the lower number ...
    cutting = f.task(j, dept, "Cutting")                        # ... but it has to wait for this one, added afterwards
    assert _edit(assembly, [cutting]) is True
    assert _prereqs(assembly) == [cutting]
    assert services.set_task_status(assembly, "in_progress") is False and services.waiting_on(assembly) == ["Cutting"]
    f.start(cutting)
    assert services.complete_task(cutting, {}) is not None
    assert services.set_task_status(assembly, "in_progress") is True
    assert [n for n in db.df("SELECT name FROM tasks WHERE job_id = :j ORDER BY sequence", j=j)["name"]] == ["Assembly", "Cutting"]    # numbering untouched


def test_the_edit_list_offers_every_other_task_but_not_the_ones_that_wait_for_it_and_a_loop_is_refused():
    dept = f.department()
    j = f.job()
    a, b, c = f.task(j, dept, "A"), f.task(j, dept, "B"), f.task(j, dept, "C")
    other_job = f.task(f.job("J-2"), dept, "Elsewhere")
    assert sorted(services.possible_prerequisites(a)["id"]) == [b, c]                           # not itself, not another job's task
    _edit(b, [a])                                              # B waits for A
    _edit(c, [b])                                              # C waits for B (so, through B, for A)
    assert sorted(services.possible_prerequisites(a)["id"]) == []                              # B and C already wait for A: offering them would make a loop
    assert sorted(services.possible_prerequisites(b)["id"]) == [a]
    with pytest.raises(ValueError, match="loop"):
        _edit(a, [c])                                          # A -> C -> B -> A
    with pytest.raises(ValueError, match="loop"):
        _edit(a, [b])
    assert _prereqs(a) == [] and _prereqs(b) == [a] and _prereqs(c) == [b]                     # nothing changed by the refusals
    _edit(c, [a, other_job])                                   # a task of another job and itself are quietly left out
    _edit(c, [a, c])
    assert _prereqs(c) == [a]


def test_two_people_cannot_each_add_one_half_of_a_loop_at_the_same_time(monkeypatch):
    barrier = threading.Barrier(2)

    def hold():                                                # both transactions are past their loop check before either one writes
        try:
            barrier.wait(timeout=1.5)
        except threading.BrokenBarrierError:                   # with the job lock the second one is still waiting for the first: that is the point
            pass

    dept = f.department()
    j = f.job()
    a, b = f.task(j, dept, "A"), f.task(j, dept, "B")
    monkeypatch.setattr(services, "_between_check_and_write", hold)            # only now: creating a task also goes through the function
    results = []

    def go(task, prereq):                                      # the function itself, in its own transaction (a full edit would first touch the shared version row, which serialises writers by itself)
        try:
            with db.get_engine().begin() as conn:
                services._set_prerequisites(conn, task, [prereq])
            results.append("ok")
        except ValueError:
            results.append("loop")

    ts = [threading.Thread(target=go, args=(a, b)), threading.Thread(target=go, args=(b, a))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == ["loop", "ok"]
    assert len(_prereqs(a)) + len(_prereqs(b)) == 1
