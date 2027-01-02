"""Find: what a scanned or typed text matches, which match is opened at once, and what the page shows to whom."""
import pytest

from merp import db, lots, search, services
from tests import factories as f
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture
def world():
    d, other = f.department("Welding"), f.department("Paint")
    ids = {"admin": f.employee("boss", "admin", shop_floor=False), "operator": f.employee("omar", dept=d)}
    j1, j2 = f.job("24-003", "Bridge", "Acme"), f.job("24-004", "Tower", "Globex")
    s1, s2 = f.scope(j1, "01", "Frame"), f.scope(j2, "01", "Frame")
    p1, p2 = f.item(s1, "P001", 10, description="Base plate"), f.item(s2, "P001", 4, description="Gusset")
    task = f.task(j1, d, "Cut plates", assignees=[ids["operator"]], scope=s1, outputs={p1: 10})
    elsewhere = f.task(j2, other, "Paint")
    steel = f.material("Steel 1/8 sheet", stock=0)
    lot = lots.receive_lot(steel, 5, "Samuel", "PO-7", "", ids["admin"])
    skid = services.save_skid(task, j1, "P001-01-24-003 x10", ids["admin"])
    return dict(ids, j1=j1, j2=j2, p1=p1, p2=p2, task=task, elsewhere=elsewhere, steel=steel, lot=lot, skid=skid)


def first(text):
    hit = search.only(search.find(text)[0])
    return hit and (hit["kind"], hit["id"])


def test_a_code_or_an_exact_number_is_opened_at_once(world):
    w = world
    assert first(f"tk{w['task']:06d}") == ("task", w["task"]) and first(f"TK{w['task']}") == ("task", w["task"])
    assert first(w["skid"]["code"]) == ("label", w["skid"]["id"])
    assert first(f" {w['lot']['code']}\n") == ("label", -w["lot"]["id"])                 # a scanner may add a line break
    assert first("24-003") == ("job", w["j1"])                                           # although its parts' codes contain it too
    assert first("p001-01-24-004") == ("part", w["p2"])
    assert first("steel 1/8 SHEET") == ("material", w["steel"])


def test_a_part_of_a_word_gives_a_list(world):
    w = world
    hits, more = search.find("P001")                                                     # the same part number in two jobs: the person chooses
    assert search.only(hits) is None and not more
    assert [(h["kind"], h["title"]) for h in hits] == [("part", "P001-01-24-003"), ("part", "P001-01-24-004")]
    assert [h["id"] for h in search.find("globex")[0]] == [w["j2"]]                      # by customer
    assert [h["id"] for h in search.find("gusset")[0]] == [w["p2"]]                      # by description
    assert search.find("zzz") == ([], False) and search.find("  ") == ([], False)
    assert search.find("TK999999999999") == ([], False) and search.find("SK999999") == ([], False)
    assert search.find("50% off_")[0] == []                                              # nothing is a wildcard


def test_a_bare_number_is_also_a_task_or_label_number(world):
    w = world
    found = {(h["kind"], h["id"]) for h in search.find(str(w["lot"]["id"]))[0]}
    assert ("label", -w["lot"]["id"]) in found


def test_many_matches_say_there_are_more(world):
    for n in range(search.LIMIT + 2):
        f.job(f"77-{n:03d}", f"Proj {n}", "Acme")
    hits, more = search.find("77-")
    assert more and len(hits) == search.LIMIT


def text_of(at) -> str:
    return " ".join([h.proto.body for h in at.get("html")] + [s.value for s in at.subheader] + [m.value for m in at.markdown] + [c.value for c in at.caption])


def type_in(at, text):
    at.text_input(key="find_box").set_value(text).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.text_input(key="find_box").value == ""                                     # emptied, ready for the next scan
    return at


def test_the_page_shows_each_kind_of_thing_and_the_office_can_open_it(world):
    w = world
    at = signed_in("views/find.py", w["admin"]).run()
    assert not at.exception
    for typed, expect, button in [("24-003", "Job 24-003", f"find_open_job_{w['j1']}"),
                                  ("P001-01-24-003", "Base plate", f"find_open_part_{w['p1']}"),
                                  (f"TK{w['task']}", "Cut plates", f"find_open_task_{w['task']}"),
                                  (w["skid"]["code"], "P001-01-24-003 x10", f"find_open_label_{w['skid']['id']}"),
                                  (w["lot"]["code"], "PO-7", f"find_open_lot_{w['lot']['id']}"),
                                  ("Steel 1/8 sheet", "Lots with something left", f"find_open_mat_{w['steel']}")]:
        type_in(at, typed)
        assert expect in text_of(at), (typed, text_of(at))
        assert [b for b in at.button if b.key == button], (typed, [b.key for b in at.button])
    type_in(at, "nothing like this")
    assert "Nothing found" in text_of(at)


def test_the_page_offers_a_choice_and_opens_the_tapped_one(world):
    w = world
    at = type_in(signed_in("views/find.py", w["admin"]).run(), "P001")
    assert "2 matches" in text_of(at)
    at.button(key=f"find_hit_part_{w['p2']}").click().run()
    assert not at.exception and "Gusset" in text_of(at)


def test_an_operator_sees_the_information_but_gets_no_way_to_the_office_pages(world):
    w = world
    before = db.scalar("SELECT COUNT(*) FROM audit_log")
    at = signed_in("views/find.py", w["operator"]).run()
    for typed in ("24-003", "P001-01-24-003", w["skid"]["code"], w["lot"]["code"], "Steel 1/8 sheet", f"TK{w['elsewhere']}"):
        type_in(at, typed)
        assert not [b for b in at.button if b.key and b.key.startswith("find_open_")], typed
    type_in(at, f"TK{w['task']}")                                                        # their own task: a way to My work, where it is done
    assert [b.label for b in at.button if b.key == f"find_open_task_{w['task']}"] == ["Go to My work"]
    assert db.scalar("SELECT COUNT(*) FROM audit_log") == before
