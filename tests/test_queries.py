"""The questions the pages ask (merp/queries/): every one runs against the real database, none of them writes, and the pages do not ask the database themselves."""
import ast
import importlib
import inspect
import pkgutil
import re
from pathlib import Path

import pandas as pd
import pytest

import merp.queries
from merp import db
from tests import factories as f

ROOT = Path(__file__).parent.parent
pytestmark = pytest.mark.usefixtures("clean")

SAMPLE = {"job_id": 1, "scope_id": 1, "task_id": 1, "mat_id": 1, "dept_id": 1, "user_id": 1, "number": "J-1", "username": "nobody", "email": "a@b.co",
          "exclude_id": None, "department_ids": [1], "task_ids": [1], "action": None, "actor_name": None, "days": None, "limit": 10,
          "term": "x", "codes": ["SK000001"], "item_id": 1, "skid_id": 1, "scope_ids": [1], "drawing_id": 1}


def _functions():
    for m in pkgutil.iter_modules(merp.queries.__path__):
        mod = importlib.import_module(f"merp.queries.{m.name}")
        for name, fn in inspect.getmembers(mod, inspect.isfunction):
            if fn.__module__ == mod.__name__:
                yield f"{m.name}.{name}", fn


def test_there_are_queries_to_check():
    assert len(list(_functions())) >= 45


@pytest.mark.parametrize("label,fn", list(_functions()), ids=[n for n, _ in _functions()])
def test_every_query_runs_on_an_empty_database(label, fn):
    args = [SAMPLE[p] for p in inspect.signature(fn).parameters]
    out = fn(*args)
    assert isinstance(out, pd.DataFrame) or out is None or isinstance(out, (bool, int, float, str)), label


def test_the_queries_find_what_the_pages_need_when_there_is_data():
    dept = f.department("Laser")
    f.employee("omar", dept=dept)
    j = f.job()
    f.task(j, dept, "Cut")
    from merp.queries import jobs, lookups, people
    assert lookups.active_departments()["name"].tolist() == ["Laser"]
    assert jobs.job_list()["id"].tolist() == [j]
    assert jobs.tasks_of_job(j)["name"].tolist() == ["Cut"]
    assert jobs.job_number_taken(db.scalar("SELECT job_number FROM jobs WHERE id = :j", j=j).upper(), None) == 1       # ignoring case
    assert jobs.job_number_taken("something else", None) is None
    assert people.username_taken("omar") and not people.username_taken("nobody")
    assert people.department_people(dept)["full_name"].tolist() == ["Omar"]


def test_the_queries_never_write():
    """Reading and writing are apart on purpose: everything that changes data is in merp/*.py behind a guard, not in the package the pages read from."""
    for p in (ROOT / "merp" / "queries").glob("*.py"):
        src = p.read_text()
        strings = " ".join(n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str))
        assert not re.search(r"\b(INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|TRUNCATE|DROP\s|ALTER\s)", strings, re.I), p.name
        assert "db.run(" not in src, p.name


def test_the_pages_do_not_ask_the_database_themselves():
    for p in (ROOT / "views").glob("*.py"):
        assert not re.search(r"\bdb\.(df|df_fresh|run|scalar|get_engine|begin)\(", p.read_text()), p.name
