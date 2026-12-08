"""Material lots: a delivery gets a label, a task takes material from a lot, and the ledger keeps adding up."""
import pytest

from merp import db, labels, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


@pytest.fixture
def shop():
    dept = f.department()
    ann, bob = f.employee("ann", dept=dept), f.employee("bob", dept=dept)
    steel = f.material("Steel", "sheet", stock=0, reorder=5)
    job = f.job()
    task = f.task(job, dept, "Cut", materials=[(steel, 5)], assignees=[ann])
    return {"dept": dept, "ann": ann, "bob": bob, "steel": steel, "job": job, "task": task}


def left(code):
    return float(services.lot_info(code=code)["qty_left"])


def check_ledger():
    """Material stock = sum of its ledger rows, and the lots never hold a movement of another material."""
    assert services.stock_mismatches().empty
    bad = db.df_fresh("SELECT 1 FROM stock_movements s JOIN material_lots l ON l.id = s.lot_id WHERE l.material_id <> s.material_id")
    assert bad.empty


def test_a_delivery_gets_a_code_goes_into_stock_and_is_written_in_the_ledger(shop):
    lot = services.receive_lot(shop["steel"], 100, "Metals Inc", "DN-4471", "heat 88", shop["ann"])
    assert lot["code"] == f"LT{lot['id']:06d}" and lot["code"].startswith("LT")
    assert f.stock(shop["steel"]) == 100 and left(lot["code"]) == 100
    info = services.lot_info(code=" lt000001 \n")                                  # what a scanner or a person may type
    assert info["supplier"] == "Metals Inc" and info["reference"] == "DN-4471" and info["material"] == "Steel"
    second = services.receive_lot(shop["steel"], 1)
    assert second["code"] != lot["code"] and f.stock(shop["steel"]) == 101
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'lot.receive'") == 2
    check_ledger()


@pytest.mark.parametrize("qty", [0, -3, None])
def test_a_delivery_needs_a_quantity(shop, qty):
    with pytest.raises(ValueError):
        services.receive_lot(shop["steel"], qty)


def test_a_switched_off_material_cannot_be_received(shop):
    db.run("UPDATE raw_materials SET active = FALSE WHERE id = :m", m=shop["steel"])
    with pytest.raises(ValueError):
        services.receive_lot(shop["steel"], 5)


def test_stock_that_is_not_in_a_lot_can_be_labelled_without_changing_the_total(shop):
    m = f.material("Aluminium", stock=12)
    assert services.unlabelled_stock(m) == 12
    lot = services.receive_lot(m, 8, note="existing", from_stock=True)
    assert f.stock(m) == 12 and services.unlabelled_stock(m) == 4 and left(lot["code"]) == 8
    with pytest.raises(ValueError, match="Only 4"):
        services.receive_lot(m, 5, from_stock=True)
    services.receive_lot(m, 10)                                                       # a new delivery adds to the stock and its own lot
    assert f.stock(m) == 22 and services.unlabelled_stock(m) == 4
    check_ledger()


def test_scanning_a_label_takes_material_out_of_that_lot_and_the_stock(shop):
    lot = services.receive_lot(shop["steel"], 20)
    res = services.draw_from_lot(shop["task"], lot["code"].lower(), 4, shop["ann"])
    assert res["ok"] and res["left"] == 16 and not res["added"]
    assert left(lot["code"]) == 16 and f.stock(shop["steel"]) == 16
    d = services.lot_draws([shop["task"]])
    assert d["code"].tolist() == [lot["code"]] and float(d["qty"][0]) == 4
    assert services.drawn_by_material([shop["task"]]) == {(shop["task"], shop["steel"]): 4}
    check_ledger()


def test_a_material_the_task_did_not_list_is_added_to_it_as_the_persons_own(shop):
    other = f.material("Paint", "L", stock=0)
    lot = services.receive_lot(other, 10)
    res = services.draw_from_lot(shop["task"], lot["code"], 2, shop["ann"])
    assert res["ok"] and res["added"]
    row = db.df_fresh("SELECT qty_required, added_by FROM task_materials WHERE task_id = :t AND material_id = :m", t=shop["task"], m=other).iloc[0]
    assert float(row["qty_required"]) == 2 and int(row["added_by"]) == shop["ann"]


@pytest.mark.parametrize("why", ["unknown", "other_person", "finished", "zero", "empty", "inactive"])
def test_scans_that_must_be_refused(shop, why):
    lot = services.receive_lot(shop["steel"], 20)
    task, who, code, qty = shop["task"], shop["ann"], lot["code"], 1
    if why == "unknown":
        code = "LT999999"
    elif why == "other_person":
        who = shop["bob"]                                                              # not assigned to the task
    elif why == "finished":
        f.start(task)
        services.complete_task(task, {})
    elif why == "zero":
        qty = 0
    elif why == "empty":
        code = "  "
    elif why == "inactive":
        db.run("UPDATE raw_materials SET active = FALSE WHERE id = :m", m=shop["steel"])
    res = services.draw_from_lot(task, code, qty, who)
    assert res["ok"] is False and res["error"]
    assert left(lot["code"]) == 20 and f.stock(shop["steel"]) == 20


def test_a_lot_may_go_below_zero_and_the_result_says_so(shop):
    lot = services.receive_lot(shop["steel"], 3)
    res = services.draw_from_lot(shop["task"], lot["code"], 5, shop["ann"])
    assert res["ok"] and res["left"] == -2 and left(lot["code"]) == -2
    check_ledger()


def test_putting_some_back_returns_it_to_the_lot_and_never_more_than_was_taken(shop):
    lot = services.receive_lot(shop["steel"], 20)
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    assert services.put_back_to_lot(shop["task"], lot["id"], 1.5, shop["ann"]) is True
    assert left(lot["code"]) == 17.5 and f.stock(shop["steel"]) == 17.5
    assert services.put_back_to_lot(shop["task"], lot["id"], 3, shop["ann"]) is False          # only 2.5 is out
    assert services.put_back_to_lot(shop["task"], lot["id"], 1, shop["bob"]) is False          # not his task
    assert float(services.lot_draws([shop["task"]])["qty"][0]) == 2.5
    check_ledger()


def test_finishing_takes_only_what_the_lots_did_not_cover(shop):
    lot = services.receive_lot(shop["steel"], 20)
    unl = f.material("Other", stock=0)                                                 # (unrelated stock must not move)
    services.adjust_stock(shop["steel"], 3, "loose sheets", None)                      # 3 sheets that are not in a lot
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    f.start(shop["task"])
    tm = f.task_material_ids(shop["task"])[shop["steel"]]
    done = services.complete_task(shop["task"], {tm: 5})                               # used 5: 4 from the lot, 1 from the loose sheets
    assert done is not None and not done.short
    assert left(lot["code"]) == 16 and f.stock(shop["steel"]) == 18 and services.unlabelled_stock(shop["steel"]) == 2
    assert f.stock(unl) == 0
    check_ledger()


def test_finishing_with_less_than_was_taken_returns_the_difference_to_the_lot(shop):
    lot = services.receive_lot(shop["steel"], 20)
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    f.start(shop["task"])
    tm = f.task_material_ids(shop["task"])[shop["steel"]]
    services.complete_task(shop["task"], {tm: 3})
    assert left(lot["code"]) == 17 and f.stock(shop["steel"]) == 17
    check_ledger()


def test_finishing_without_scanning_works_as_before(shop):
    services.adjust_stock(shop["steel"], 10, "counted", None)
    f.start(shop["task"])
    tm = f.task_material_ids(shop["task"])[shop["steel"]]
    services.complete_task(shop["task"], {tm: 5})
    assert f.stock(shop["steel"]) == 5
    check_ledger()


def test_reopening_puts_the_lot_part_back_in_its_lot_and_the_rest_in_unlabelled_stock(shop):
    lot = services.receive_lot(shop["steel"], 20)
    services.adjust_stock(shop["steel"], 3, "loose sheets", None)
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    f.start(shop["task"])
    services.complete_task(shop["task"], {f.task_material_ids(shop["task"])[shop["steel"]]: 5})
    assert services.reopen_task(shop["task"]) is True
    assert left(lot["code"]) == 20 and f.stock(shop["steel"]) == 23 and services.unlabelled_stock(shop["steel"]) == 3
    assert services.lot_draws([shop["task"]]).empty
    check_ledger()


def test_cancel_and_reset_gives_back_what_an_unfinished_task_took(shop):
    lot = services.receive_lot(shop["steel"], 20)
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    services.reset_task(shop["task"])
    assert left(lot["code"]) == 20 and f.stock(shop["steel"]) == 20
    check_ledger()


def test_deleting_a_task_or_a_job_gives_back_what_it_took_from_lots(shop):
    lot = services.receive_lot(shop["steel"], 20)
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    services.delete_task(shop["task"])
    assert left(lot["code"]) == 20 and f.stock(shop["steel"]) == 20
    t2 = f.task(shop["job"], shop["dept"], "Another", assignees=[shop["ann"]])
    services.draw_from_lot(t2, lot["code"], 6, shop["ann"])
    services.delete_job(shop["job"])
    assert left(lot["code"]) == 20 and f.stock(shop["steel"]) == 20
    check_ledger()


def test_two_tasks_share_a_lot(shop):
    lot = services.receive_lot(shop["steel"], 10)
    t2 = f.task(shop["job"], shop["dept"], "Second", materials=[(shop["steel"], 2)], assignees=[shop["bob"]])
    services.draw_from_lot(shop["task"], lot["code"], 4, shop["ann"])
    services.draw_from_lot(t2, lot["code"], 3, shop["bob"])
    assert left(lot["code"]) == 3
    assert services.drawn_by_material([shop["task"], t2]) == {(shop["task"], shop["steel"]): 4, (t2, shop["steel"]): 3}


def test_finish_form_defaults():
    rows = [(1, 10, 5.0), (2, 10, 2.0), (3, 11, 7.0)]
    start, covered = services.finish_defaults(rows, {10: 4.0})
    assert start == {1: 4.0, 2: 0.0, 3: 7.0} and covered == {1: 4.0, 2: 0.0, 3: 0.0}
    assert services.finish_defaults(rows, {}) == ({1: 5.0, 2: 2.0, 3: 7.0}, {1: 0.0, 2: 0.0, 3: 0.0})


def test_the_lot_label_has_the_barcode_and_escapes_text():
    html, height = labels.lot_label_html("LT000042", {"material": "Steel <b>plate</b>", "dims": "4 x 8", "qty": "100 sheet", "supplier": "A & B",
                                                      "reference": "DN-1", "note": "heat 88", "date": "2026-12-08", "received_by": "Ann"}, copies=2)
    assert html.count('class="copy"') == 2 and "LT000042" in html and "<svg" in html and height > 100
    assert "Steel &lt;b&gt;plate&lt;/b&gt;" in html and "A &amp; B" in html and "<b>plate</b>" not in html
    assert "100 sheet" in html and "heat 88" in html
