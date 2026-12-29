"""Reopening a finished task: what happens to the parts it counted and the skid labels it made."""
import pytest

from merp import db, items, label_book, labels, services
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")


def _finished():
    """A cutting task that made 10 P1 (1 more scrapped) and 20 P2, finished, with a label on the skid."""
    x = _plant()
    admin = f.employee("ada", "admin")
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "scrap", 1)
    assert services.complete_task(x["cut"], {}, by=admin, item_final={x["p1"]: 10, x["p2"]: 20})
    skid = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x10\nP2-1-J-1 x20", admin)
    return x | {"admin": admin, "skid": skid}


def _stock():
    return {r.part_number: int(r.available) for r in items.stock_df().itertuples()}


def _skid(x):
    return db.df_fresh("SELECT voided_at, voided_by, void_reason FROM skids WHERE id = :i", i=int(x["skid"]["id"])).iloc[0]


# ---------------------------------------------------------------- the default is what reopening always did: nothing is lost
def test_reopening_keeps_the_parts_and_the_labels_unless_told_otherwise():
    x = _finished()
    assert services.reopen_task(x["cut"], by=x["admin"]) is True
    assert _stock() == {"P1": 10, "P2": 20}                                              # the pieces are still in stock
    assert _skid(x)["voided_at"] is None                                                  # and the label is still valid
    assert len(services.skids_for_task(x["cut"])) == 1


def test_a_reopened_task_that_kept_its_parts_goes_on_from_the_counts_and_does_not_count_twice():
    x = _finished()
    services.reopen_task(x["cut"], by=x["admin"])
    services.set_task_status(x["cut"], "in_progress")
    items.record(x["cut"], x["p1"], "made", 2)                                           # it made 2 more
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 12, x["p2"]: 20})
    assert _stock() == {"P1": 12, "P2": 20}


# ---------------------------------------------------------------- taking the parts back
def test_taking_the_parts_back_cancels_every_count_of_the_task_and_keeps_the_history():
    x = _finished()
    before = db.scalar("SELECT COUNT(*) FROM item_movements")
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back", reason="wrong material")
    assert items.stock_df().empty                                                         # nothing of it is in stock any more
    c = items.counts_df([x["cut"]])
    assert int(c["made"].sum()) == 0 and int(c["scrap"].sum()) == 0
    assert db.scalar("SELECT COUNT(*) FROM item_movements") > before                      # new rows: the old ones stay
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE note LIKE 'Task reopened: counts taken back (wrong material)%'") == 3     # P1 made, P1 scrap, P2 made
    assert items.violations() == []


def test_after_taking_the_parts_back_the_task_is_finished_again_from_zero():
    x = _finished()
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back")
    services.set_task_status(x["cut"], "in_progress")
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 8, x["p2"]: 20})
    assert _stock() == {"P1": 8, "P2": 20}                                               # counted once, not on top of the first time


def test_taking_back_also_returns_the_pieces_a_task_used():
    x = _finished()
    f.start(x["weld"])
    services.complete_task(x["weld"], {}, by=x["admin"], item_final={x["p1"]: 10, x["p2"]: 5, x["sa"]: 5})
    assert _stock() == {"P1": 0, "P2": 15, "SA-1": 5}
    services.reopen_task(x["weld"], by=x["admin"], parts="take_back")
    assert _stock() == {"P1": 10, "P2": 20}                                              # the weld's inputs are back, its SA-1 is gone


def test_the_preview_says_what_taking_the_parts_back_would_leave_even_when_later_tasks_used_them():
    x = _finished()
    f.start(x["weld"])
    items.record(x["weld"], x["p1"], "used", 4)                                          # a later task already took 4 of the 10 P1
    pv = services.reopen_preview(x["cut"])
    row = pv["parts"].set_index("code").loc["P1-1-J-1"]
    assert (int(row["made"]), int(row["scrap"]), int(row["used"]), int(row["stock"]), int(row["stock_after"])) == (10, 1, 0, 6, -4)
    assert list(pv["skids"]["code"]) == [x["skid"]["code"]]
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back")                      # allowed: stock may go below zero, as everywhere else
    assert _stock()["P1"] == -4


# ---------------------------------------------------------------- voiding the labels
def test_voiding_the_labels_keeps_them_in_the_list_marked_and_stops_offering_them_for_printing():
    x = _finished()
    services.reopen_task(x["cut"], by=x["admin"], labels="void", reason="more parts to come")
    s = _skid(x)
    assert s["voided_at"] is not None and int(s["voided_by"]) == x["admin"] and s["void_reason"] == "more parts to come"
    assert services.skids_for_task(x["cut"]) == []                                       # not offered for a reprint
    assert _stock() == {"P1": 10, "P2": 20}                                              # the parts were kept
    df = label_book.labels_df().set_index("code")
    assert bool(df.loc[x["skid"]["code"], "voided"]) is True
    assert label_book.find(x["skid"]["code"])[0] == int(x["skid"]["id"])                  # a scan still finds it (and says it is voided)
    d = label_book.skid_fields(int(x["skid"]["id"]))
    assert d["voided_at"] is not None and d["void_reason"] == "more parts to come" and d["voided_by"] == "Ada"


def test_a_voided_label_prints_a_void_band():
    html, _ = labels.label_html("SK000001", {"job_number": "J", "parts": "P1 x1", "void": True})
    assert "VOIDED · DO NOT USE</div>" in html
    plain, _ = labels.label_html("SK000001", {"job_number": "J", "parts": "P1 x1"})
    assert "VOIDED · DO NOT USE</div>" not in plain


def test_parts_and_labels_are_chosen_separately_and_only_this_tasks_labels_are_voided():
    x = _finished()
    other = services.save_skid(x["weld"], x["job"], "SA-1-1-J-1 x5", x["admin"])           # a label of another task
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back", labels="keep")
    assert _skid(x)["voided_at"] is None and items.stock_df().empty
    services.set_task_status(x["cut"], "in_progress")
    services.complete_task(x["cut"], {}, by=x["admin"])
    services.reopen_task(x["cut"], by=x["admin"], labels="void")
    assert _skid(x)["voided_at"] is not None
    assert db.scalar("SELECT voided_at IS NULL FROM skids WHERE id = :i", i=int(other["id"]))


# ---------------------------------------------------------------- safety
def test_a_wrong_choice_is_refused_and_changes_nothing():
    x = _finished()
    for kw in ({"parts": "delete"}, {"labels": "burn"}):
        with pytest.raises(ValueError):
            services.reopen_task(x["cut"], by=x["admin"], **kw)
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=x["cut"]) == "completed"
    assert _stock() == {"P1": 10, "P2": 20}


def test_a_task_that_is_not_finished_is_not_touched_by_a_reopen():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 3)
    assert services.reopen_task(x["cut"], by=None, parts="take_back", labels="void") is False
    assert _stock() == {"P1": 3}


def test_the_audit_log_says_what_was_kept_and_what_was_taken_back():
    x = _finished()
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back", labels="void", reason="wrong sheet")
    d = db.df_fresh("SELECT detail FROM audit_log WHERE action = 'task.reopen'").iloc[0]["detail"]
    assert (d["parts"], d["counts_taken_back"], d["labels"], d["labels_voided"], d["reason"]) == ("taken back", 3, "voided", [x["skid"]["code"]], "wrong sheet")
