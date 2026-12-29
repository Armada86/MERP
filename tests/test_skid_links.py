"""A task has a serial number, can make several labels, and each label carries its own parts: voiding a label takes back exactly those parts."""
import pytest

from merp import db, items, label_book, labels, services, skid, util
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")


def _two_labels():
    """A cutting task made 10 P1 and 20 P2 (1 P1 scrapped). Label A carries 6 P1; label B carries 4 P1 and all the P2."""
    x = _plant()
    admin = f.employee("ada", "admin")
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "scrap", 1)
    services.complete_task(x["cut"], {}, by=admin, item_final={x["p1"]: 10, x["p2"]: 20})
    a = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x6", admin)
    b = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x4\nP2-1-J-1 x20", admin)
    return x | {"admin": admin, "a": a, "b": b}


def _stock():
    return {r.part_number: int(r.available) for r in items.stock_df().itertuples()}


def _voided(skid_id):
    return db.scalar("SELECT voided_at IS NOT NULL FROM skids WHERE id = :i", i=int(skid_id))


# ---------------------------------------------------------------- the serial number of a task
def test_a_task_serial_number_is_automatic_and_the_label_prints_it_apart_from_the_name():
    x = _plant()
    assert util.task_code(x["cut"]) == f"TK{x['cut']:06d}" and util.task_code(x["weld"]) != util.task_code(x["cut"])
    info = services.label_info(x["cut"])
    assert info["task_code"] == util.task_code(x["cut"]) and info["task"] == "Cut"
    html, _ = labels.label_html("SK000001", {"job_number": "J-1", "task_code": info["task_code"], "task": "Cut", "parts": "P1 x1"})
    assert f'<span>TASK</span><b>{info["task_code"]}</b>' in html and "<span>TASK NAME</span><b>Cut</b>" in html
    old, _ = labels.label_html("SK000001", {"job_number": "J-1", "task": "Cut", "parts": "P1 x1"})           # without a serial: as before
    assert "<span>TASK</span><b>Cut</b>" in old and "TASK NAME" not in old


def test_the_labels_made_list_and_the_label_show_the_task_serial():
    x = _two_labels()
    row = label_book.labels_df().set_index("code").loc[x["a"]["code"]]
    assert row["what"] == f"{util.task_code(x['cut'])} · Cut"
    assert label_book.skid_fields(int(x["a"]["id"]))["task_code"] == util.task_code(x["cut"])


# ---------------------------------------------------------------- what a label carries
def test_a_label_is_linked_to_the_parts_named_on_it_by_full_code_or_by_part_number_in_the_tasks_scope():
    x = _plant()
    s = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x3\nP2 x5\nSA-1 x2\nP1-1-J-1 x1", None)
    with db.get_engine().connect() as conn:
        ls, unlinked = skid.lines(conn, int(s["id"]))
    assert {(l["code"], l["qty"]) for l in ls} == {("P1-1-J-1", 4), ("P2-1-J-1", 5), ("SA-1-1-J-1", 2)}       # the same part twice adds up
    assert unlinked == []


def test_lines_without_a_quantity_or_with_an_unknown_part_are_kept_as_text_and_reported():
    x = _plant()
    s = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x3\nP2-1-J-1\nZZ-9 x4", None)
    assert sorted(s["unlinked"]) == ["P2-1-J-1", "ZZ-9"]
    with db.get_engine().connect() as conn:
        ls, _ = skid.lines(conn, int(s["id"]))
    assert [(l["code"], l["qty"]) for l in ls] == [("P1-1-J-1", 3)]


def test_a_part_number_of_another_job_is_not_taken_for_this_one():
    x = _plant("J-1")
    y = _plant("J-2")
    s = services.save_skid(x["cut"], x["job"], "P1-1-J-2 x3\nP1 x2", None)                    # J-2's part by full code does not belong to a J-1 label
    with db.get_engine().connect() as conn:
        ls, _ = skid.lines(conn, int(s["id"]))
    assert [(l["item_id"], l["qty"]) for l in ls] == [(x["p1"], 2)] and "P1-1-J-2" in s["unlinked"]
    assert y["p1"] not in [l["item_id"] for l in ls]


def test_printing_a_label_again_replaces_its_links_and_a_voided_label_cannot_be_printed_again():
    x = _two_labels()
    services.save_skid(x["cut"], x["job"], "P1-1-J-1 x5", x["admin"], int(x["a"]["id"]))
    with db.get_engine().connect() as conn:
        assert [(l["code"], l["qty"]) for l in skid.lines(conn, int(x["a"]["id"]))[0]] == [("P1-1-J-1", 5)]
    skid.void(int(x["a"]["id"]), x["admin"])
    with pytest.raises(ValueError, match="voided"):
        services.save_skid(x["cut"], x["job"], "P1-1-J-1 x5", x["admin"], int(x["a"]["id"]))


def test_a_label_that_carries_more_than_was_counted_is_reported():
    x = _two_labels()
    s = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x3", x["admin"])                  # 6 + 4 + 3 = 13 P1 on labels, 10 counted
    assert s["over"] == ["P1-1-J-1 (labels carry 13, counted 10)"]


# ---------------------------------------------------------------- voiding one of several labels
def test_voiding_one_label_takes_back_only_its_parts_and_leaves_the_other_label_and_its_parts():
    x = _two_labels()
    assert _stock() == {"P1": 10, "P2": 20}
    assert skid.void(int(x["a"]["id"]), x["admin"], reason="wrong sheet") is True
    assert _stock() == {"P1": 4, "P2": 20}                                                  # A carried 6 P1; B and its parts untouched
    assert _voided(x["a"]["id"]) and not _voided(x["b"]["id"])
    assert db.scalar("SELECT void_reason FROM skids WHERE id = :i", i=int(x["a"]["id"])) == "wrong sheet"
    skid.void(int(x["b"]["id"]), x["admin"])
    assert _stock().get("P1", 0) == 0 and _stock().get("P2", 0) == 0                        # nothing made is left; the scrapped P1 stays on record (a label carries good parts only)
    assert int(items.stock_df().set_index("part_number").loc["P1", "scrap"]) == 1
    assert items.violations() == []
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE note LIKE 'Label SK%voided: parts taken back%'") == 3


def test_voiding_a_label_can_keep_the_parts():
    x = _two_labels()
    skid.void(int(x["b"]["id"]), x["admin"], parts="keep")
    assert _voided(x["b"]["id"]) and _stock() == {"P1": 10, "P2": 20}


def test_a_label_is_voided_once_so_its_parts_are_not_taken_back_twice():
    x = _two_labels()
    assert skid.void(int(x["a"]["id"]), x["admin"]) is True
    assert skid.void(int(x["a"]["id"]), x["admin"]) is False
    assert _stock()["P1"] == 4
    assert skid.void(999999, x["admin"]) is False


def test_taking_back_never_takes_more_than_the_task_counted_and_the_preview_says_so():
    x = _two_labels()
    services.save_skid(x["cut"], x["job"], "P1-1-J-1 x3", x["admin"])                      # a third label: 13 on labels, 10 counted
    c = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x8", x["admin"])
    pv = skid.preview(int(c["id"]))
    row = pv["parts"].iloc[0]
    assert (int(row["on_label"]), int(row["taken_back"]), int(row["stock"]), int(row["stock_after"])) == (8, 8, 10, 2)
    skid.void(int(x["a"]["id"]), x["admin"])                                                 # 6 back
    skid.void(int(c["id"]), x["admin"])                                                      # asks for 8, only 4 are left of what the task made
    assert _stock().get("P1", 0) == 0 and items.violations() == []


def test_voiding_a_label_whose_parts_were_used_by_a_later_task_is_allowed_and_leaves_negative_stock():
    x = _two_labels()
    f.start(x["weld"])
    items.record(x["weld"], x["p1"], "used", 8)
    pv = skid.preview(int(x["a"]["id"]))
    assert int(pv["parts"].iloc[0]["stock_after"]) == -4                                     # 10 made - 8 used - 6 taken back
    skid.void(int(x["a"]["id"]), x["admin"])
    assert _stock()["P1"] == -4


def test_a_label_made_before_links_existed_is_read_from_its_text_when_it_is_voided():
    x = _plant()
    admin = f.employee("ada", "admin")
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, by=admin, item_final={x["p1"]: 10, x["p2"]: 20})
    old = db.scalar("INSERT INTO skids (code, job_id, task_id, part_numbers) VALUES ('SK000900', :j, :t, 'P1-1-J-1 x10') RETURNING id", j=x["job"], t=x["cut"])
    assert db.scalar("SELECT COUNT(*) FROM skid_items WHERE skid_id = :i", i=old) == 0
    skid.void(int(old), admin)
    assert _stock() == {"P2": 20}


# ---------------------------------------------------------------- deleting a task
def test_deleting_a_task_can_take_back_its_parts_and_void_all_its_labels():
    x = _two_labels()
    services.delete_task(x["cut"], by=x["admin"], parts="take_back", labels="void", reason="duplicate task")
    assert items.stock_df().empty and items.violations() == []
    assert _voided(x["a"]["id"]) and _voided(x["b"]["id"])
    d = db.df_fresh("SELECT detail FROM audit_log WHERE action = 'task.delete'").iloc[0]["detail"]
    assert (d["parts"], d["labels"], d["serial"], sorted(d["labels_voided"])) == ("taken back", "voided", util.task_code(x["cut"]), sorted([x["a"]["code"], x["b"]["code"]]))


def test_deleting_a_task_keeps_its_parts_and_labels_unless_told_otherwise():
    x = _two_labels()
    services.delete_task(x["cut"], by=x["admin"])
    assert _stock() == {"P1": 10, "P2": 20}
    assert not _voided(x["a"]["id"]) and not _voided(x["b"]["id"])


def test_a_wrong_choice_when_deleting_a_task_is_refused_and_deletes_nothing():
    x = _two_labels()
    with pytest.raises(ValueError):
        services.delete_task(x["cut"], by=x["admin"], parts="burn")
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE id = :t", t=x["cut"]) == 1


def test_reopening_with_the_parts_taken_back_leaves_no_label_carrying_parts_that_are_gone():
    x = _two_labels()
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back", labels="void")
    assert items.stock_df().empty and _voided(x["a"]["id"]) and _voided(x["b"]["id"])
    skid.void(int(x["a"]["id"]), x["admin"])                                                 # already voided: nothing happens twice
    assert items.violations() == []
