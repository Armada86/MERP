"""Manufacturing steps: the list of steps, the route of an item, the step of a task, and what counts as 'made' when an item has several steps."""
import pytest

from merp import db, items, labels, services, skid, steps
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")


def _routed():
    """P1 goes through laser then machining. 'Cut' is the laser task, a new 'Machine' task is the machining task; both make P1 (10 needed)."""
    x = _plant()
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=x["cut"])
    mach = f.task(x["job"], x["dept"], "Machine", scope=x["scope"], outputs={x["p1"]: 10})
    db.run("UPDATE tasks SET step = 'M' WHERE id = :t", t=mach)
    steps.set_route(x["p1"], ["L", "M"])
    return x | {"mach": mach, "admin": f.employee("ada", "admin")}


def _made(item):
    return int(items.items_df([db.scalar("SELECT scope_id FROM scope_items WHERE id = :i", i=item)]).set_index("id").loc[item, "made"])


# ---------------------------------------------------------------- the list of steps and the route of an item
def test_the_twelve_steps_are_there_from_the_start_with_their_letters():
    got = {r.letter: r.name for r in steps.steps_df().itertuples()}
    assert got == {"J": "Water jet", "L": "Laser", "B": "Beam cut (plasma)", "R": "Router", "M": "Machining", "F": "Finishing", "T": "Patina",
                   "P": "Painting", "W": "Welding", "N": "Fitting", "C": "Rolling", "K": "Press brake"}
    assert list(steps.steps_df()["letter"]) == list("JLBRMFTPWNCK")                        # in the order they were given


def test_clicking_letters_builds_the_route_in_the_order_clicked_and_a_second_click_takes_one_out():
    x = _plant()
    assert steps.toggle(x["p1"], "L") == ["L"]
    assert steps.toggle(x["p1"], "M") == ["L", "M"]
    assert steps.toggle(x["p1"], "f") == ["L", "M", "F"]                                    # (a lower-case letter is the same step)
    assert steps.toggle(x["p1"], "L") == ["M", "F"]                                         # taking one out keeps the order of the others
    assert steps.toggle(x["p1"], "L") == ["M", "F", "L"]                                    # and putting it back adds it at the end
    assert steps.routes([x["p1"], x["p2"]]) == {x["p1"]: ["M", "F", "L"]}


def test_a_route_cannot_repeat_a_step_or_use_an_unknown_or_switched_off_step():
    x = _plant()
    with pytest.raises(ValueError, match="only once"):
        steps.set_route(x["p1"], ["L", "L"])
    with pytest.raises(ValueError, match="Unknown"):
        steps.set_route(x["p1"], ["Z"])
    steps.save_step("M", "Machining", active=False)
    with pytest.raises(ValueError, match="Unknown or switched-off"):
        steps.set_route(x["p1"], ["M"])
    steps.save_step("M", "Machining", active=True)
    assert steps.set_route(x["p1"], ["M"]) == ["M"]


def test_steps_can_be_added_and_renamed_but_a_letter_is_one_or_two_letters():
    steps.save_step("Q", "Quality check")
    assert steps.names()["Q"] == "Quality check"
    steps.save_step("q", "QC")
    assert steps.names()["Q"] == "QC"
    for bad in ("", "ABC", "1", "é", "A1", "A B", "É"):
        with pytest.raises(ValueError):
            steps.save_step(bad, "x")
    with pytest.raises(ValueError):
        steps.save_step("X", "  ")


def test_a_department_called_like_a_step_suggests_that_step():
    assert steps.suggest("Laser") == "L" and steps.suggest("welding") == "W" and steps.suggest("Painting dept") == "P"
    assert steps.suggest("Office") is None and steps.suggest("") is None


# ---------------------------------------------------------------- the step of a task
def test_a_task_has_a_step_that_can_change_until_pieces_are_counted_on_it():
    x = _plant()
    t = services.add_task(x["job"], "Laser job", "", x["dept"], None, None, None, [], [], scope_id=x["scope"], step="l")
    assert db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "L"
    with pytest.raises(ValueError, match="no step"):
        services.add_task(x["job"], "Bad", "", x["dept"], None, None, None, [], [], step="Z")
    args = dict(name="Laser job", description="", department_id=x["dept"], start_date=None, due_date=None, est_hours=None, materials=[], scope_id=x["scope"])
    assert services.update_task(t, **args) is True and db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "L"      # left out: unchanged
    assert services.update_task(t, **args, step="M") is True and db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "M"
    assert services.update_task(t, **args, step=None) is True and db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) is None
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=x["cut"])
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 1)
    with pytest.raises(ValueError, match="step cannot change"):
        services.update_task(x["cut"], "Cut", "", x["dept"], None, None, None, [], scope_id=x["scope"], step="M")


# ---------------------------------------------------------------- counting at the steps of a route
def test_pieces_counted_before_the_last_step_are_through_step_not_made_and_not_in_stock():
    x = _routed()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)                                              # laser: not the last step of L > M
    assert db.scalar("SELECT kind FROM item_movements WHERE task_id = :t", t=x["cut"]) == "step"
    assert db.scalar("SELECT step FROM item_movements WHERE task_id = :t", t=x["cut"]) == "L"
    assert _made(x["p1"]) == 0                                                              # not made yet: it still has machining to go
    with db.get_engine().connect() as conn:
        assert items.available(conn, x["p1"]) == 0
    c = items.counts_df([x["cut"]]).set_index("item_id")
    assert int(c.loc[x["p1"], "made"]) == 6                                                 # but the laser task has counted 6 as its own
    f.start(x["mach"])
    r = items.record(x["mach"], x["p1"], "made", 4)                                          # machining is the last step: made, in stock
    assert db.scalar("SELECT kind FROM item_movements WHERE task_id = :t", t=x["mach"]) == "made"
    assert _made(x["p1"]) == 4 and r["available"] == 4
    assert items.violations() == []


def test_an_item_without_a_route_or_a_task_without_a_step_counts_made_as_before():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p2"], "made", 3)
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=x["cut"])                          # the task has a step, the item has no route
    items.record(x["cut"], x["p2"], "made", 2)
    steps.set_route(x["p1"], ["M", "F"])                                                    # the route does not include the task's step L
    items.record(x["cut"], x["p1"], "made", 5)
    assert set(db.df_fresh("SELECT DISTINCT kind FROM item_movements")["kind"]) == {"made"}


def test_finishing_a_task_counts_its_pieces_through_step_or_made_by_the_same_rule():
    x = _routed()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 10, x["p2"]: 20})
    assert _made(x["p1"]) == 0 and _made(x["p2"]) == 20
    assert int(items.counts_df([x["cut"]]).set_index("item_id").loc[x["p1"], "made"]) == 10
    f.start(x["mach"])
    services.complete_task(x["mach"], {}, by=x["admin"], item_final={x["p1"]: 9})
    assert _made(x["p1"]) == 9
    assert items.violations() == []


def test_a_correction_at_the_finish_that_lowers_a_through_step_count_is_written_against_it():
    x = _routed()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 10)
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 7, x["p2"]: 20})
    assert int(items.counts_df([x["cut"]]).set_index("item_id").loc[x["p1"], "made"]) == 7
    assert int(db.scalar("SELECT SUM(qty) FROM item_movements WHERE task_id = :t AND item_id = :i AND kind = 'made'", t=x["cut"], i=x["p1"]) or 0) == 0
    assert items.violations() == []


def test_taking_back_a_count_works_for_a_through_step_count_too():
    x = _routed()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    items.record(x["cut"], x["p1"], "made", 2)
    assert items.undo_last(x["cut"], x["p1"], "made")["total"] == 6
    assert items.undo_last(x["cut"], x["p1"])["total"] == 0
    assert items.violations() == []


def test_the_route_of_an_item_cannot_change_while_pieces_are_counted_through_its_steps():
    x = _routed()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    with pytest.raises(ValueError, match="route cannot change"):
        steps.set_route(x["p1"], ["L"])
    items.undo_last(x["cut"], x["p1"])
    assert steps.set_route(x["p1"], ["L"]) == ["L"]                                          # nothing counted through the steps any more


# ---------------------------------------------------------------- undoing a task or a label whose pieces are still on their route
def test_reopening_with_the_counts_taken_back_does_not_take_stock_for_pieces_that_were_never_in_it():
    x = _routed()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 10, x["p2"]: 20})
    pv = services.reopen_task and services.reopen_preview(x["cut"])
    row = pv["parts"].set_index("code").loc["P1-1-J-1"]
    assert (int(row["made"]), int(row["stock"]), int(row["stock_after"])) == (10, 0, 0)       # 10 counted, none of it in stock, so nothing comes off the stock
    services.reopen_task(x["cut"], by=x["admin"], parts="take_back")
    assert int(items.counts_df([x["cut"]]).set_index("item_id").loc[x["p1"], "made"]) == 0
    assert items.violations() == []


def test_voiding_the_label_of_a_step_takes_back_its_through_step_pieces_and_leaves_the_stock_alone():
    x = _routed()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, by=x["admin"], item_final={x["p1"]: 10, x["p2"]: 20})
    s = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x10\nP2-1-J-1 x20", x["admin"])
    assert db.scalar("SELECT step FROM skids WHERE id = :i", i=int(s["id"])) == "L"          # the label carries the task's step
    pv = skid.preview(int(s["id"]))["parts"].set_index("code")
    assert (int(pv.loc["P1-1-J-1", "taken_back"]), int(pv.loc["P1-1-J-1", "stock_after"]), int(pv.loc["P2-1-J-1", "stock_after"])) == (10, 0, 0)
    skid.void(int(s["id"]), x["admin"])
    assert int(items.counts_df([x["cut"]])["made"].sum()) == 0 and _made(x["p2"]) == 0
    assert items.violations() == []


# ---------------------------------------------------------------- the label
def test_the_label_prints_the_step_letter_big_and_a_label_without_a_step_is_as_before():
    html, _ = labels.label_html("SK000001", {"job_number": "J-1", "step": "l", "step_name": "Laser", "parts": "P1 x1"})
    assert '<div class="stage"' in html and "<b>L</b><small>Laser</small>" in html
    plain, _ = labels.label_html("SK000001", {"job_number": "J-1", "parts": "P1 x1"})
    assert 'class="stage"' not in plain and 'class="job">' in plain


def test_a_label_takes_the_tasks_step_or_the_one_given_and_a_reprint_keeps_it():
    x = _routed()
    a = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x1", None)
    b = services.save_skid(x["cut"], x["job"], "P1-1-J-1 x1", None, step="F")
    assert db.scalar("SELECT step FROM skids WHERE id = :i", i=int(a["id"])) == "L" and db.scalar("SELECT step FROM skids WHERE id = :i", i=int(b["id"])) == "F"
    services.save_skid(x["cut"], x["job"], "P1-1-J-1 x2", None, int(b["id"]))
    assert db.scalar("SELECT step FROM skids WHERE id = :i", i=int(b["id"])) == "F"
    assert services.label_info(x["cut"])["step"] == "L"



def test_set_routes_saves_several_items_together_and_counts_the_changed_ones():
    x = _plant()
    assert steps.set_routes({x["p1"]: ["L", "M"], x["p2"]: ["F"]}) == 2
    assert steps.routes([x["p1"], x["p2"]]) == {x["p1"]: ["L", "M"], x["p2"]: ["F"]}
    assert steps.set_routes({x["p1"]: ["L", "M"], x["p2"]: []}) == 1                        # P1 as it was does not count, P2 is cleared
    assert steps.routes([x["p1"], x["p2"]]) == {x["p1"]: ["L", "M"]}
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'item.steps'") == 3     # one audit record per change


def test_set_routes_is_all_or_none_one_refused_item_stops_the_save():
    x = _routed()                                                                           # P1 has pieces through its steps: locked
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty, step) VALUES (:i, :t, 'step', 4, 'L')", i=x["p1"], t=x["cut"])
    assert steps.locked([x["p1"], x["p2"]]) == {x["p1"]}
    with pytest.raises(ValueError, match="route cannot change"):
        steps.set_routes({x["p2"]: ["F"], x["p1"]: ["F"]})
    assert steps.routes([x["p1"], x["p2"]]) == {x["p1"]: ["L", "M"]}                       # P2 was not saved either
    with pytest.raises(ValueError, match="Unknown or switched-off"):
        steps.set_routes({x["p2"]: ["Z"]})
    with pytest.raises(ValueError, match="only once"):
        steps.set_routes({x["p2"]: ["L", "L"]})
    with pytest.raises(ValueError, match="no longer exists"):
        steps.set_routes({999999: ["L"]})


# ---------------------------------------------------------------- Materials: pieces between steps are listed too
def test_pieces_counted_before_the_last_step_are_listed_as_in_process_not_missing():
    """The laser task made 6 of a part that still has machining to go: they are not in stock yet, but they must show in Materials (as in process)."""
    from screens import stock_ui
    x = _routed()
    assert items.stock_df().empty
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 6)
    d = items.stock_df().set_index("id")
    assert list(d.index) == [x["p1"]]                                                       # listed, though nothing is made or in stock
    r = d.loc[x["p1"]]
    assert (int(r["in_process"]), int(r["made"]), int(r["available"]), r["progress"]) == (6, 0, 0, "L 6")
    assert stock_ui.level_counts(items.stock_df())["part"] == 1 and "In process" in stock_ui._status(r)
    f.start(x["mach"])
    items.record(x["mach"], x["p1"], "made", 4)                                              # machining made 4 of them: 4 in stock, 2 still waiting for machining
    r = items.stock_df().set_index("id").loc[x["p1"]]
    assert (int(r["in_process"]), int(r["made"]), int(r["available"]), r["progress"]) == (2, 4, 4, "L 6 · M 4")
    assert "In stock" in stock_ui._status(r)
    assert items.violations() == []


def test_an_item_with_no_route_has_nothing_in_process():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5)
    r = items.stock_df().set_index("id").loc[x["p1"]]
    assert (int(r["in_process"]), int(r["made"]), r["progress"]) == (0, 5, "")


# ---------------------------------------------------------------- a step's letter can be two letters
def test_a_step_can_have_two_letters_in_a_route_on_a_task_and_on_the_label():
    x = _plant()
    steps.save_step("pb", "Powder bake")                                                    # (typed in lower case: it is the same step in capitals)
    assert steps.names()["PB"] == "Powder bake" and "PB" in steps.steps_df()["letter"].tolist()
    assert steps.set_route(x["p1"], ["L", "PB", "F"]) == ["L", "PB", "F"]
    assert steps.toggle(x["p1"], "pb") == ["L", "F"] and steps.toggle(x["p1"], "PB") == ["L", "F", "PB"]
    assert steps.route_text(steps.routes([x["p1"]])[x["p1"]]) == "L › F › PB"
    db.run("UPDATE tasks SET step = 'PB' WHERE id = :t", t=x["cut"])
    assert db.scalar("SELECT step FROM tasks WHERE id = :t", t=x["cut"]) == "PB"
    html, _ = labels.label_html("SK000001", {"job_number": "J-1", "step": "pb", "step_name": "Powder bake", "parts": "P1 x1"})
    assert "PB</b><small>Powder bake</small>" in html and 'style="font-size:2.5em"' in html          # both letters on the label, a little smaller
    one, _ = labels.label_html("SK000001", {"job_number": "J-1", "step": "l", "step_name": "Laser", "parts": "P1 x1"})
    assert "<b>L</b><small>Laser</small>" in one and 'style="font-size:2.5em"' not in one          # one letter is as before


def test_a_letter_can_be_changed_to_two_letters_and_everything_follows_and_back_again():
    x = _routed()
    assert steps.rename("L", "LZ") == "LZ"
    assert steps.routes([x["p1"]])[x["p1"]] == ["LZ", "M"]
    assert db.scalar("SELECT step FROM tasks WHERE id = :t", t=x["cut"]) == "LZ"
    assert steps.rename("LZ", "L") == "L" and steps.routes([x["p1"]])[x["p1"]] == ["L", "M"]
    for bad in ("LZA", "L1", ""):
        with pytest.raises(ValueError, match="one or two letters"):
            steps.rename("L", bad)
    steps.save_step("PB", "Powder bake")
    with pytest.raises(ValueError, match="already a step"):
        steps.rename("L", "pb")


def test_the_database_itself_only_takes_one_or_two_capital_letters():
    for ok in ("A", "ZZ"):
        db.run("INSERT INTO process_steps (letter, name, sequence) VALUES (:l, 'x', 99)", l=ok)
    for bad in ("ABC", "a", "A1", ""):
        with pytest.raises(Exception):
            db.run("INSERT INTO process_steps (letter, name, sequence) VALUES (:l, 'x', 99)", l=bad)


def test_a_step_letter_turns_into_a_number_and_back_for_the_lists_that_open_a_row():
    for letter in ("A", "L", "Z", "AB", "PB", "ZZ"):
        assert steps.decode(steps.code(letter)) == letter
    assert len({steps.code(x) for x in ("A", "B", "AB", "BA", "PB", "BP")}) == 6
    assert steps.code("L") == ord("L")                                                       # (the old numbers still open the same page)


# ---------------------------------------------------------------- what a step is for (Rolling, Press brake, Assembly), whatever its letter
def test_a_role_belongs_to_one_step_and_moves_when_another_step_takes_it():
    assert steps.role_letter("roll") == "C" and steps.role_letter("brake") == "K" and steps.role_letter("assembly") == "N"
    steps.rename("C", "RL")
    assert steps.role_letter("roll") == "RL"                                        # the letter changed, the step is still the rolling one
    steps.set_role("L", "roll")                                                     # another step takes it: RL loses it
    assert steps.role_letter("roll") == "L" and db.scalar("SELECT role FROM process_steps WHERE letter = 'RL'") is None
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'step.role'") == 1
    steps.set_role("L", None)
    assert steps.role_letter("roll") is None
    steps.set_role("L", None)                                                       # nothing to change: nothing recorded
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'step.role'") == 2
    with pytest.raises(ValueError):
        steps.set_role("L", "welding")
    with pytest.raises(ValueError):
        steps.set_role("ZZ", "roll")


def test_a_switched_off_step_is_not_offered_as_the_role_but_can_still_be_asked_for():
    db.run("UPDATE process_steps SET active = FALSE WHERE letter = 'K'")
    assert steps.role_letter("brake") is None and steps.role_letter("brake", active_only=False) == "K"
    assert steps.steps_df(active_only=False).set_index("letter").loc["K", "role"] == "brake"


def test_the_migration_finds_the_roles_by_name_when_the_letters_were_changed_and_by_the_old_letters_otherwise():
    import pathlib
    sql = (pathlib.Path(__file__).resolve().parent.parent / "merp" / "migrations" / "019_step_roles.sql").read_text()
    for old, new in (("C", "RL"), ("K", "PB"), ("N", "FT")):
        steps.rename(old, new)
    db.run("UPDATE process_steps SET role = NULL")
    db.run("UPDATE process_steps SET name = 'Plate bending' WHERE letter = 'PB'")                   # (another word for press brake)
    db.run("UPDATE process_steps SET name = 'Fitting and assembly' WHERE letter = 'FT'")
    with db.get_engine().begin() as c:
        c.exec_driver_sql(sql)
        c.exec_driver_sql(sql)                                                                      # (it can run again: nothing changes)
    assert (steps.role_letter("roll"), steps.role_letter("brake"), steps.role_letter("assembly")) == ("RL", "PB", "FT")
    db.run("UPDATE process_steps SET role = NULL, name = 'Step one' WHERE letter IN ('RL', 'PB', 'FT')")       # names that say nothing: the old letters (none left): no role
    with db.get_engine().begin() as c:
        c.exec_driver_sql(sql)
    assert steps.role_letter("roll") is None and steps.role_letter("brake") is None
