import threading

import pytest

from merp import db, items, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _scope():
    job = f.job("J-1")
    return job, f.scope(job)


def _id(sc, number):
    return int(db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND lower(part_number) = lower(:n)", s=sc, n=number))


def _need(sc, number):
    return int(db.scalar("SELECT qty_needed FROM scope_items WHERE scope_id = :s AND lower(part_number) = lower(:n)", s=sc, n=number))


def _build(sc):
    """A001 x6 > SA001 x2 > P001 x3 and P002 x1; A001 also takes P009 x4 directly."""
    items.add_under(sc, None, "assembly", [("A001", 6, "Frame")])
    a = _id(sc, "A001")
    items.add_under(sc, a, "subassembly", [("SA001", 2, "Weldment")])
    items.add_under(sc, _id(sc, "SA001"), "part", [("P001", 3, "Base plate"), ("P002", 1, "")])
    items.add_under(sc, a, "part", [("P009", 4, "Loose bracket")])
    return a


# ---------------------------------------------------------------- totals follow the tree
def test_the_quantity_under_a_parent_is_per_one_parent_and_the_totals_are_calculated():
    _, sc = _scope()
    _build(sc)
    assert (_need(sc, "A001"), _need(sc, "SA001"), _need(sc, "P001"), _need(sc, "P002"), _need(sc, "P009")) == (6, 12, 36, 12, 24)
    assert items.violations() == []


def test_changing_the_top_quantity_or_a_quantity_per_one_recalculates_everything_below():
    _, sc = _scope()
    a = _build(sc)
    items.add_under(sc, None, "assembly", [("A001", 10, "")])                                   # the same number at the top again: its quantity changes
    assert (_need(sc, "A001"), _need(sc, "SA001"), _need(sc, "P001")) == (10, 20, 60)
    items.add_under(sc, a, "subassembly", [("SA001", 3, "")])                                   # 3 in one A001 now
    assert (_need(sc, "SA001"), _need(sc, "P001"), _need(sc, "P002")) == (30, 90, 30)
    assert items.violations() == []


def test_a_part_used_in_several_places_adds_up():
    _, sc = _scope()
    _build(sc)
    items.add_under(sc, None, "assembly", [("A002", 4, "")])
    items.add_under(sc, _id(sc, "A002"), "subassembly", [("SA001", 1, "")])                     # SA001 is also in A002
    items.add_under(sc, _id(sc, "A002"), "part", [("P001", 2, "")])                             # and P001 goes straight into A002 too
    assert _need(sc, "SA001") == 12 + 4 and _need(sc, "P001") == 36 + 12 + 8 and _need(sc, "P002") == 12 + 4
    assert items.violations() == []


def test_a_total_above_the_largest_quantity_is_refused_and_nothing_changes():
    _, sc = _scope()
    items.add_under(sc, None, "assembly", [("A001", 900_000, "")])
    a = _id(sc, "A001")
    with pytest.raises(ValueError, match="more than"):
        items.add_under(sc, a, "part", [("P001", 5, "")])
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=sc) == 1 and db.scalar("SELECT COUNT(*) FROM item_components") == 0


# ---------------------------------------------------------------- adding
def test_adding_under_a_parent_can_link_existing_items_and_say_what_changed():
    _, sc = _scope()
    items.add_items(sc, "subassembly", [("SA001", 3, "typed total before")])
    items.add_under(sc, None, "assembly", [("A001", 6, "")])
    res = items.add_under(sc, _id(sc, "A001"), "subassembly", [], {_id(sc, "SA001"): 2})
    assert res["created"] == [] and res["linked"] == 1 and res["changed"] == [("SA001", 3, 12)]     # the typed 3 is replaced by the calculated 12
    assert _need(sc, "SA001") == 12


def test_a_number_the_scope_already_has_is_linked_not_created_again_and_the_level_given_is_ignored():
    _, sc = _scope()
    items.add_items(sc, "part", [("P001", 1, "plate")])
    items.add_under(sc, None, "assembly", [("A001", 2, "")])
    res = items.add_under(sc, _id(sc, "A001"), "subassembly", [("p001", 5, "")])                  # typed in lower case, and as the wrong level
    assert res["created"] == [] and db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=sc) == 2
    assert db.scalar("SELECT level FROM scope_items WHERE id = :i", i=_id(sc, "P001")) == "part"
    assert _need(sc, "P001") == 10


def test_the_level_rule_applies_and_a_refused_add_leaves_nothing_behind():
    _, sc = _scope()
    items.add_under(sc, None, "assembly", [("A001", 1, "")])
    items.add_under(sc, _id(sc, "A001"), "subassembly", [("SA001", 1, "")])
    items.add_under(sc, _id(sc, "SA001"), "part", [("P001", 1, "")])
    before = db.scalar("SELECT COUNT(*) FROM scope_items")
    with pytest.raises(ValueError, match="cannot go into"):
        items.add_under(sc, _id(sc, "SA001"), "subassembly", [("SA002", 1, "")])                  # a sub-assembly into a sub-assembly
    with pytest.raises(ValueError, match="cannot go into"):
        items.add_under(sc, _id(sc, "SA001"), "part", [("NEW", 1, "")], {_id(sc, "A001"): 1})   # an assembly into a sub-assembly: NEW must not stay either
    with pytest.raises(ValueError, match="nothing goes into a part"):
        items.add_under(sc, _id(sc, "P001"), "part", [("X", 1, "")])
    assert db.scalar("SELECT COUNT(*) FROM scope_items") == before and items.violations() == []


def test_an_item_that_is_inside_another_cannot_be_added_at_the_top_too():
    _, sc = _scope()
    _build(sc)
    with pytest.raises(ValueError, match="already goes into another item"):
        items.add_under(sc, None, "part", [("P001", 5, "")])
    assert _need(sc, "P001") == 36


def test_the_parent_must_be_of_the_same_scope():
    job, sc = _scope()
    other = f.scope(job, "2")
    other_a = f.item(other, "AX", 1, "assembly")
    with pytest.raises(ValueError, match="no longer exists"):
        items.add_under(sc, other_a, "part", [("P001", 1, "")])


def test_two_people_adding_the_same_new_number_at_the_same_moment_end_with_one_item():
    _, sc = _scope()
    items.add_under(sc, None, "assembly", [("A001", 1, ""), ("A002", 1, "")])
    errors = []

    def go(parent):
        try:
            items.add_under(sc, _id(sc, parent), "part", [("P001", 2, "")])
        except Exception as ex:                                       # noqa: BLE001
            errors.append(ex)
    threads = [threading.Thread(target=go, args=(p,)) for p in ("A001", "A002", "A001", "A002")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and db.scalar("SELECT COUNT(*) FROM scope_items WHERE part_number = 'P001'") == 1
    assert _need(sc, "P001") == 4 and items.violations() == []


# ---------------------------------------------------------------- the pasted tree
def test_a_pasted_tree_creates_the_levels_from_the_indentation_and_links_them():
    _, sc = _scope()
    nodes, errors = items.parse_tree("A001, 6, Frame\n  SA001, 2, Weldment\n    P001, 3, Base plate\n    P002, 1\n  P009, 4, Loose bracket, part\nA002, 4\n\tSA001, 1\n")
    assert errors == []
    res = items.add_tree(sc, nodes)
    lv = dict(db.df_fresh("SELECT part_number, level FROM scope_items WHERE scope_id = :s", s=sc).itertuples(index=False))
    assert lv == {"A001": "assembly", "SA001": "subassembly", "P001": "part", "P002": "part", "P009": "part", "A002": "assembly"}
    assert sorted(res["created"]) == ["A001", "A002", "P001", "P002", "P009", "SA001"]
    assert (_need(sc, "SA001"), _need(sc, "P001"), _need(sc, "P009")) == (12 + 4, (12 + 4) * 3, 24) and items.violations() == []


def test_pasting_the_same_tree_again_changes_nothing():
    _, sc = _scope()
    nodes, _ = items.parse_tree("A001, 6\n  SA001, 2\n    P001, 3\n")
    items.add_tree(sc, nodes)
    snap = db.df_fresh("SELECT part_number, qty_needed FROM scope_items WHERE scope_id = :s ORDER BY 1", s=sc).values.tolist()
    res = items.add_tree(sc, nodes)
    assert res["created"] == [] and db.df_fresh("SELECT part_number, qty_needed FROM scope_items WHERE scope_id = :s ORDER BY 1", s=sc).values.tolist() == snap
    assert db.scalar("SELECT COUNT(*) FROM item_components") == 2


def test_a_pasted_tree_that_breaks_a_rule_says_which_line_and_adds_nothing():
    _, sc = _scope()
    nodes, _ = items.parse_tree("A001, 6\n  SA001, 2\n    SA002, 1, sub-assembly\n")                # a sub-assembly inside a sub-assembly (written as one)
    with pytest.raises(ValueError, match=r"Line 3: .*cannot go into"):
        items.add_tree(sc, nodes)
    nodes, _ = items.parse_tree("A001, 6\n  SA001, 2\n    P001, 1\n      P002, 1\n")
    with pytest.raises(ValueError, match="Line 4: P002 is too far in"):
        items.add_tree(sc, nodes)
    nodes, _ = items.parse_tree("A001, 6\n  P001, 1, part\nA002, 1\n  P001, 1, sub-assembly\n")
    with pytest.raises(ValueError, match="both a part and a sub-assembly"):
        items.add_tree(sc, nodes)
    assert db.scalar("SELECT COUNT(*) FROM scope_items") == 0


def test_a_pasted_level_word_must_agree_with_what_the_scope_already_has():
    _, sc = _scope()
    f.item(sc, "P001", 1, "part")
    nodes, _ = items.parse_tree("A001, 1\n  P001, 2, part\n")
    items.add_tree(sc, nodes)                                                                       # agrees: fine
    nodes, _ = items.parse_tree("A002, 1\n  P001, 2, sub-assembly\n")
    with pytest.raises(ValueError, match="already in this scope as a part"):
        items.add_tree(sc, nodes)


def test_the_parser_reports_bad_lines():
    assert items.parse_tree("A, 1\n  B, 1\n    C, 1\n   D, 1")[1] == ["Line 4: the indentation does not line up with any line above it."]
    assert "whole number" in items.parse_tree("A, x")[1][0]
    assert items.parse_tree("A, 1\nA, 2")[1] == ["Line 2: A is listed twice at the top."]
    assert items.parse_tree("A, 1\n  B, 1\n  B, 2")[1] == ["Line 3: B is listed twice under A."]
    assert items.parse_tree("  A, 1\nB, 1")[1] == ["Line 2: this line is less indented than the first one."]
    nodes, errors = items.parse_tree("- A001, 2, Frame\n  - SA001, 1\n")                               # bullets are fine
    assert errors == [] and [n["depth"] for n in nodes] == [0, 1] and nodes[0]["desc"] == "Frame"


# ---------------------------------------------------------------- the rows of the tree, editing and deleting
def test_tree_order_lists_each_assembly_with_what_is_inside_it_and_marks_repeats():
    _, sc = _scope()
    _build(sc)
    items.add_under(sc, None, "assembly", [("A002", 4, "")])
    items.add_under(sc, _id(sc, "A002"), "subassembly", [("SA001", 1, "")])
    rows = items.tree_order(items.items_df([sc]), items.links_df([sc]))
    shape = [(r["row"].part_number, r["depth"], r["qty_per"], r["first"]) for r in rows]
    assert shape == [("A001", 0, None, True), ("SA001", 1, 2, True), ("P001", 2, 3, True), ("P002", 2, 1, True), ("P009", 1, 4, True),
                     ("A002", 0, None, True), ("SA001", 1, 1, False), ("P001", 2, 3, False), ("P002", 2, 1, False)]


def test_editing_what_an_item_is_made_of_recalculates_and_a_typed_quantity_on_an_inside_item_is_ignored():
    _, sc = _scope()
    _build(sc)
    sa = _id(sc, "SA001")
    items.save_item(sa, "subassembly", "SA001", "", 999, {_id(sc, "P001"): 5})                      # 999 typed on an item that is inside A001
    assert (_need(sc, "SA001"), _need(sc, "P001")) == (12, 60)                                      # 12 x 5, not 12 x 3
    assert _need(sc, "P002") == 12                                                                  # taken out of SA001: at the top now, keeping the quantity it had
    assert items.parents_of(_id(sc, "P002")) == {}
    assert items.violations() == []
    assert db.scalar("SELECT COUNT(*) FROM item_components WHERE item_id = :i", i=sa) == 1


def test_deleting_an_assembly_leaves_what_was_inside_it_at_the_top_with_the_quantity_it_had():
    _, sc = _scope()
    a = _build(sc)
    items.delete_item(a)
    assert _need(sc, "SA001") == 12 and _need(sc, "P009") == 24
    assert {r["row"].part_number: r["depth"] for r in items.tree_order(items.items_df([sc]), items.links_df([sc]))}["SA001"] == 0
    assert items.violations() == []


def test_the_rule_check_finds_a_total_that_does_not_match_the_tree():
    _, sc = _scope()
    _build(sc)
    db.run("UPDATE scope_items SET qty_needed = 7 WHERE part_number = 'P001'")
    assert "an item inside another has a quantity that does not match the tree" in items.violations()


def test_a_task_can_use_the_tree_items_as_before_and_deleting_the_job_removes_the_tree():
    job, sc = _scope()
    _build(sc)
    dept = f.department()
    f.task(job, dept, "Weld", scope=sc, inputs={_id(sc, "P001"): 36}, outputs={_id(sc, "SA001"): 12})
    services.delete_job(job)
    assert db.scalar("SELECT COUNT(*) FROM scope_items") == 0 and db.scalar("SELECT COUNT(*) FROM item_components") == 0


# ---------------------------------------------------------------- changing the tree from its lines
def test_changing_how_many_go_into_one_parent_recalculates_below_it():
    _, sc = _scope()
    _build(sc)
    changed = items.set_link_qty(_id(sc, "SA001"), _id(sc, "P001"), 5)                         # 5 in one SA001 instead of 3
    assert changed == [("P001", 36, 60)] and _need(sc, "P001") == 60
    changed = items.set_link_qty(_id(sc, "A001"), _id(sc, "SA001"), 1)                         # 1 SA001 in one A001: SA001 6, P001 30, P002 6
    assert sorted(changed) == [("P001", 60, 30), ("P002", 12, 6), ("SA001", 12, 6)] and items.violations() == []


def test_changing_the_quantity_of_an_item_at_the_top_recalculates_everything_below_and_refuses_one_that_is_inside_another():
    _, sc = _scope()
    _build(sc)
    items.set_top_qty(_id(sc, "A001"), 12)
    assert (_need(sc, "A001"), _need(sc, "SA001"), _need(sc, "P001")) == (12, 24, 72)
    with pytest.raises(ValueError, match="calculated from that one"):
        items.set_top_qty(_id(sc, "P001"), 5)
    with pytest.raises(ValueError, match="whole number"):
        items.set_top_qty(_id(sc, "A001"), 0)
    with pytest.raises(ValueError, match="more than"):
        items.set_top_qty(_id(sc, "A001"), 1_000_000)                                           # 1,000,000 x 2 x 3 is over the limit: nothing changes
    assert _need(sc, "A001") == 12 and items.violations() == []


def test_taking_an_item_out_of_one_parent_keeps_it_in_the_scope_and_in_its_other_parents():
    _, sc = _scope()
    _build(sc)
    items.add_under(sc, None, "assembly", [("A002", 4, "")])
    items.add_under(sc, _id(sc, "A002"), "part", [("P001", 2, "")])                            # P001 is in SA001 (36) and straight in A002 (8)
    assert _need(sc, "P001") == 44
    res = items.unlink(_id(sc, "A002"), _id(sc, "P001"))
    assert res == {"number": "P001", "needed": 36, "inside_other": True} and items.parents_of(_id(sc, "P001")) == {_id(sc, "SA001"): 3}
    res = items.unlink(_id(sc, "SA001"), _id(sc, "P001"))                                       # the last parent: at the top, keeping what it had
    assert res == {"number": "P001", "needed": 36, "inside_other": False}
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE part_number = 'P001'") == 1
    with pytest.raises(ValueError, match="not in that item"):
        items.unlink(_id(sc, "SA001"), _id(sc, "P001"))
    assert items.violations() == []


def test_changing_a_line_that_is_not_there_says_so():
    _, sc = _scope()
    a = _build(sc)
    p = _id(sc, "P009")
    with pytest.raises(ValueError, match="no longer exists"):
        items.set_link_qty(999999, p, 2)
    with pytest.raises(ValueError, match="not in that item"):
        items.set_link_qty(_id(sc, "SA001"), p, 2)                                              # P009 is in A001, not in SA001
    assert items.parents_of(p) == {a: 4}
