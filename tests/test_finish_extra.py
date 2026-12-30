"""Finishing a task that was not set to make any part: the person says what it made, and it is counted as made in the same step."""
import pytest

from merp import db, items, services
from tests import factories as f
from tests.test_item_counts import _plant

pytestmark = pytest.mark.usefixtures("clean")


def _bare(x):
    """A task of the scope with no makes and no uses."""
    return f.task(x["job"], x["dept"], "Grind", scope=x["scope"])


def test_finishing_with_extra_outputs_adds_them_to_the_task_and_counts_them_made():
    x = _plant()
    t = _bare(x)
    f.start(t)
    services.complete_task(t, {}, extra_outputs={x["p1"]: 7})
    assert db.scalar("SELECT qty FROM task_items WHERE task_id = :t AND item_id = :i AND role = 'output'", t=t, i=x["p1"]) == 7
    assert int(items.stock_df().set_index("id").loc[x["p1"], "available"]) == 7
    assert items.violations() == []


def test_extra_outputs_do_not_touch_what_a_task_was_already_set_to_make():
    x = _plant()
    f.start(x["cut"])
    services.complete_task(x["cut"], {}, item_final={x["p1"]: 10, x["p2"]: 20}, extra_outputs={x["p1"]: 99})        # P1 is already one of its makes: its own count rules
    s = items.stock_df().set_index("id")
    assert (int(s.loc[x["p1"], "available"]), int(s.loc[x["p2"], "available"])) == (10, 20)
    assert db.scalar("SELECT qty FROM task_items WHERE task_id = :t AND item_id = :i AND role = 'output'", t=x["cut"], i=x["p1"]) == 10


def test_an_item_of_another_scope_or_one_the_task_uses_refuses_the_whole_finish():
    x = _plant()
    other = f.item(f.scope(x["job"], "2", "Other"), "Z1", 5)
    t = _bare(x)
    f.start(t)
    with pytest.raises(ValueError, match="not in this task's scope"):
        services.complete_task(t, {}, extra_outputs={other: 3})
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=t) == "in_progress"                 # nothing of the finish was kept
    assert items.stock_df().empty
    g = f.task(x["job"], x["dept"], "Use P1", scope=x["scope"], inputs={x["p1"]: 4})
    f.start(g)
    with pytest.raises(ValueError, match="both used and made"):
        services.complete_task(g, {}, extra_outputs={x["p1"]: 4})
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=g) == "in_progress"


def test_a_task_without_a_scope_cannot_be_given_outputs():
    x = _plant()
    t = f.task(x["job"], x["dept"], "Loose")
    f.start(t)
    with pytest.raises(ValueError, match="scope"):
        services.complete_task(t, {}, extra_outputs={x["p1"]: 1})
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=t) == "in_progress"


def test_zero_quantities_are_ignored():
    x = _plant()
    t = _bare(x)
    f.start(t)
    assert services.complete_task(t, {}, extra_outputs={x["p1"]: 0}) is not None
    assert items.stock_df().empty and db.scalar("SELECT COUNT(*) FROM task_items WHERE task_id = :t", t=t) == 0
