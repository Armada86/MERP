import pytest
from sqlalchemy.exc import IntegrityError

from merp import db, items, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _frame(number="J-1"):
    """A job with a scope holding 2 parts, a sub-assembly and an assembly, with recipes: SA-1 = 2 x P1 + 1 x P2, A-1 = 2 x SA-1 + 4 x P2."""
    job = f.job(number)
    sc = f.scope(job)
    p1, p2 = f.item(sc, "P001", 10, description="Base plate"), f.item(sc, "P002", 20)
    sa = f.item(sc, "SA-01", 5, "subassembly")
    a = f.item(sc, "A-1", 1, "assembly")
    items.save_item(sa, "subassembly", "SA-01", "", 5, {p1: 2, p2: 1})
    items.save_item(a, "assembly", "A-1", "", 1, {sa: 2, p2: 4})
    return dict(job=job, scope=sc, p1=p1, p2=p2, sa=sa, a=a, dept=f.department("Welding " + number))


# ---------------------------------------------------------------- typing the list
def test_lines_can_be_separated_by_commas_semicolons_or_tabs_and_the_description_is_optional():
    rows, errors = items.parse_item_lines("P001, 10, Base plate\nP002;20\n\nP003\t30\tSide bracket, left\n")
    assert errors == []
    assert rows == [("P001", 10, "Base plate"), ("P002", 20, ""), ("P003", 30, "Side bracket, left")]


@pytest.mark.parametrize("line,word", [("P001", "quantity"), ("P001, 0", "quantity"), ("P001, ten", "quantity"), ("P001, 2.5", "quantity"),
                                       ("P001, -3", "quantity"), ("P001, 99999999", "quantity"), (", 5", "no part number"), ("x" * 61 + ", 5", "too long")])
def test_a_bad_line_is_reported_with_its_line_number(line, word):
    rows, errors = items.parse_item_lines("OK-1, 1\n" + line)
    assert rows == [("OK-1", 1, "")] and len(errors) == 1 and errors[0].startswith("Line 2") and word in errors[0]


def test_the_same_part_number_twice_in_one_list_is_refused_whatever_its_case():
    rows, errors = items.parse_item_lines("P001, 1\np001, 2")
    assert len(rows) == 1 and "listed twice" in errors[0]


# ---------------------------------------------------------------- items of a scope
def test_items_are_added_to_a_scope_and_a_part_number_is_unique_in_it_but_not_between_scopes():
    job = f.job()
    s1, s2 = f.scope(job, "1"), f.scope(job, "2")
    assert items.add_items(s1, "part", [("P001", 10, "Base"), ("P002", 20, "")]) == 2
    items.add_items(s2, "part", [("P001", 3, "Same number, other scope")])
    with pytest.raises(ValueError, match="Already in this scope: p001"):
        items.add_items(s1, "part", [("p001", 5, ""), ("P003", 1, "")])
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=s1) == 2        # all or none: P003 was not added either
    with pytest.raises(IntegrityError):                                                         # the database refuses what the check missed
        db.run("INSERT INTO scope_items (scope_id, level, part_number, qty_needed) VALUES (:s, 'part', 'P001', 1)", s=s1)


@pytest.mark.parametrize("qty", [0, -1, 1.5, items.MAX_QTY + 1])
def test_a_quantity_must_be_a_whole_number_above_zero(qty):
    sc = f.scope(f.job())
    with pytest.raises(ValueError, match="whole number"):
        items.add_items(sc, "part", [("P001", qty, "")])


def test_items_are_listed_parts_first_with_their_recipe_and_what_the_tasks_plan_to_make():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Laser", scope=x["scope"], outputs={x["p1"]: 6})
    f.task(x["job"], x["dept"], "Laser 2", scope=x["scope"], outputs={x["p1"]: 4})
    df = items.items_df([x["scope"]])
    assert df["part_number"].tolist() == ["P001", "P002", "SA-01", "A-1"]                      # parts, then sub-assemblies, then assemblies
    row = df.set_index("part_number")
    assert row.loc["P001", "planned"] == 10 and row.loc["P002", "planned"] == 0
    assert row.loc["SA-01", "made_of"] == "2 × P001, 1 × P002" and row.loc["A-1", "made_of"] == "4 × P002, 2 × SA-01"
    assert items.planned_elsewhere(x["scope"], t) == {x["p1"]: 4}                              # what the editor of task t starts from


# ---------------------------------------------------------------- recipes
def test_a_recipe_only_takes_items_of_a_lower_level_from_the_same_scope():
    x = _frame()
    other = f.item(f.scope(x["job"], "2"), "P-OTHER", 1)
    with pytest.raises(ValueError, match="cannot go into"):
        items.save_item(x["sa"], "subassembly", "SA-01", "", 5, {x["a"]: 1})                    # an assembly into a sub-assembly
    with pytest.raises(ValueError, match="cannot go into"):
        items.save_item(x["sa"], "subassembly", "SA-01", "", 5, {x["sa"]: 1})                   # itself
    with pytest.raises(ValueError, match="same scope"):
        items.save_item(x["sa"], "subassembly", "SA-01", "", 5, {other: 1})
    with pytest.raises(ValueError, match="A part has no recipe"):
        items.save_item(x["p1"], "part", "P001", "", 10, {x["p2"]: 1})
    assert items.components_of(x["sa"]) == {x["p1"]: 2, x["p2"]: 1}                            # every refusal left the recipe as it was
    assert items.violations() == []


def test_saving_an_item_replaces_its_recipe_and_can_rename_it():
    x = _frame()
    items.save_item(x["sa"], "subassembly", "SA-01B", "welded", 7, {x["p1"]: 3})
    assert items.components_of(x["sa"]) == {x["p1"]: 3}
    r = db.df_fresh("SELECT part_number, description, qty_needed FROM scope_items WHERE id = :i", i=x["sa"]).iloc[0]
    assert (r.part_number, r.description) == ("SA-01B", "welded")
    assert r.qty_needed == 2                                      # the 7 typed is ignored: SA-01 goes into an assembly, so its quantity is calculated from that


def test_the_level_of_an_item_that_is_in_a_recipe_or_a_task_cannot_change():
    x = _frame()
    with pytest.raises(ValueError, match="level cannot change"):
        items.save_item(x["p1"], "subassembly", "P001", "", 10, {})                             # P001 is in SA-01's recipe
    free = f.item(x["scope"], "FREE", 1)
    items.save_item(free, "subassembly", "FREE", "", 1, {x["p1"]: 1})                           # an unused item can change level
    f.task(x["job"], x["dept"], "T", scope=x["scope"], outputs={free: 1})
    with pytest.raises(ValueError, match="level cannot change"):
        items.save_item(free, "assembly", "FREE", "", 1, {})


def test_what_a_recipe_asks_for_is_added_up_over_the_outputs():
    x = _frame()
    assert items.recipe_inputs({x["sa"]: 5}) == {x["p1"]: 10, x["p2"]: 5}
    assert items.recipe_inputs({x["sa"]: 5, x["a"]: 1}) == {x["p1"]: 10, x["p2"]: 9, x["sa"]: 2}      # A-1 also needs 4 x P002 and 2 x SA-01
    assert items.recipe_inputs({x["p1"]: 3}) == {} and items.recipe_inputs({}) == {}


def test_an_item_cannot_be_deleted_while_something_uses_it_and_the_message_says_where():
    x = _frame()
    f.task(x["job"], x["dept"], "Weld", scope=x["scope"], inputs={x["p1"]: 10}, outputs={x["sa"]: 5})
    with pytest.raises(ValueError, match=r"SA-01.*Weld|Weld.*SA-01"):
        items.delete_item(x["p1"])
    with pytest.raises(ValueError, match="Weld"):
        items.delete_item(x["sa"])
    items.delete_item(x["a"])                                                                    # nothing uses A-1: gone, with its own recipe
    assert db.scalar("SELECT COUNT(*) FROM item_components WHERE item_id = :i", i=x["a"]) == 0
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=x["a"]) == 0


# ---------------------------------------------------------------- what a task makes and uses
def test_a_task_makes_and_uses_items_of_its_scope_and_the_lines_are_replaced_on_edit():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Weld", scope=x["scope"], inputs={x["p1"]: 10, x["p2"]: 5}, outputs={x["sa"]: 5})
    assert items.task_io(t) == ({x["p1"]: 10, x["p2"]: 5}, {x["sa"]: 5})
    assert services.update_task(t, "Weld", "", x["dept"], None, None, None, [], [], scope_id=x["scope"], inputs={x["p1"]: 4}, outputs={x["sa"]: 2})
    assert items.task_io(t) == ({x["p1"]: 4}, {x["sa"]: 2})
    assert services.update_task(t, "Weld", "", x["dept"], None, None, None, [], [], scope_id=x["scope"])      # no lines given: unchanged
    assert items.task_io(t) == ({x["p1"]: 4}, {x["sa"]: 2})
    tio = items.task_items_df([t])
    assert items.io_text(tio, t, "output") == "2 × SA-01" and items.io_text(tio, t, "input") == "4 × P001"


def test_the_rules_for_what_a_task_makes_and_uses():
    x = _frame()
    other = f.item(f.scope(x["job"], "2"), "P-OTHER", 1)
    job, dept, sc = x["job"], x["dept"], x["scope"]
    with pytest.raises(ValueError, match="scope"):
        f.task(job, dept, "No scope", outputs={x["p1"]: 1})                                       # a task with no scope has no items
    with pytest.raises(ValueError, match="not in this task's scope"):
        f.task(job, dept, "Wrong scope", scope=sc, outputs={other: 1})
    with pytest.raises(ValueError, match="both used and made"):
        f.task(job, dept, "Both", scope=sc, inputs={x["p1"]: 1}, outputs={x["p1"]: 1})
    with pytest.raises(ValueError, match="lower level into a higher"):
        f.task(job, dept, "Backwards", scope=sc, inputs={x["sa"]: 1}, outputs={x["p1"]: 1})        # sub-assembly -> part
    with pytest.raises(ValueError, match="lower level into a higher"):
        f.task(job, dept, "Sideways", scope=sc, inputs={x["p1"]: 1}, outputs={x["p2"]: 1})        # part -> part
    with pytest.raises(ValueError, match="whole number"):
        f.task(job, dept, "Zero", scope=sc, outputs={x["p1"]: 0})
    assert db.scalar("SELECT COUNT(*) FROM tasks") == 0 and db.scalar("SELECT COUNT(*) FROM task_items") == 0        # a refused task is not half-made
    f.task(job, dept, "Raw to parts", scope=sc, outputs={x["p1"]: 10})                            # raw material -> parts: only outputs
    f.task(job, dept, "Parts + loose parts to assembly", scope=sc, inputs={x["sa"]: 2, x["p2"]: 4}, outputs={x["a"]: 1})
    assert items.violations() == []


def test_moving_a_task_to_another_scope_empties_its_lines_and_giving_none_clears_them():
    x = _frame()
    sc2 = f.scope(x["job"], "2")
    t = f.task(x["job"], x["dept"], "Cut", scope=x["scope"], outputs={x["p1"]: 10})
    services.update_task(t, "Cut", "", x["dept"], None, None, None, [], [], scope_id=sc2)
    assert items.task_io(t) == ({}, {})
    t2 = f.task(x["job"], x["dept"], "Cut 2", scope=x["scope"], outputs={x["p1"]: 3})
    services.update_task(t2, "Cut 2", "", x["dept"], None, None, None, [], [], scope_id=x["scope"], inputs={}, outputs={})
    assert items.task_io(t2) == ({}, {})


def test_deleting_a_scope_keeps_its_tasks_and_deleting_a_job_removes_everything_without_error():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Weld", scope=x["scope"], inputs={x["p1"]: 10}, outputs={x["sa"]: 5})
    services.delete_scope(x["scope"])
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE id = :t AND scope_id IS NULL", t=t) == 1
    assert db.scalar("SELECT COUNT(*) FROM scope_items") == 0 and db.scalar("SELECT COUNT(*) FROM task_items") == 0
    y = _frame("J-2")
    f.task(y["job"], y["dept"], "Weld", scope=y["scope"], inputs={y["p1"]: 10}, outputs={y["sa"]: 5})
    services.delete_job(y["job"])
    assert [db.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("scope_items", "item_components", "task_items")] == [0, 0, 0]
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE job_id = :j", j=y["job"]) == 0


def test_the_label_starts_from_what_the_task_made():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Laser", scope=x["scope"], outputs={x["p1"]: 6, x["p2"]: 20})
    assert services.label_info(t)["parts"] == "P001-1-J-1 x6\nP002-1-J-1 x20"
    assert services.label_info(f.task(x["job"], x["dept"], "Nothing"))["parts"] == ""


def test_the_rule_checks_catch_a_row_that_gets_past_the_service():
    x = _frame()
    t = f.task(x["job"], x["dept"], "T", scope=x["scope"])
    other = f.item(f.scope(x["job"], "2"), "ELSEWHERE", 1)
    db.run("INSERT INTO task_items (task_id, item_id, role, qty) VALUES (:t, :i, 'output', 1)", t=t, i=other)
    assert items.violations() == ["a task has items of another scope than its own"]
    db.run("DELETE FROM task_items")
    db.run("UPDATE scope_items SET level = 'part' WHERE id = :i", i=x["sa"])                      # SA-01 becomes a part but is still in A-1's recipe and has its own
    assert "a recipe uses an item of the same or a higher level" in items.violations()


# ---------------------------------------------------------------- deleting several items together
def test_several_items_are_deleted_together_and_what_was_inside_them_stays_at_the_top_with_its_quantity():
    x = _frame()
    gone = items.delete_items([x["a"], x["sa"]])                                                  # the assembly and the sub-assembly it holds, in one go
    assert gone == ["A-1", "SA-01"]
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=x["scope"]) == 2
    assert db.scalar("SELECT COUNT(*) FROM item_components WHERE scope_id = :s", s=x["scope"]) == 0   # their recipes went with them
    assert db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=x["p1"]) == 4         # what was inside is at the top with the quantity it had: 2 SA-01 x 2
    assert db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=x["p2"]) == 6         # 2 SA-01 x 1 + 4 in A-1
    assert items.violations() == []


def test_one_stuck_item_stops_the_whole_delete_and_each_stuck_item_is_named_with_its_reason():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Weld", scope=x["scope"], inputs={x["p1"]: 10}, outputs={})
    with pytest.raises(ValueError) as e:
        items.delete_items([x["a"], x["p1"], x["p2"]])
    msg = str(e.value)
    assert msg.startswith("Nothing was deleted.") and "P001: it is still used in the recipe of SA-01 and in the tasks 1. Weld" in msg
    assert "P002" in msg and "the recipe of SA-01" in msg                                        # SA-01 is not being deleted and still needs P002
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=x["scope"]) == 4  # nothing at all went, not even A-1
    assert t


def test_a_recipe_that_uses_an_item_does_not_stop_the_delete_when_that_recipe_goes_too():
    x = _frame()
    assert items.delete_blockers([x["sa"]]) == ["SA-01: it is still used in the recipe of A-1"]
    assert items.delete_blockers([x["sa"], x["a"]]) == []
    assert items.delete_blockers([]) == []


def test_counted_pieces_stop_a_delete_with_a_sentence_that_says_how_to_take_them_back():
    x = _frame()
    t = f.task(x["job"], x["dept"], "Cut", scope=x["scope"], inputs={}, outputs={x["p1"]: 10})
    f.start(t)
    items.record(t, x["p1"], "made", 4)
    why = items.delete_blockers([x["p1"]])
    assert len(why) == 1 and "pieces of it have been counted" in why[0]
    with pytest.raises(ValueError, match="Undo in Count pieces"):
        items.delete_items([x["p1"]])
    db.run("DELETE FROM task_items WHERE item_id = :i", i=x["p1"])                              # (a task whose lines are gone: only the counts are left)
    db.run("DELETE FROM item_components WHERE component_id = :i", i=x["p1"])
    assert items.delete_blockers([x["p1"]]) == ["P001: pieces of it have been counted (made, used or scrapped)"]
    with pytest.raises(ValueError, match="have been counted"):
        items.delete_item(x["p1"])


def test_deleting_items_is_one_audit_record_each_and_an_empty_list_does_nothing():
    x = _frame()
    assert items.delete_items([]) == []
    items.delete_items([x["a"]])
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'item.delete'") == 1


# ---------------------------------------------------------------- an administrator can delete items together with their history
def _counted_item():
    """A loose part that a task makes and has counted a piece of: the task, a counted entry and a label link all hang on it."""
    x = _frame()
    free = f.item(x["scope"], "FREE", 5)
    t = f.task(x["job"], x["dept"], "Cut", scope=x["scope"], inputs={}, outputs={free: 5})
    f.start(t)
    items.record(t, free, "made", 3)
    return x, free, t


def test_an_administrator_can_erase_the_counted_history_with_the_items_and_the_task_stays():
    x, free, t = _counted_item()
    boss = f.employee("boss", "admin", dept=None, shop_floor=False)
    assert items.delete_blockers([free])                                                          # (refused as before without the history)
    assert items.delete_blockers([free], erase_history=True) == []
    assert items.history_summary([free]) == {"counts": 1, "task_lines": 1, "labels": 0}
    assert items.delete_items([free], erase_history=True, by=boss) == ["FREE"]
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=free) == 0
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE item_id = :i", i=free) == 0
    assert db.scalar("SELECT COUNT(*) FROM task_items WHERE item_id = :i", i=free) == 0
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE id = :t", t=t) == 1                       # the task itself is not touched
    assert items.violations() == []
    rec = db.df_fresh("SELECT detail FROM audit_log WHERE action = 'item.delete' ORDER BY id DESC LIMIT 1").iloc[0]["detail"]
    assert rec["part_number"] == "FREE" and rec["history_erased"] == {"counts": 1, "task_lines": 1}


def test_only_an_administrator_can_erase_history_and_nothing_goes_when_somebody_else_tries():
    x, free, t = _counted_item()
    sue = f.employee("sue", "supervisor", dept=x["dept"])
    for who in (sue, None):
        with pytest.raises(ValueError, match="Only an administrator"):
            items.delete_items([free], erase_history=True, by=who)
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=free) == 1
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE item_id = :i", i=free) == 1


def test_erasing_history_does_not_let_an_item_go_while_the_recipe_of_another_item_needs_it():
    x = _frame()
    boss = f.employee("boss", "admin", dept=None, shop_floor=False)
    with pytest.raises(ValueError, match="recipe of SA-01"):
        items.delete_items([x["p1"]], erase_history=True, by=boss)                               # SA-01 is not being deleted and needs P001
    assert items.delete_items([x["a"], x["sa"], x["p1"]], erase_history=True, by=boss) == ["A-1", "P001", "SA-01"]
