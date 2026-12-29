"""The total at the bottom of a skid label, and the Labels made list: every skid and lot label, found by its number."""
import pytest

from merp import label_book, labels, services
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


# ---------------------------------------------------------------- the total on the label
def test_the_total_adds_up_the_quantities_and_counts_the_part_numbers():
    t = "P001-34-24-003 x6\nP002-34-24-003 x10\nP005-34-24-003 x40"
    assert labels.parts_summary(t) == {"count": 3, "pieces": 56}
    assert labels.total_text(t) == "56 pcs · 3 part numbers"
    assert labels.total_text("P1 x1") == "1 pcs · 1 part number"
    assert labels.parts_summary("P1 x2, P2 x3") == {"count": 2, "pieces": 5}                 # commas separate them too
    assert labels.parts_summary("P1 × 4\nP2 X5")["pieces"] == 9                              # the multiplication sign and a capital X


def test_a_line_without_a_quantity_gives_no_total_of_pieces_rather_than_a_wrong_one():
    assert labels.parts_summary("P1 x2\nP2") == {"count": 2, "pieces": None}
    assert labels.total_text("P1 x2\nP2") == "2 part numbers"
    assert labels.total_text("") == "" and labels.parts_summary("") == {"count": 0, "pieces": None}


def test_the_label_shows_the_total_at_the_bottom_after_the_part_numbers():
    html, _ = labels.label_html("SK000001", {"job_number": "24-003", "parts": "P001-01-24-003 x6\nP002-01-24-003 x10"})
    assert '<div class="total">' in html and "16 pcs" in html and "2 part numbers" in html
    assert html.index("P002-01-24-003") < html.index('<div class="total">')                  # the total comes after the list
    none, _ = labels.label_html("SK000002", {"job_number": "24-003", "parts": ""})
    assert '<div class="total">' not in none                                                 # nothing to add up, no total line
    lot, _ = labels.lot_label_html("LT000001", {"material": "Steel", "qty": "5 sheet"})
    assert '<div class="total">' not in lot


def test_the_label_layout_gives_the_room_to_the_part_numbers():
    """Smaller barcode, the step letter black on white, project and scope in a smaller type, the part numbers larger and black (not the small grey of a heading)."""
    import re
    html, _ = labels.label_html("SK000001", {"job_number": "24-003", "project": "FRB", "scope": "34 · Columns", "step": "L", "step_name": "Laser",
                                             "parts": "P001-01-24-003 x6\nP002-01-24-003 x10"})
    stage = re.search(r"\.stage\{[^}]*\}", html).group(0)
    assert "background:#fff" in stage and "color:#000" in stage and "background:#000" not in stage and "color:#fff" not in stage      # black on white
    assert '<div class="r s"><span>PROJECT' in html and '<div class="r s"><span>SCOPE' in html                                      # smaller
    assert '<div class="r"><span>TASK' in html or "TASK" not in html                                                                  # (the other rows keep their size)
    assert ".r span,.parts>span{" in html and ".parts span{" not in html                                                            # only the heading of the box is small and grey
    assert html.count('<span class="pn">') == 2 and "font-size:1.350em" in html                                                       # the list is larger than the rows
    assert max(h for *_, h in labels.SIZES.values()) <= 0.9                                                                         # the barcode is lower than it was (1.3 in on 4 x 6)


def test_parse_parts_gives_each_code_with_its_pieces():
    assert labels.parse_parts("P1-1-J x6\nP2-1-J") == [("P1-1-J", 6), ("P2-1-J", None)]


# ---------------------------------------------------------------- the list and the lookup
def _labels():
    job, dept = f.job("J-1"), f.department("Laser")
    admin = f.employee("ada", "admin")
    t = f.task(job, dept, "Laser cutting")
    skid = services.save_skid(t, job, "P1-1-J-1 x6\nP2-1-J-1 x4", admin)
    steel = f.material("Steel", stock=0)
    lot = services.receive_lot(steel, 5, "Acme", "PO-7", "", admin)
    return dict(job=job, task=t, skid=skid, lot=lot, steel=steel, admin=admin)


def test_the_list_holds_skid_and_lot_labels_newest_first_and_counts_them():
    x = _labels()
    df = label_book.labels_df()
    assert list(df["code"]) == [x["lot"]["code"], x["skid"]["code"]] and label_book.count() == 2
    assert dict(zip(df["code"], df["id"])) == {x["skid"]["code"]: int(x["skid"]["id"]), x["lot"]["code"]: -int(x["lot"]["id"])}      # a lot is minus its id
    assert df.set_index("code").loc[x["lot"]["code"], "detail"] == "5 sheet"


@pytest.mark.parametrize("typed", ["SK000001", "sk000001", " sk 000001\n", "SK1", "sk1"])
def test_a_label_is_found_by_its_number_however_it_was_typed_or_scanned(typed):
    x = _labels()
    assert label_book.find(typed) == (int(x["skid"]["id"]), "")


def test_a_lot_is_found_by_its_number_and_a_plain_number_works_when_only_one_has_it():
    x = _labels()
    assert x["skid"]["code"] == "SK000001" and x["lot"]["code"] == "LT000001"
    assert label_book.find("LT000001") == (-int(x["lot"]["id"]), "")
    found, why = label_book.find("1")                                                        # both a skid and a lot are number 1
    assert found is None and "SK000001 and LT000001 both exist" in why
    services.save_skid(x["task"], x["job"], "P3 x1", x["admin"])                              # SK000002: now a plain 2 belongs to only one label
    assert label_book.find("2")[0] is not None


def test_an_unknown_number_says_so():
    _labels()
    found, why = label_book.find("SK000099")
    assert found is None and "No label is numbered SK000099" in why
    assert label_book.find("hello")[0] is None


def test_the_stored_skid_gives_back_what_its_label_shows():
    x = _labels()
    d = label_book.skid_fields(int(x["skid"]["id"]))
    assert (d["job_number"], d["task"], d["department"], d["part_numbers"]) == ("J-1", "Laser cutting", "Laser", "P1-1-J-1 x6\nP2-1-J-1 x4")
    assert label_book.skid_fields(99999) is None
