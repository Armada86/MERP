"""The Station board (one station's queue) and the Late jobs view: the rules, then the pages."""
import pandas as pd
import pytest

from merp import boards, db, services, steps, util
from tests import factories as f
from tests.test_pages import signed_in
from tests.test_shop_layout import _save, _shape

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture
def shop():
    """Two laser stations (s1, s2) of the Laser department, and a Welding department with no station."""
    laser, weld = f.department("Laser"), f.department("Welding")
    _save([_shape(1, "LASER 1", None), _shape(2, "LASER 2", None, x=200.0)])
    steps.add_station(laser, "s1")
    steps.add_station(laser, "s2")
    ops = {"omar": f.employee("omar", "operator", dept=laser), "wanda": f.employee("wanda", "operator", dept=weld)}
    return {"laser": laser, "weld": weld} | ops


def make(job, dept, name, station=None, hours=None, prereqs=(), assignees=()):
    t = f.task(job, dept, name, prereqs=prereqs, assignees=assignees)
    db.run("UPDATE tasks SET station_id = :s, estimated_hours = :h WHERE id = :t", s=station, h=hours, t=t)
    return t


def names(df):
    return df["task"].tolist() if not df.empty else []


# ------------------------------------------------------------------------------------------------------------------------ station board
def test_a_station_has_its_tasks_in_four_lists_in_the_order_to_work_them(shop):
    laser, weld = shop["laser"], shop["weld"]
    normal, urgent, other = f.job("J-1"), f.job("J-2"), f.job("J-3")
    db.run("UPDATE jobs SET priority = 'urgent' WHERE id = :j", j=urgent)
    a1 = make(normal, laser, "A1 cut", "s1", 2.0)
    make(normal, laser, "A2 weld-prep", "s1", 1.5, prereqs=[a1])                  # waits for A1
    make(urgent, laser, "B1 cut", "s1", 3.0)                                     # urgent job: before A1 in the queue
    run = make(normal, laser, "R1 running", "s1")
    paused = make(normal, laser, "P1 paused", "s1")
    blocked = make(normal, laser, "K1 blocked", "s1")
    f.start(run)
    f.start(paused)
    services.set_task_status(paused, "paused")
    f.start(blocked)
    services.set_task_status(blocked, "blocked")
    make(other, laser, "C1 other station", "s2")                                 # the other laser: not here
    make(other, laser, "D1 no station")                                          # no station: any laser can take it
    make(other, laser, "E1 station gone", "s99")                                 # a station that is not (or no longer) one of the department's
    done = make(other, laser, "F1 done", "s1")
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=done)
    make(other, weld, "G1 welding", "s1")                                        # another department: never on a laser station
    gone = f.job("J-4")
    make(gone, laser, "H1 cancelled job", "s1")
    db.run("UPDATE jobs SET status = 'cancelled' WHERE id = :j", j=gone)

    lists = boards.station_tasks("s1")
    assert names(lists["working"]) == ["R1 running", "P1 paused"]                # started first, then paused
    assert names(lists["next_up"]) == ["B1 cut", "A1 cut"]                       # urgent job first
    assert names(lists["waiting"]) == ["A2 weld-prep", "K1 blocked"] or set(names(lists["waiting"])) == {"A2 weld-prep", "K1 blocked"}
    assert set(names(lists["unplaced"])) == {"D1 no station", "E1 station gone"}
    assert lists["waiting"].set_index("task").loc["A2 weld-prep", "waiting_on"] == ["A1 cut"]
    s = boards.station_summary(lists)
    assert s == {"working": 2, "next_up": 2, "waiting": 2, "late": 0, "unplaced": 2, "next_hours": 5.0}
    other_station = boards.station_tasks("s2")
    assert names(other_station["next_up"]) == ["C1 other station"]
    assert set(names(other_station["unplaced"])) == {"D1 no station", "E1 station gone"}      # unplaced tasks show at every station of the department


def test_a_late_task_is_counted_and_an_unknown_station_has_nothing(shop):
    job = f.job("J-1")
    t = make(job, shop["laser"], "Cut", "s1")
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=util.today() - pd.Timedelta(days=2), t=t)
    assert boards.station_summary(boards.station_tasks("s1"))["late"] == 1
    assert all(df.empty for df in boards.station_tasks("nope").values())
    assert boards.station_summary(boards.station_tasks("nope")) == {"working": 0, "next_up": 0, "waiting": 0, "late": 0, "unplaced": 0, "next_hours": 0.0}


def test_a_station_that_belongs_to_two_departments_shows_the_tasks_of_both(shop):
    steps.add_station(shop["weld"], "s1")
    job = f.job("J-1")
    make(job, shop["laser"], "Cut", "s1")
    make(job, shop["weld"], "Weld", "s1")
    assert set(names(boards.station_tasks("s1")["next_up"])) == {"Cut", "Weld"}


# ------------------------------------------------------------------------------------------------------------------------ late jobs
def days(n):
    return util.today() + pd.Timedelta(days=n)


def set_due(task, d):
    db.run("UPDATE tasks SET due_date = :d WHERE id = :t", d=d, t=task)


def test_the_late_view_sorts_jobs_into_late_at_risk_and_blocked(shop):
    laser, weld = shop["laser"], shop["weld"]
    # a late job: the job is 5 days late, its oldest open task 10 days; one task is done
    late = f.job("J-LATE")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(-5), j=late)
    t1, t2, t3 = make(late, laser, "L1", "s1", 4.0), make(late, weld, "L2", None, 2.0), make(late, laser, "L3", "s1", 2.0)
    set_due(t1, days(-10))
    set_due(t2, days(-1))
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=t3)
    # only a task is late (the job is not due yet)
    task_late = f.job("J-TASK")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(30), j=task_late)
    set_due(make(task_late, laser, "T1", "s2"), days(-3))
    # at risk: due in 3 days, nothing done
    risk = f.job("J-RISK")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(3), j=risk)
    make(risk, laser, "R1", "s1", 10.0)
    # due in 3 days but mostly done: not at risk
    fine = f.job("J-FINE")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(3), j=fine)
    done = make(fine, laser, "F1", None, 9.0)
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=done)
    make(fine, laser, "F2", None, 1.0)
    # due in 30 days, nothing done, and one with no due date: not at risk
    far = f.job("J-FAR")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(30), j=far)
    make(far, laser, "X1", None, 10.0)
    make(f.job("J-NODATE"), laser, "N1", None, 10.0)
    # a blocked task in an otherwise fine job
    blocked = f.job("J-BLOCK")
    b = make(blocked, laser, "K1", "s1")
    f.start(b)
    services.set_task_status(b, "blocked")
    # finished and cancelled jobs are never shown
    for number, status in (("J-DONE", "completed"), ("J-CANCEL", "cancelled")):
        j = f.job(number)
        set_due(make(j, laser, "Z", "s1"), days(-9))
        db.run("UPDATE jobs SET due_date = :d, status = :s WHERE id = :j", d=days(-9), s=status, j=j)          # (adding a task reopens a job, so after)

    v = boards.late_view()
    late_df = v["late"].set_index("job_number")
    assert list(late_df.index) == ["J-LATE", "J-TASK"]                           # the most days late first
    assert late_df.loc["J-LATE", "days_late"] == 10 and late_df.loc["J-LATE", "late_tasks"] == 2
    assert late_df.loc["J-TASK", "days_late"] == 3 and late_df.loc["J-TASK", "late_tasks"] == 1
    assert late_df.loc["J-LATE", "held_up"] == "Laser · LASER 1 (1), Welding (1)"
    assert late_df.loc["J-TASK", "held_up"] == "Laser · LASER 2 (1)"
    assert late_df.loc["J-LATE", "done"] == pytest.approx(2.0 / 8.0)            # the done task's 2 h of 8 h
    risk_df = v["at_risk"].set_index("job_number")
    assert list(risk_df.index) == ["J-RISK"]
    assert risk_df.loc["J-RISK", "reason"] == "Due in 3 days and only 0% of the hours are done"
    assert names(v["blocked"]) == ["K1"] and v["blocked"].iloc[0]["station"] == "LASER 1"
    by = v["by_dept"].set_index("department")
    assert by.loc["Laser", "tasks"] == 2 and by.loc["Laser", "jobs"] == 2 and by.loc["Welding", "tasks"] == 1


def test_the_late_view_is_empty_when_nothing_is_late(shop):
    v = boards.late_view()
    assert all(df.empty for df in v.values())
    make(f.job("J-1"), shop["laser"], "Cut", None, 2.0)
    assert all(df.empty for df in boards.late_view().values())


def test_a_job_due_today_is_not_late_yet(shop):
    job = f.job("J-1")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=util.today(), j=job)
    set_due(make(job, shop["laser"], "Cut", "s1", 4.0), util.today())
    v = boards.late_view()
    assert v["late"].empty and list(v["at_risk"]["job_number"]) == ["J-1"]
    assert v["at_risk"].iloc[0]["reason"] == "Due today and only 0% of the hours are done"


# ------------------------------------------------------------------------------------------------------------------------ the pages
def test_the_station_board_page_shows_the_station_queue_for_an_operator_and_for_the_office(shop):
    job = f.job("J-1")
    mine = make(job, shop["laser"], "Mine", "s1", 2.0, assignees=[shop["omar"]])
    make(job, shop["laser"], "Theirs", "s1", 1.0, assignees=[f.employee("olga", "operator", dept=shop["laser"])])
    make(job, shop["laser"], "Free", "s1", 1.0)
    f.start(mine)
    op = signed_in("views/station_board.py", shop["omar"]).run()
    assert not op.exception, [e.value for e in op.exception]
    assert op.session_state["sb_station"] == "s1"                                # an operator starts at a station of their department
    html = " ".join(e.proto.body for e in op.get("html"))
    assert "Working now (1)" in html and "Next up (2)" in html
    markdown = " ".join(m.value for m in op.markdown)
    assert "Mine" in markdown and "Theirs" in markdown
    opens = [b.key for b in op.button if b.key and b.key.startswith("sb_open_")]
    assert len(opens) == 2                                                       # Open only on a task of theirs (Mine) or nobody's yet (Free), not Olga's
    boss = signed_in("views/station_board.py", f.employee("boss", "admin", dept=None, shop_floor=False)).run()
    assert not boss.exception, [e.value for e in boss.exception]
    assert len([b for b in boss.button if b.key and b.key.startswith("sb_open_")]) == 3
    boss.selectbox(key="sb_station").select("s2").run()
    assert not boss.exception, [e.value for e in boss.exception]
    assert "Nothing is running here" in " ".join(e.proto.body for e in boss.get("html"))


def test_the_station_board_says_so_when_no_shape_of_the_plan_is_a_station(clean):
    at = signed_in("views/station_board.py", f.employee("boss", "admin", dept=None, shop_floor=False)).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("No stations yet" in e.proto.body for e in at.get("html"))


def test_a_long_station_queue_is_shown_ten_at_a_time(shop):
    job = f.job("J-1")
    for n in range(25):
        make(job, shop["laser"], f"Cut {n:02d}", "s1")
    at = signed_in("views/station_board.py", f.employee("boss", "admin", dept=None, shop_floor=False)).run()
    assert not at.exception, [e.value for e in at.exception]
    assert len([b for b in at.button if b.key and b.key.startswith("sb_open_next_up")]) == 10
    at.button(key="sb_more_next_up").click().run()
    assert len([b for b in at.button if b.key and b.key.startswith("sb_open_next_up")]) == 20
    at.button(key="sb_more_next_up").click().run()
    assert len([b for b in at.button if b.key and b.key.startswith("sb_open_next_up")]) == 25
    assert not any(b.key == "sb_more_next_up" for b in at.button)


def test_the_late_jobs_page_lists_the_late_and_at_risk_jobs(shop):
    late = f.job("J-LATE")
    set_due(make(late, shop["laser"], "L1", "s1", 2.0), days(-4))
    risk = f.job("J-RISK")
    db.run("UPDATE jobs SET due_date = :d WHERE id = :j", d=days(2), j=risk)
    make(risk, shop["laser"], "R1", None, 5.0)
    at = signed_in("views/late_jobs.py", f.employee("boss", "admin", dept=None, shop_floor=False)).run()
    assert not at.exception, [e.value for e in at.exception]
    html = " ".join(e.proto.body for e in at.get("html"))
    assert "Late jobs (1)" in html and "At risk (1)" in html and "Blocked tasks (0)" in html
    assert "4 days late" in html and "J-LATE" in html and "J-RISK" in html and "Due in 2 days" in html
    assert "Nothing is late" not in html and "No blocked tasks" in html
    assert any(b.key == "lj_late_open_0" for b in at.button) and any(b.key == "lj_risk_open_0" for b in at.button)


def test_the_late_jobs_page_for_a_shop_with_nothing_late(shop):
    at = signed_in("views/late_jobs.py", f.employee("boss", "admin", dept=None, shop_floor=False)).run()
    assert not at.exception, [e.value for e in at.exception]
    html = " ".join(e.proto.body for e in at.get("html"))
    assert "Nothing is late" in html and "Nothing is at risk" in html and "No blocked tasks" in html


def test_the_menu_has_the_station_board_for_everyone_and_late_jobs_for_the_office():
    """app.py builds the menu from two literals (the pages and the pages of each role); the test reads them from the source, since AppTest does not show st.navigation."""
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    tree = ast.parse((root / "app.py").read_text())
    values = {t.targets[0].id: t.value for t in tree.body if isinstance(t, ast.Assign) and isinstance(t.targets[0], ast.Name)}
    menu = ast.literal_eval(values["MENU"])
    pages = {k.value: ast.unparse(v) for k, v in zip(values["PAGES"].keys, values["PAGES"].values)}
    flat = {role: [p for group in groups.values() for p in group] for role, groups in menu.items()}
    assert "station_board" in flat["operator"] and "late_jobs" not in flat["operator"]
    assert all("station_board" in flat[r] and "late_jobs" in flat[r] for r in ("admin", "supervisor"))
    assert "views/station_board.py" in pages["station_board"] and "views/late_jobs.py" in pages["late_jobs"]
    for role, keys in flat.items():
        for key in keys:
            assert key in pages or key == "notifications", (role, key)             # every entry of the menu is a page that exists
    for key in ("station_board", "late_jobs"):
        assert (root / "views" / f"{key}.py").exists()
