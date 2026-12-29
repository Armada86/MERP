import threading

import pytest

from merp import db, items, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _plant(number="J-1"):
    """Scope with P1 (needed 10), P2 (needed 20), SA-1 (needed 5 = 2 x P1 + 1 x P2); a cutting task makes the parts, a welding task makes SA-1 from them."""
    job, dept = f.job(number), f.department("Welding " + number)
    sc = f.scope(job)
    p1, p2 = f.item(sc, "P1", 10), f.item(sc, "P2", 20)
    sa = f.item(sc, "SA-1", 5, "subassembly")
    items.save_item(sa, "subassembly", "SA-1", "", 5, {p1: 2, p2: 1})
    cut = f.task(job, dept, "Cut", scope=sc, outputs={p1: 10, p2: 20})
    weld = f.task(job, dept, "Weld", scope=sc, inputs={p1: 10, p2: 5}, outputs={sa: 5})
    return dict(job=job, scope=sc, p1=p1, p2=p2, sa=sa, cut=cut, weld=weld, dept=dept)


def _row(x, item):
    return items.items_df([x["scope"]]).set_index("id").loc[x[item]]


# ---------------------------------------------------------------- entering counts
def test_counts_can_only_be_entered_while_the_task_is_running_or_paused():
    x = _plant()
    with pytest.raises(ValueError, match="Start the task"):
        items.record(x["cut"], x["p1"], "made", 3)
    f.start(x["cut"])
    assert items.record(x["cut"], x["p1"], "made", 3)["total"] == 3
    services.set_task_status(x["cut"], "paused")
    assert items.record(x["cut"], x["p1"], "made", 2)["total"] == 5
    services.complete_task(x["cut"], {})
    with pytest.raises(ValueError, match="finished"):
        items.record(x["cut"], x["p1"], "made", 1)


def test_a_count_belongs_to_the_role_the_item_has_on_the_task():
    x = _plant()
    f.start(x["cut"])
    with pytest.raises(ValueError, match="made by this task"):
        items.record(x["cut"], x["p1"], "used", 1)                 # the cutting task makes P1, it does not use it
    assert items.record(x["cut"], x["p1"], "scrap", 1)["total"] == 1
    with pytest.raises(ValueError, match="not on the task"):
        items.record(x["cut"], x["sa"], "made", 1)


@pytest.mark.parametrize("qty", [0, -2, 1.5, items.MAX_QTY + 1])
def test_a_count_is_a_whole_number_above_zero(qty):
    x = _plant()
    f.start(x["cut"])
    with pytest.raises(ValueError, match="whole number"):
        items.record(x["cut"], x["p1"], "made", qty)
    assert db.scalar("SELECT COUNT(*) FROM item_movements") == 0


def test_made_scrap_and_used_add_up_per_task_and_per_item_and_scrap_is_not_made():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    items.record(x["cut"], x["p1"], "made", 3)
    items.record(x["cut"], x["p1"], "scrap", 2)
    r = _row(x, "p1")
    assert (r.made, r.scrap, r.used, r.planned) == (9, 2, 0, 10)
    assert items.counts_df([x["cut"]]).set_index("item_id").loc[x["p1"]].to_dict() == {"task_id": x["cut"], "made": 9, "scrap": 2, "used": 0}


def test_using_more_than_was_made_is_allowed_but_reported():
    x = _plant()
    f.start(x["cut"])
    f.start(x["weld"])                                              # (one person is on one task at a time; starting the second pauses the first)
    items.record(x["cut"], x["p1"], "made", 6)
    res = items.record(x["weld"], x["p1"], "used", 4)
    assert res["available"] == 2 and res["total"] == 4
    res = items.record(x["weld"], x["p1"], "used", 5)
    assert res["available"] == -3                                    # warned by the page, not refused
    assert _row(x, "p1").used == 9


# ---------------------------------------------------------------- taking a count back
def test_undo_takes_back_the_latest_count_that_is_still_standing_one_at_a_time():
    x = _plant()
    f.start(x["cut"])
    for q in (4, 3, 2):
        items.record(x["cut"], x["p1"], "made", q)
    assert items.undo_last(x["cut"], x["p1"], "made")["total"] == 7            # the 2 goes
    assert items.undo_last(x["cut"], x["p1"], "made")["total"] == 4            # then the 3, not the 2 again
    assert items.undo_last(x["cut"], x["p1"], "made")["total"] == 0
    with pytest.raises(ValueError, match="no count"):
        items.undo_last(x["cut"], x["p1"], "made")
    assert db.scalar("SELECT COUNT(*) FROM item_movements") == 6                # nothing was deleted: 3 counts and 3 takings back
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE undo_of IS NOT NULL") == 3


def test_two_people_taking_back_the_same_entry_at_the_same_moment_take_it_back_once():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5)
    out = []

    def go():
        try:
            out.append(items.undo_last(x["cut"], x["p1"], "made")["total"])
        except ValueError as ex:
            out.append(str(ex))
    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(isinstance(o, int) for o in out) == 1 and _row(x, "p1").made == 0


def test_counts_entered_at_the_same_moment_all_count():
    x = _plant()
    f.start(x["cut"])
    threads = [threading.Thread(target=lambda: items.record(x["cut"], x["p1"], "made", 1)) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert _row(x, "p1").made == 10


# ---------------------------------------------------------------- finishing
def test_finishing_confirms_the_counts_and_writes_only_the_difference():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    done = services.complete_task(x["cut"], {}, item_final={x["p1"]: 9, x["p2"]: 20})          # counted 6 of P1, confirmed 9; nothing counted of P2, confirmed 20
    assert done and done.item_short == []
    assert (_row(x, "p1").made, _row(x, "p2").made) == (9, 20)
    rows = db.df_fresh("SELECT item_id, qty, note FROM item_movements WHERE note = 'Task finished' ORDER BY item_id")
    assert rows["qty"].tolist() == [3, 20]                                                       # +3 and +20; the first 6 were not written again


def test_finishing_with_fewer_than_counted_takes_the_surplus_back_and_never_goes_below_zero():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 8)
    services.complete_task(x["cut"], {}, item_final={x["p1"]: 7})
    assert _row(x, "p1").made == 7
    assert db.scalar("SELECT MIN(qty) FROM item_movements") == -1


def test_finishing_a_task_that_used_more_than_was_made_says_which_part_is_short():
    x = _plant()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, item_final={x["p1"]: 6, x["p2"]: 20})
    f.start(x["weld"])
    done = services.complete_task(x["weld"], {}, item_final={x["p1"]: 10, x["p2"]: 5, x["sa"]: 5})
    assert done.item_short == [("P1", -4)]
    assert (_row(x, "p1").made, _row(x, "p1").used, _row(x, "sa").made) == (6, 10, 5)


def test_a_finish_without_confirmed_counts_leaves_the_counts_as_they_are():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 4)
    services.complete_task(x["cut"], {})
    assert _row(x, "p1").made == 4


def test_the_label_lists_what_was_made_and_falls_back_to_the_plan():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 7)
    assert services.label_info(x["cut"])["parts"] == "P1-1-J-1 x7\nP2-1-J-1 x20"               # P1 as counted, P2 as planned; each with its scope and job


# ---------------------------------------------------------------- what may not be changed once pieces were counted
def test_counted_items_cannot_be_deleted_changed_in_level_or_taken_off_their_task():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p2"], "made", 1)
    with pytest.raises(ValueError):
        items.delete_item(x["p2"])
    with pytest.raises(ValueError, match="has been counted"):
        services.update_task(x["cut"], "Cut", "", x["dept"], None, None, None, [], [], scope_id=x["scope"], inputs={}, outputs={x["p1"]: 10})
    assert services.update_task(x["cut"], "Cut", "", x["dept"], None, None, None, [], [], scope_id=x["scope"], inputs={}, outputs={x["p1"]: 12, x["p2"]: 25})
    with pytest.raises(ValueError, match="cannot move to another scope"):
        services.update_task(x["cut"], "Cut", "", x["dept"], None, None, None, [], [], scope_id=f.scope(x["job"], "2"))


def test_the_counts_go_with_a_deleted_job_and_stay_with_a_deleted_task():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5)
    services.delete_task(x["cut"])
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE task_id IS NULL") == 1 and _row(x, "p1").made == 5      # the pieces still exist
    services.delete_job(x["job"])
    assert db.scalar("SELECT COUNT(*) FROM item_movements") == 0


def test_the_history_of_an_item_names_the_task_and_the_person():
    x = _plant()
    who = f.employee("ann", name="Ann Lee", dept=x["dept"])
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5, by=who)
    h = items.history(x["p1"]).iloc[0]
    assert (h.kind, h.qty, h.task, h.person) == ("made", 5, "Cut", "Ann Lee")


def test_undo_without_a_kind_takes_back_the_latest_count_of_any_kind_the_item_has_on_the_task():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    items.record(x["cut"], x["p1"], "scrap", 1)
    res = items.undo_last(x["cut"], x["p1"])                     # the scrap was the latest: it goes first
    assert (res["kind"], res["total"]) == ("scrap", 0) and _row(x, "p1").made == 6
    res = items.undo_last(x["cut"], x["p1"])
    assert (res["kind"], res["total"]) == ("made", 0)
    with pytest.raises(ValueError, match="no count"):
        items.undo_last(x["cut"], x["p1"])


def test_the_rule_checks_stay_empty_through_normal_use_and_find_rows_that_break_the_rules():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5)
    items.record(x["cut"], x["p1"], "scrap", 1)
    items.undo_last(x["cut"], x["p1"])
    services.complete_task(x["cut"], {}, item_final={x["p1"]: 4, x["p2"]: 20})
    assert items.violations() == []
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'used', 1)", i=x["p1"], t=x["cut"])      # the cutting task makes P1, it cannot use it
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'scrap', -3)", i=x["p2"], t=x["cut"])    # more taken back than counted
    found = items.violations()
    assert "a count is not on the task's lines, or in the wrong role" in found and "a task has counted a negative quantity of an item" in found
