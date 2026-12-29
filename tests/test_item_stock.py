"""The parts, sub-assemblies and assemblies that tasks have made, as stock (the Materials page), and the full code part-scope-job."""
import pytest

from merp import items, services
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")


def test_the_full_code_is_part_number_then_scope_number_then_job_number():
    assert items.full_code("P001", "01", "24-003") == "P001-01-24-003"
    assert items.full_code(" P001 ", "34", "24-003") == "P001-34-24-003"
    assert items.full_code("P001", "", "24-003") == "P001-24-003"                        # no stray dashes when a piece is missing


def test_the_same_part_number_in_two_jobs_has_two_codes_and_two_stocks():
    a, b = _plant("J-1"), _plant("J-2")                                                  # both have P1, P2 and SA-1
    f.start(a["cut"])
    f.start(b["cut"])
    items.record(a["cut"], a["p1"], "made", 4)
    items.record(b["cut"], b["p1"], "made", 9)
    stock = items.stock_df().set_index("code")
    assert set(stock.index) == {"P1-1-J-1", "P1-1-J-2"}
    assert (int(stock.loc["P1-1-J-1", "available"]), int(stock.loc["P1-1-J-2", "available"])) == (4, 9)       # not mixed up
    assert stock.loc["P1-1-J-2", "job_number"] == "J-2"


def test_two_scopes_of_one_job_with_the_same_part_number_have_their_own_codes():
    job, dept = f.job("J-5"), f.department("Cutting")
    s1, s2 = f.scope(job, "01", "Base"), f.scope(job, "02", "Lid")
    p_a, p_b = f.item(s1, "P001", 3), f.item(s2, "P001", 3)
    t1, t2 = f.task(job, dept, "Cut base", scope=s1, outputs={p_a: 3}), f.task(job, dept, "Cut lid", scope=s2, outputs={p_b: 3})
    f.start(t1)
    f.start(t2)
    items.record(t1, p_a, "made", 3)
    items.record(t2, p_b, "made", 1)
    assert dict(zip(items.stock_df()["code"], items.stock_df()["available"])) == {"P001-01-J-5": 3, "P001-02-J-5": 1}


def test_stock_is_made_minus_used_scrap_is_not_stock_and_only_counted_items_are_listed():
    x = _plant()
    assert items.stock_df().empty                                                        # nothing counted yet: nothing in stock
    assert len(items.stock_df(include_unmade=True)) == 3                                 # P1, P2, SA-1 exist in the scope
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 10)
    items.record(x["cut"], x["p1"], "scrap", 2)
    f.start(x["weld"])
    items.record(x["weld"], x["p1"], "used", 4)
    r = items.stock_df().set_index("id").loc[x["p1"]]
    assert (int(r["made"]), int(r["used"]), int(r["scrap"]), int(r["available"])) == (10, 4, 2, 6)
    assert list(items.stock_df()["id"]) == [x["p1"]]                                     # P2 and SA-1 were never counted


def test_taking_a_count_back_takes_it_out_of_stock_again():
    x = _plant()
    f.start(x["cut"])
    items.record(x["cut"], x["p1"], "made", 5)
    items.undo_last(x["cut"], x["p1"])
    assert items.stock_df().empty


def test_finishing_a_task_puts_what_it_made_into_stock():
    x = _plant()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, item_final={x["p1"]: 10, x["p2"]: 18})
    s = items.stock_df().set_index("code")["available"].to_dict()
    assert s == {"P1-1-J-1": 10, "P2-1-J-1": 18}


def test_the_task_lines_can_show_the_full_codes():
    x = _plant()
    d = items.task_items_df([x["cut"]])
    assert items.io_text(d, x["cut"], "output") == "10 × P1, 20 × P2"
    assert items.io_text(d, x["cut"], "output", full=True) == "10 × P1-1-J-1, 20 × P2-1-J-1"


def test_the_made_by_list_names_the_tasks_that_make_and_use_an_item():
    x = _plant()
    d = items.made_by(x["p1"])
    assert [(r.role, r.task) for r in d.itertuples()] == [("output", "Cut"), ("input", "Weld")]
