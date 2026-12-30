"""Reading the title blocks of part drawings (PDF) and putting the material and thickness on the parts of a scope."""
import pytest

from merp import db, drawings, generate, items, steps
from tests import factories as f


def _pdf(pages: list[list[str]]) -> bytes:
    """A small PDF with the given lines of text on every page (no library needed to make it)."""
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        content = "BT /F1 10 Tf 40 760 Td 12 TL " + " ".join(f"({ln.replace('(', '[').replace(')', ']')}) Tj T*" for ln in lines) + " ET"
        c = content.encode("latin-1")
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (len(objs) + 2))
        kids.append(len(objs))
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(c), c))
    objs[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, o)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)


def _sheet(part, material='316 STAINLESS STEEL PLATE 1/8" THICK', finish="MT-02", qty="SIX [6]", job="24-003", bends=()):
    return ["PARTS", "MATERIAL:", "FINISH:", "QUANTITY:", material, finish, qty, f"JOB {job} SCOPE 34", part, "SHEET 02", *bends]


def test_a_material_line_gives_the_material_and_the_thickness():
    assert drawings.parse_material('316 STAINLESS STEEL PLATE 1/8" THICK') == ("316 Stainless Steel", '1/8"')
    assert drawings.parse_material('5052 ALUMINUM PLATE 3/4" THICK') == ("5052 Aluminum", '3/4"')
    assert drawings.parse_material('A36 STEEL PLATE .250" THICK') == ("A36 Steel", '.250"')
    assert drawings.parse_material("6061 ALUMINUM SHEET 3 MM THICK") == ("6061 Aluminum", "3 mm")
    assert drawings.parse_material('304 STAINLESS STEEL SHEET 1 1/2" THICK') == ("304 Stainless Steel", '1 1/2"')
    assert drawings.parse_material("TOLERANCES TO BE AS FOLLOWS") is None


def test_a_sheet_is_read_whatever_the_order_of_the_values_and_other_pages_are_skipped():
    text = "\n".join(["24-003 34 02 0", "P001", "MATERIAL:", "FINISH:", "QUANTITY:", '316 STAINLESS STEEL PLATE 1/8" THICK', "MT-02", "SIX [6]"])
    assert drawings.parse_page(text) == {"part_number": "P001", "material": "316 Stainless Steel", "thickness": '1/8"', "finish": "MT-02", "qty": 6, "job": "24-003", "bends": []}
    odd = "\n".join(["MILL", "TWO [2]", "P014", "24-003", "MATERIAL:", "FINISH:", "QUANTITY:", '5052 ALUMINUM PLATE 1/8" THICK', "SHEET:08/17/2026"])
    got = drawings.parse_page(odd)
    assert (got["part_number"], got["finish"], got["qty"], got["material"]) == ("P014", "MILL", 2, "5052 Aluminum")
    assert drawings.parse_page("COVER\nPART DRAWINGS\nP001 P002") is None                         # a cover, an assembly sheet: no title block
    two = "\n".join(["MATERIAL:", '5052 ALUMINUM PLATE 1/8" THICK', "MILL", "TWO [2]", "P013 and P014 are alike"])
    assert drawings.parse_page(two)["part_number"] is None                                      # cannot tell which one is the drawing's own


def test_a_pdf_is_read_page_by_page():
    data = _pdf([["COVER SHEET"], _sheet("P001"), _sheet("P004", '5052 ALUMINUM PLATE 3/4" THICK', "MILL", "TEN [10]"), ["ASSEMBLY A001 with SA001"]])
    rows, notes = drawings.read_parts(data)
    assert notes == [] and [(r["part_number"], r["material"], r["thickness"], r["qty"], r["page"]) for r in rows] == [
        ("P001", "316 Stainless Steel", '1/8"', 6, 2), ("P004", "5052 Aluminum", '3/4"', 10, 3)]


def test_a_file_that_is_not_a_readable_pdf_or_too_big_is_refused_with_a_reason(monkeypatch):
    with pytest.raises(ValueError, match="could not be read"):
        drawings.read_parts(b"this is not a pdf at all")
    monkeypatch.setattr(drawings, "MAX_BYTES", 100)
    with pytest.raises(ValueError, match="too big"):
        drawings.read_parts(_pdf([_sheet("P001")]))


pytestmark = pytest.mark.usefixtures("clean")


def _scope():
    job = f.job("24-003")
    sc = f.scope(job, "34", "Columns")
    return job, sc


def test_apply_puts_the_material_and_thickness_on_the_parts_and_makes_the_generator_see_them():
    for letter in "JLCFWN":
        steps.set_department(letter, f.department("D" + letter))
    job, sc = _scope()
    p1, p4 = f.item(sc, "P001", 6), f.item(sc, "P004", 10)
    generate.add_rule("5052 aluminum", '3/4"', "J")                                           # a rule typed by hand: its spelling is the one to keep
    steps.set_route(p1, ["L"])
    rows, _ = drawings.read_parts(_pdf([_sheet("P001"), _sheet("P004", '5052 ALUMINUM PLATE 3/4" THICK', "MILL", "TEN [10]")]))
    before = generate.plan(sc)
    assert any("no steps and no material" in n and "P004" in n for n in before["notes"])      # why the generator left it out
    res = drawings.apply(sc, rows)
    assert res == {"set": 2, "added": 0, "same": 0, "skipped": 0, "routes": 1, "route_locked": 0, "notes": []}                  # P004 gets J (its rule); P001 had a route
    got = items.items_df([sc]).set_index("part_number")
    assert (got.loc["P001", "material"], got.loc["P001", "thickness"]) == ("316 Stainless Steel", '1/8"')
    assert (got.loc["P004", "material"], got.loc["P004", "thickness"]) == ("5052 aluminum", '3/4"')   # the spelling the rule already had
    assert any(t["step"] == "J" and p4 in t["outputs"] for t in generate.plan(sc)["tasks"])          # the rule now fits
    assert drawings.apply(sc, rows) == {"set": 0, "added": 0, "same": 2, "skipped": 0, "routes": 0, "route_locked": 0, "notes": []}                # again: nothing to do


def test_preview_says_what_will_happen_and_flags_a_different_quantity_or_job():
    job, sc = _scope()
    f.item(sc, "P001", 8)                                                                        # the drawing says six
    rows, _ = drawings.read_parts(_pdf([_sheet("P001"), _sheet("P002", job="25-111")]))
    prev = {r["part_number"]: r for r in drawings.preview(sc, rows)}
    assert prev["P001"]["status"] == "will be set" and (prev["P001"]["qty"], prev["P001"]["needs"]) == (6, 8)
    assert prev["P002"]["status"] == "not in this scope" and prev["P002"]["job"] == "25-111"
    assert drawings.preview(sc, rows, add_missing=True)[1]["status"] == "will be added"
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=sc) == 1          # a preview writes nothing


def test_parts_the_scope_does_not_have_are_added_only_when_asked_with_the_quantity_of_the_drawing():
    job, sc = _scope()
    f.item(sc, "P001", 6)
    rows, _ = drawings.read_parts(_pdf([_sheet("P001"), _sheet("P002", qty="TEN [10]")]))
    first = drawings.apply(sc, rows)
    assert (first["set"], first["added"], first["skipped"], first["routes"]) == (1, 0, 1, 0)
    assert first["notes"] == ["P001: no cutting rule fits its material and thickness, so no route."]       # said, so nobody wonders why the Steps column is empty
    second = drawings.apply(sc, rows, add_missing=True)
    assert (second["set"], second["added"], second["same"], second["skipped"]) == (1, 1, 1, 0)
    got = items.items_df([sc]).set_index("part_number")
    assert (int(got.loc["P002", "qty_needed"]), got.loc["P002", "material"], got.loc["P002", "thickness"]) == (10, "316 Stainless Steel", '1/8"')
    assert items.violations() == []


def test_bend_callouts_are_read_and_a_large_radius_is_rolling_a_tight_one_a_press_brake():
    text = "\n".join(["MATERIAL:", '5052 ALUMINUM PLATE 1/8" THICK', "MILL", "SIX [6]", "P007", 'UP  90°  R 5/64"', 'DOWN  93.29°  R 5/64"', 'UP 180° R 14 7/8"'])
    b = drawings.parse_page(text)["bends"]
    assert [(x["dir"], x["angle"], round(x["radius"], 4)) for x in b] == [("UP", 90.0, 0.0781), ("DOWN", 93.29, 0.0781), ("UP", 180.0, 14.875)]
    assert drawings.inches("14 7/8") == 14.875 and drawings.inches(".25") == 0.25 and round(drawings.inches("3 mm"), 3) == 0.118 and drawings.inches("abc") is None
    brake, roll = {"radius": 0.125}, {"radius": 14.875}
    assert drawings.bend_steps([brake], '1/8"') == ["K"] and drawings.bend_steps([roll], '1/8"') == ["C"]
    assert drawings.bend_steps([brake, roll], '1/8"') == ["C", "K"] and drawings.bend_steps([], '1/8"') == []
    assert drawings.bend_steps([{"radius": 2.0}], '1/8"') == ["C"] and drawings.bend_steps([{"radius": 2.0}], '1 1/2"') == ["K"]      # 10 times the thickness


def _bent_scope():
    for letter in "JLCKFWN":
        steps.set_department(letter, f.department("D" + letter))
    generate.add_rule("5052 aluminum", '3/4"', "J")
    generate.add_rule("316 stainless steel", '1/8"', "L")
    job, sc = _scope()
    ids = {p: f.item(sc, p, q) for p, q in (("P001", 6), ("P003", 10), ("P004", 10), ("P007", 6))}
    pdf = _pdf([_sheet("P001", bends=['UP  180°  R 14 7/8"']), _sheet("P003"),
                _sheet("P004", '5052 ALUMINUM PLATE 3/4" THICK', "MILL", "TEN [10]"),
                _sheet("P007", '316 STAINLESS STEEL PLATE 1/8" THICK', bends=['UP 90° R 1/8"', 'DOWN 93.29° R 5/64"'])])
    return sc, ids, drawings.read_parts(pdf)[0]


def test_apply_gives_the_parts_a_route_from_the_rule_and_the_bends_and_flat_parts_only_the_cut():
    sc, ids, rows = _bent_scope()
    prev = {r["part_number"]: r for r in drawings.preview(sc, rows)}
    assert [prev[p]["route"] for p in ("P001", "P003", "P004", "P007")] == [["L", "C"], ["L"], ["J"], ["L", "K"]]      # flat parts get the cutting step only
    res = drawings.apply(sc, rows)
    assert (res["routes"], res["route_locked"]) == (4, 0)
    assert steps.routes(ids.values()) == {ids["P001"]: ["L", "C"], ids["P003"]: ["L"], ids["P004"]: ["J"], ids["P007"]: ["L", "K"]}
    again = drawings.apply(sc, rows)
    assert (again["set"], again["routes"], again["same"]) == (0, 0, 4)                         # a second reading changes nothing
    tasks = {(t["step"], tuple(t["numbers"])) for t in generate.plan(sc)["tasks"]}
    assert {("C", ("P001",)), ("K", ("P007",)), ("J", ("P004",)), ("L", ("P001", "P007")), ("L", ("P003",))} <= tasks or {"C", "K", "J", "L"} <= {x[0] for x in tasks}


def test_the_route_box_off_leaves_the_routes_alone_and_a_part_with_a_route_keeps_it():
    sc, ids, rows = _bent_scope()
    steps.set_route(ids["P007"], ["L", "K", "F"])                                              # made by hand
    assert drawings.apply(sc, rows, set_routes=False)["routes"] == 0
    assert steps.routes(ids.values()) == {ids["P007"]: ["L", "K", "F"]}
    drawings.apply(sc, rows)
    got = steps.routes(ids.values())
    assert got[ids["P007"]] == ["L", "K", "F"] and got[ids["P001"]] == ["L", "C"]
    note = {r["part_number"]: r["route_note"] for r in drawings.preview(sc, rows)}
    assert "keeps its route L K F" in note["P007"]


def test_a_part_with_bends_but_no_cutting_rule_gets_no_route_and_a_reason():
    for letter in "LCK":
        steps.set_department(letter, f.department("D" + letter))
    job, sc = _scope()
    f.item(sc, "P007", 6)
    rows, _ = drawings.read_parts(_pdf([_sheet("P007", '316 STAINLESS STEEL PLATE 1/8" THICK', bends=['UP 90° R 1/8"'])]))
    row = drawings.preview(sc, rows)[0]
    assert row["route"] is None and "no cutting rule fits" in row["route_note"]


def test_a_bending_task_made_later_waits_for_the_cutting_task_that_already_exists():
    sc, ids, rows = _bent_scope()
    drawings.apply(sc, rows, set_routes=False)                                                # the first reading: materials only (as before this change)
    first = generate.create(sc)                                                               # the cutting tasks exist now (the rule gives the cutting step)
    cut = next(t for t in first if db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "L" and db.scalar(
        "SELECT COUNT(*) FROM task_items WHERE task_id = :t AND item_id = :i", t=t, i=ids["P007"]))
    drawings.apply(sc, rows)                                                                  # now the drawings add the press brake step
    plan = generate.plan(sc)
    brake = next(t for t in plan["tasks"] if t["step"] == "K")
    assert brake["after"] == [cut] and brake["waits"] == []
    new = generate.create(sc)
    k = next(t for t in new if db.scalar("SELECT step FROM tasks WHERE id = :t", t=t) == "K")
    assert db.scalar("SELECT COUNT(*) FROM task_prerequisites WHERE task_id = :t AND prerequisite_id = :c", t=k, c=cut) == 1
    assert generate.plan(sc)["tasks"] == []                                                   # and nothing is made twice


def test_a_drawing_number_glued_to_the_next_word_is_still_read():
    text = "\n".join(["MATERIAL:", '5052 ALUMINUM PLATE 1/8" THICK', "MILL", "TWO [2]", "P014ALL UNITS ARE IMPERIAL"])
    assert drawings.parse_page(text)["part_number"] == "P014"


def test_apply_names_every_part_with_bends_that_did_not_get_a_route_and_why():
    sc, ids, rows = _bent_scope()
    steps.set_route(ids["P007"], ["L"])                                                        # made by hand: kept
    res = drawings.apply(sc, rows)
    assert res["routes"] == 3 and any(n.startswith("P007: keeps its route L") for n in res["notes"])           # P001, P003, P004 got theirs, P007 kept the one made by hand
    flat = drawings.apply(sc, [r for r in rows if r["part_number"] == "P003"])
    assert flat["notes"] == []                                                                  # a flat part has nothing to explain
