from datetime import date, timedelta

import pytest

from merp import db, notifications, services, util
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def kinds():
    return db.df_fresh("SELECT kind FROM notifications ORDER BY id")["kind"].tolist()


def version():
    return int(db.scalar("SELECT version FROM app_state WHERE id = 1"))


def test_a_task_reported_as_blocked_is_told_once_with_its_job():
    dept = f.department()
    j = f.job("J-9")
    t = f.task(j, dept, "Weld frame")
    services.set_task_status(t, "blocked")
    row = db.df_fresh("SELECT kind, title, job_id, task_id FROM notifications").iloc[0]
    assert (row["kind"], int(row["job_id"]), int(row["task_id"])) == ("blocked", j, t)
    assert "Weld frame" in row["title"] and "J-9" in row["title"]


def test_stock_going_low_and_then_below_zero_is_told_once_each_and_receiving_stock_is_not():
    m = f.material("Steel", stock=5, reorder=2)
    services.adjust_stock(m, -1, "scrap", None)          # 4: still above the reorder level
    assert kinds() == []
    services.adjust_stock(m, -2.5, "scrap", None)        # 1.5: crossed the reorder level
    assert kinds() == ["low_stock"]
    services.adjust_stock(m, -0.5, "scrap", None)        # 1: already low: no second message
    assert kinds() == ["low_stock"]
    services.adjust_stock(m, -3, "scrap", None)          # -2: crossed zero
    assert kinds() == ["low_stock", "negative_stock"]
    services.adjust_stock(m, 20, "delivery", None)
    assert kinds() == ["low_stock", "negative_stock"]
    services.adjust_stock(m, -17.5, "scrap", None)       # 0.5 after a delivery: low again
    assert kinds() == ["low_stock", "negative_stock", "low_stock"]


def test_finishing_a_task_that_takes_stock_below_zero_tells_the_office():
    dept = f.department()
    m = f.material("Steel", stock=2, reorder=1)
    t = f.task(f.job(), dept, materials=[(m, 5)])
    f.start(t)
    services.complete_task(t, {tm: 5 for tm in f.task_material_ids(t).values()})
    assert kinds() == ["negative_stock"]            # from above the reorder level straight to below zero: only the serious one


def test_late_tasks_are_told_once_each_and_not_when_done_cancelled_or_on_time():
    dept = f.department()
    today = date(2026, 12, 8)
    j = f.job()
    late, ontime, done = (f.task(j, dept, n) for n in ("late", "ontime", "done"))
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=today - timedelta(days=2), t=late)
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=today, t=ontime)
    db.run("UPDATE tasks SET due_date = :d, status = 'completed' WHERE id = :t", d=today - timedelta(days=5), t=done)
    cancelled_job = f.job("J-2", project="P2")
    c = f.task(cancelled_job, dept, "in a cancelled job")
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=today - timedelta(days=9), t=c)
    services.cancel_job(cancelled_job)
    assert notifications.sync(today) == 1
    assert kinds() == ["late"]
    assert notifications.sync(today) == 0                             # the same task is not told again
    assert notifications.sync(today + timedelta(days=1)) == 1          # a day later the one due today is late too
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=today + timedelta(days=3), t=late)
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=today - timedelta(days=1), t=late)   # a new due date that is late again is news
    assert notifications.sync(today + timedelta(days=1)) == 1


def test_sync_writes_nothing_when_nothing_is_new_so_it_does_not_wake_every_open_page():
    dept = f.department()
    f.task(f.job(), dept)
    before = version()
    assert notifications.sync(util.today()) == 0
    assert version() == before


def test_somebody_left_on_the_clock_for_too_long_is_told_once():
    dept = f.department()
    ann = f.employee("ann", dept=dept)
    t = f.task(f.job(), dept, assignees=[ann])
    services.clock_in(t, ann)
    assert notifications.sync(util.today()) == 0
    db.run("UPDATE time_entries SET started_at = now() - interval '13 hours'")
    assert notifications.sync(util.today()) == 1
    assert kinds() == ["long_run"]
    assert "Ann" in db.scalar("SELECT title FROM notifications") and "13 hours" in db.scalar("SELECT title FROM notifications")
    assert notifications.sync(util.today()) == 0


def test_unread_counts_and_marking_as_read_are_per_person():
    boss, sue = f.employee("boss", "admin"), f.employee("sue", "supervisor")
    m = f.material(stock=5, reorder=2)
    services.adjust_stock(m, -4, "x", None)                 # low
    services.adjust_stock(m, -3, "x", None)                 # below zero
    assert notifications.unread_count(boss) == 2 and notifications.unread_count(sue) == 2
    rows = notifications.recent(boss)
    assert rows["is_read"].tolist() == [False, False] and rows.iloc[0]["kind"] == "negative_stock"      # newest first
    notifications.mark_read(int(rows.iloc[0]["id"]), boss)
    assert notifications.unread_count(boss) == 1 and notifications.unread_count(sue) == 2
    notifications.mark_all_read(boss)
    assert notifications.unread_count(boss) == 0 and notifications.unread_count(sue) == 2
    notifications.mark_all_read(boss)                        # again: nothing breaks
    db.run("UPDATE notifications SET created_at = now() - interval '40 days'")
    assert notifications.unread_count(sue) == 0              # older than 30 days no longer count
