"""Reading the title blocks of part drawings (PDF) and putting the material and thickness on the parts of a scope."""
import pytest

from merp import db, drawings, generate, items, services, steps
from tests import factories as f


def _plain(res: dict) -> dict:
    """The result of apply without what only the assembly drawings add."""
    return {k: v for k, v in res.items() if k not in ("tree", "linked", "asm_routes")}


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
    assert _plain(res) == {"set": 2, "added": 0, "same": 0, "skipped": 0, "routes": 1, "route_locked": 0, "notes": []}                  # P004 gets J (its rule); P001 had a route
    got = items.items_df([sc]).set_index("part_number")
    assert (got.loc["P001", "material"], got.loc["P001", "thickness"]) == ("316 Stainless Steel", '1/8"')
    assert (got.loc["P004", "material"], got.loc["P004", "thickness"]) == ("5052 aluminum", '3/4"')   # the spelling the rule already had
    assert any(t["step"] == "J" and p4 in t["outputs"] for t in generate.plan(sc)["tasks"])          # the rule now fits
    assert _plain(drawings.apply(sc, rows)) == {"set": 0, "added": 0, "same": 2, "skipped": 0, "routes": 0, "route_locked": 0, "notes": []}                # again: nothing to do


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
    assert first["notes"] == ['P001: no material in Setups has the substrate 316 Stainless Steel and the thickness 1/8" (length and width are not compared), '
                              'and no cutting rule is typed for them, so no route.']                              # said, so nobody wonders why the Steps column is empty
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
    assert row["route"] is None and row["route_note"].startswith("needs press brake, but no material in Setups has the substrate")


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


# ---------------------------------------------------------------- the assembly drawings: the tree, its quantities and its steps
def _asm(number, level_word, required, rows, hardware=()):
    """The text of an assembly sheet: notes, bill of materials (rows: (part number, text between, quantity)), hardware, and its drawing number among the labels of the drawing."""
    return ["NOTES", "01. ALL UNITS ARE IMPERIAL UNLESS NOTED", f"02. {required[0]} [{required[1]}] {level_word} REQUIRED", "BILL OF MATERIALS", "PART MATERIAL TYPE SIZE QUANTITY",
            *[f"{n} {t} {q}" for n, t, q in rows], "HARDWARE", "SIZE MATERIAL LENGTH TYPE QUANTITY", *(hardware or ["- - - - -"]), "W", "V", "CUSTOMER:", "JOB NO: SCOPE:", "24-003", "DRAWING NO:", number,
            "01 - RIGHT SECTION", "SCALE 1 : 8"]


_STEEL = '316 STAINLESS STEEL PLATE 1/8" THICK'
_ALU = '5052 ALUMINUM PLATE 3/4" THICK'


def _drawings_pdf():
    """A cover (every part with its total) and the sheets of A001 (two of them needed: one SA001 and one SA002 each) and of SA001 and SA002."""
    cover = ["COVER", "NOTES", "02. SEE INDIVIDUAL SHEETS FOR QUANTITIES", "BILL OF MATERIALS", "PART MATERIAL TYPE SIZE QUANTITY",
             f"P001 {_STEEL} 4", f"P002 {_STEEL} 2", f"P004 {_ALU} 12", "P006 A36 STEEL PLATE 1/8\" THICK 6",
             "HARDWARE", "SIZE MATERIAL LENGTH TYPE QUANTITY", '1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW 8', "W", "V"]
    a001 = _asm("A001", "ASSEMBLIES", ("TWO", 2), [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 1)])
    sa001 = _asm("SA001", "SUBASSEMBLIES", ("TWO", 2), [("P001", _STEEL, 2), ("P004", _ALU, 3)], ['1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW 4'])
    sa001 += ["P001", "P004", "SA001"]                                                             # (the labels of its own drawing)
    sa002 = _asm("SA002", "SUBASSEMBLIES", ("TWO", 2), [("P001", _STEEL, 1), ("P002", _STEEL, 1), ("P004", _ALU, 3)])
    return _pdf([cover, a001, sa001, sa002, _sheet("P001")])


def test_an_assembly_sheet_is_read_with_its_number_its_quantity_its_rows_and_its_hardware():
    sheet = drawings.parse_assembly_page("\n".join(_asm("A001", "ASSEMBLIES", ("THREE", 3), [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 1)])))
    assert (sheet["number"], sheet["level"], sheet["required"], sheet["cover"], sheet["job"]) == ("A001", "assembly", 3, False, "24-003")
    assert [(r["number"], r["kind"], r["qty"]) for r in sheet["rows"]] == [("SA001", "subassembly", 1), ("SA002", "subassembly", 1)]
    sub = drawings.parse_assembly_page("\n".join(_asm("SA001", "SUBASSEMBLIES", ("TWO", 2), [("P001", _STEEL, 2)], ['1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW 18']) + ["SA001", "P001"]))
    assert (sub["number"], sub["level"], sub["required"]) == ("SA001", "subassembly", 2)
    assert (sub["rows"][0]["material"], sub["rows"][0]["thickness"]) == ("316 Stainless Steel", '1/8"') and sub["hardware"] == [{"text": '1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW', "qty": 18}]
    cover = drawings.parse_assembly_page("\n".join(["COVER", "02. SEE INDIVIDUAL SHEETS FOR QUANTITIES", "BILL OF MATERIALS", f"P001 {_STEEL} 6", "HARDWARE", "W"]))
    assert cover["cover"] and cover["number"] is None and cover["rows"][0]["qty"] == 6
    assert drawings.parse_assembly_page("\n".join(_sheet("P001"))) is None                         # a part sheet has no bill of materials


def test_a_drawing_number_is_the_one_that_is_not_in_the_bill_of_materials_even_when_another_sub_assembly_is_a_label_of_the_drawing():
    text_ = "\n".join(_asm("A002", "ASSEMBLIES", ("TWO", 2), [("SA003", "SUBASSEMBLY", 1), ("SA004", "SUBASSEMBLY", 1)]) + ["SA001"])        # (a label of the exploded view, not in the list)
    assert drawings.parse_assembly_page(text_)["number"] == "A002"


def test_a_pdf_of_drawings_gives_the_tree_with_the_quantity_in_one_parent_and_the_totals_the_cover_expects():
    sheets, notes = drawings.read_assemblies(_drawings_pdf())
    assert notes == [] and [(s["number"], s["cover"]) for s in sheets] == [(None, True), ("A001", False), ("SA001", False), ("SA002", False)]
    rows, _ = drawings.read_parts(_drawings_pdf())
    plan = drawings.build_plan(rows, sheets)
    assert [(n["depth"], n["number"], n["level"], n["qty"]) for n in plan["tree"]] == [
        (0, "A001", "assembly", 2), (1, "SA001", "subassembly", 1), (2, "P001", "part", 2), (2, "P004", "part", 3),
        (1, "SA002", "subassembly", 1), (2, "P001", "part", 1), (2, "P002", "part", 1), (2, "P004", "part", 3)]
    assert plan["totals"]["p001"] == 6 and plan["totals"]["p004"] == 12 and plan["totals"]["p002"] == 2 and plan["totals"]["sa001"] == 2
    assert plan["loose"] == ["P006"]                                                                # on the cover, in no assembly
    assert plan["hardware"][0]["qty"] == 8
    assert any("P001: the assembly sheets add up to 6, the cover list says 4" in n for n in plan["notes"])     # the checks: a total that does not agree is said
    assert not any("P004" in n or "P002" in n for n in plan["notes"])
    by = {r["part_number"]: r for r in plan["rows"]}
    assert (by["P001"]["material"], by["P001"].get("source", "sheet")) == ("316 Stainless Steel", "sheet")             # (its own sheet is used)
    assert (by["P004"]["material"], by["P004"]["thickness"], by["P004"]["qty"], by["P004"]["source"]) == ("5052 Aluminum", '3/4"', 12, "assembly")


def test_a_sheet_that_says_a_different_number_is_needed_than_the_tree_gives_is_flagged():
    a001 = _asm("A001", "ASSEMBLIES", ("TWO", 2), [("SA001", "SUBASSEMBLY", 2)])
    sa001 = _asm("SA001", "SUBASSEMBLIES", ("THREE", 3), [("P001", _STEEL, 1)])
    plan = drawings.build_plan([], drawings.read_assemblies(_pdf([a001, sa001]))[0])
    assert plan["totals"]["sa001"] == 4 and any("SA001: its sheet says 3 needed, the tree adds up to 4." in n for n in plan["notes"])


def test_an_item_listed_in_a_sheet_but_with_no_sheet_of_its_own_and_a_wrong_level_are_said_not_made_up():
    a001 = _asm("A001", "ASSEMBLIES", ("ONE", 1), [("SA009", "SUBASSEMBLY", 1), ("A005", "ASSEMBLY", 1)])
    plan = drawings.build_plan([], drawings.read_assemblies(_pdf([a001]))[0])
    assert [n["number"] for n in plan["tree"]] == ["A001", "SA009"]
    assert any("SA009 is listed in A001 but has no sheet of its own" in n for n in plan["notes"])
    assert any("A005 (assembly) is listed on the sheet of A001" in n for n in plan["notes"])


def _ready_for_tree():
    for letter in "JLCKFWN":
        steps.set_department(letter, f.department("D" + letter))
    generate.add_rule("316 Stainless Steel", '1/8"', "L")
    generate.add_rule("5052 Aluminum", '3/4"', "J")
    job, sc = _scope()
    rows, _ = drawings.read_parts(_drawings_pdf())
    sheets, _ = drawings.read_assemblies(_drawings_pdf())
    return sc, drawings.build_plan(rows, sheets)


def test_apply_builds_the_whole_tree_in_an_empty_scope_with_materials_routes_and_ready_to_generate():
    sc, plan = _ready_for_tree()
    before = drawings.preview(sc, plan["rows"], False, True, plan["tree"])
    assert {r["part_number"]: r["status"] for r in before}["P001"] == "will be added" and {r["part_number"]: r["needs"] for r in before}["P004"] == 12
    assert {r["status"] for r in drawings.tree_preview(sc, plan)} == {"will be added"}
    res = drawings.apply(sc, plan["rows"], False, True, plan["tree"])
    assert res["tree"] == {"assembly": 1, "subassembly": 2, "part": 3} and res["linked"] == 7 and res["asm_routes"] == 3
    got = items.items_df([sc]).set_index("part_number")
    assert {n: int(got.loc[n, "qty_needed"]) for n in got.index} == {"A001": 2, "SA001": 2, "SA002": 2, "P001": 6, "P002": 2, "P004": 12}
    assert (got.loc["P004", "material"], got.loc["P004", "thickness"], got.loc["P004", "level"], got.loc["SA001", "level"]) == ("5052 Aluminum", '3/4"', "part", "subassembly")
    routes = steps.routes([int(i) for i in got["id"]])
    assert routes[int(got.loc["P004", "id"])] == ["J"] and routes[int(got.loc["P001", "id"])] == ["L"]
    assert routes[int(got.loc["A001", "id"])] == ["N"] and routes[int(got.loc["SA002", "id"])] == ["N"]
    assert items.violations() == []
    assert "P006" not in got.index                                                                    # in no assembly: only when asked
    plan2 = generate.plan(sc)                                                                         # ready: the generator has what it needs
    assert plan2["blocked"] == [] and {t["step"] for t in plan2["tasks"]} == {"J", "L", "N"}
    again = drawings.apply(sc, plan["rows"], False, True, plan["tree"])                               # twice: nothing changes
    assert again["tree"] == {"assembly": 0, "subassembly": 0, "part": 0} and again["asm_routes"] == 0 and again["set"] == 0
    assert {r["status"] for r in drawings.tree_preview(sc, plan)} == {"already in this scope"}


def test_parts_in_no_assembly_are_added_only_when_asked_and_routes_off_leaves_every_route_alone():
    sc, plan = _ready_for_tree()
    res = drawings.apply(sc, plan["rows"], True, False, plan["tree"])
    got = items.items_df([sc]).set_index("part_number")
    assert res["added"] == 1 and int(got.loc["P006", "qty_needed"]) == 6 and res["routes"] == 0 and res["asm_routes"] == 0
    assert steps.routes([int(i) for i in got["id"]]) == {}


def test_the_tree_is_refused_whole_when_an_item_is_in_the_way_and_nothing_is_added():
    sc, plan = _ready_for_tree()
    f.item(sc, "SA001", 1, level="part")                                                              # the scope has a PART called SA001
    assert any("in the way" in r["status"] for r in drawings.tree_preview(sc, plan))
    with pytest.raises(ValueError, match="SA001 is already in this scope as a part"):
        drawings.apply(sc, plan["rows"], False, True, plan["tree"])
    assert set(items.items_df([sc])["part_number"]) == {"SA001"}


def test_a_new_material_is_flagged_in_the_preview_and_the_tree_is_off_without_assembly_drawings():
    sc, plan = _ready_for_tree()
    steel = {r["part_number"]: r for r in drawings.preview(sc, plan["rows"], False, True, plan["tree"])}
    assert steel["P001"]["new_material"] is False                                                     # 316 stainless is in a rule
    other = [dict(plan["rows"][0], part_number="P099", material="Titanium", thickness='1/4"')]
    assert drawings.preview(sc, other)[0]["new_material"] is True
    plan_only_parts = drawings.build_plan(plan["rows"], [])
    assert plan_only_parts["tree"] == [] and plan_only_parts["loose"] == []


# ---------------------------------------------------------------- the drawing's material is the substrate of a sheet in Setups, its size the sheet's thickness
def _sheet_material(name, substrate, thickness, unit="mm", length=2440, width=1220, step=None) -> int:
    """A material of Setups > Materials: a sheet with a substrate and a thickness (length and width only to prove they are not looked at), and its cutting step."""
    from sqlalchemy import text
    with db.get_engine().begin() as conn:
        t = conn.execute(text("SELECT id FROM material_types WHERE name = 'Raw material'")).scalar() or conn.execute(text("INSERT INTO material_types (name) VALUES ('Raw material') RETURNING id")).scalar()
        c = conn.execute(text("SELECT id FROM material_categories WHERE type_id = :t AND name = 'Sheet'"), {"t": t}).scalar() or \
            conn.execute(text("INSERT INTO material_categories (type_id, name) VALUES (:t, 'Sheet') RETURNING id"), {"t": t}).scalar()
        sub = conn.execute(text("SELECT id FROM material_substrates WHERE category_id = :c AND lower(name) = lower(:n)"), {"c": c, "n": substrate}).scalar() or \
            conn.execute(text("INSERT INTO material_substrates (category_id, name) VALUES (:c, :n) RETURNING id"), {"c": c, "n": substrate}).scalar()
    mid = services.create_material(name, "sheet", 0, 0, t, c, sub, thickness, length, width, size_unit=unit)
    if step:
        generate.set_material_rule(name, step)
    return mid


def test_a_drawing_matches_the_sheet_with_its_substrate_and_thickness_whatever_its_length_and_width():
    for letter in "LJ":
        steps.set_department(letter, f.department("D" + letter))
    _sheet_material("316SS 1/8 48x96", "316 Stainless Steel", 3.175, "mm", 2440, 1220, "L")
    _sheet_material("316SS 1/8 60x120", "316 Stainless Steel", 0.125, "in", 120, 60, "L")            # the same sheet in inches, another size
    _sheet_material("5052 3/4 sheet", "5052 Aluminum", 19.05, "mm", 3000, 1500, "J")
    mats, rules = generate.sheet_materials(), generate.rules_df()
    assert round(float(mats["inches"].iloc[0]), 4) == 0.125 and round(float(mats["inches"].iloc[2]), 4) == 0.75
    assert [h["name"] for h in generate.setups_match("316 STAINLESS STEEL", '1/8"', mats)] == ["316SS 1/8 48x96", "316SS 1/8 60x120"]
    assert generate.rule_step("316 Stainless Steel", '1/8"', rules, mats) == "L"
    assert generate.rule_step("5052 aluminum", '3/4"', rules, mats) == "J" and generate.rule_step("5052 aluminum", ".75", rules, mats) == "J"
    assert generate.setups_match("316 Stainless Steel", '1/4"', mats) == []                           # another thickness: another sheet
    assert generate.setups_match("304 Stainless Steel", '1/8"', mats) == [] and generate.setups_match("316 Stainless Steel", None, mats) == []
    assert generate.rule_step("316 Stainless Steel", '1/8"', rules) is None                            # (without the sheets, as before: the rules typed with a material only)


def test_a_sheet_without_a_cutting_rule_is_named_in_the_reason_and_a_missing_sheet_says_so():
    _sheet_material("316SS 1/8", "316 Stainless Steel", 3.175, step=None)
    mats = generate.sheet_materials()
    assert generate.rule_step("316 Stainless Steel", '1/8"', generate.rules_df(), mats) is None
    assert generate.why_no_rule("316 Stainless Steel", '1/8"', mats) == "the material 316SS 1/8 in Setups has no cutting rule (choose its step in Setups > Materials)"
    assert generate.why_no_rule("A36 Steel", '1/8"', mats).startswith('no material in Setups has the substrate A36 Steel and the thickness 1/8"')
    assert generate.why_no_rule("A36 Steel", None, mats) == "the drawing gives no material or thickness"


def test_a_substrate_with_fewer_words_matches_and_the_one_that_says_the_most_wins():
    _sheet_material("Steel 1/8", "Steel", 3.175, step="J")
    _sheet_material("Stainless 1/8", "Stainless steel", 3.175, step="L")
    _sheet_material("Stainless 1/4", "Stainless steel", 6.35, step="J")
    mats, rules = generate.sheet_materials(), generate.rules_df()
    assert [h["name"] for h in generate.setups_match("316 Stainless Steel", '1/8"', mats)] == ["Stainless 1/8"]      # (Steel also fits, but says less)
    assert generate.rule_step("316 Stainless Steel", '1/8"', rules, mats) == "L"
    assert generate.rule_step("A36 Steel", '1/8"', rules, mats) == "J"
    assert generate.setups_match("Stainless Steel 316", '1/8"', mats)[0]["name"] == "Stainless 1/8"                  # the order of the words does not matter
    assert generate.setups_match("Stainless steel", '1/8"', mats)[0]["exact"] is True


def test_reading_the_drawings_finds_the_cutting_rule_in_the_setups_materials_and_the_generator_makes_the_tasks():
    for letter in "LJCKFWN":
        steps.set_department(letter, f.department("D" + letter))
    _sheet_material("316SS 1/8 48x96", "316 Stainless Steel", 3.175, "mm", 2440, 1220, "L")
    _sheet_material("5052AL 3/4 60x120", "5052 Aluminum", 0.75, "in", 120, 60, "J")                      # no rule typed anywhere else
    job, sc = _scope()
    rows, _ = drawings.read_parts(_drawings_pdf())
    sheets, _ = drawings.read_assemblies(_drawings_pdf())
    plan = drawings.build_plan(rows, sheets)
    prev = {r["part_number"]: r for r in drawings.preview(sc, plan["rows"], False, True, plan["tree"])}
    assert prev["P001"]["setups"] == "316SS 1/8 48x96" and prev["P001"]["route"] == ["L"] and prev["P004"]["route"] == ["J"] and prev["P004"]["setups"] == "5052AL 3/4 60x120"
    assert prev["P001"]["new_material"] is False
    drawings.apply(sc, plan["rows"], False, True, plan["tree"])
    assert {t["step"] for t in generate.plan(sc)["tasks"]} == {"L", "J", "N"}
    other = [dict(plan["rows"][0], part_number="P099", material="Titanium", thickness='1/4"')]
    assert drawings.preview(sc, other)[0]["new_material"] is True


# ---------------------------------------------------------------- rolling, press brake and fitting are found by what the steps are for, not by their letter
def _letters_changed():
    """The steps of a shop that gave its own letters: RL is Rolling, PB is Press brake, FT is Fitting, LS is the laser."""
    for old, new in (("C", "RL"), ("K", "PB"), ("N", "FT"), ("L", "LS")):
        steps.rename(old, new)
    for letter in ("RL", "PB", "FT", "LS"):
        steps.set_department(letter, f.department("D" + letter))


def test_the_bends_give_the_steps_that_are_rolling_and_press_brake_whatever_their_letters():
    _letters_changed()
    brake, roll = {"radius": 0.125}, {"radius": 14.9}
    assert drawings.bend_steps([brake], '1/8"') == ["PB"] and drawings.bend_steps([roll], '1/8"') == ["RL"]
    assert drawings.bend_steps([brake, roll], '1/8"') == ["RL", "PB"]
    steps.set_role("PB", "roll")                                                      # rolling moved to another step: the letters follow what is chosen
    assert drawings.bend_steps([roll], '1/8"') == ["PB"] and drawings.bend_steps([brake], '1/8"') == []


def test_reading_the_drawings_routes_and_generates_with_the_renamed_steps_and_says_what_is_missing():
    _letters_changed()
    _sheet_material("316SS 1/8", "316 Stainless Steel", 3.175, step="LS")
    job, sc = _scope()
    f.item(sc, "P001", 6)
    f.item(sc, "P007", 6)
    rows, _ = drawings.read_parts(_pdf([_sheet("P001", bends=['UP 180\u00b0 R 14 7/8"']), _sheet("P007", bends=['UP 90\u00b0 R 1/8"'])]))
    prev = {r["part_number"]: r for r in drawings.preview(sc, rows)}
    assert prev["P001"]["route"] == ["LS", "RL"] and prev["P007"]["route"] == ["LS", "PB"]
    drawings.apply(sc, rows)
    assert steps.routes([db.scalar("SELECT id FROM scope_items WHERE part_number = 'P001'")]) == {int(db.scalar("SELECT id FROM scope_items WHERE part_number = 'P001'")): ["LS", "RL"]}
    assert {t["step"] for t in generate.plan(sc)["tasks"]} == {"LS", "RL", "PB"}
    steps.set_role("PB", None)                                                        # no step is the press brake any more: said, with what to do
    again = {r["part_number"]: r for r in drawings.preview(sc, rows)}
    f.item(sc, "P008", 3)
    row8, _ = drawings.read_parts(_pdf([_sheet("P008", bends=['UP 90\u00b0 R 1/8"'])]))
    note = drawings.preview(sc, row8)[0]["route_note"]
    assert note == "no step is marked as Press brake in Setups > Steps (open the step there and choose what it is for), so no route" and again["P001"]["route"] is None


def test_an_assembly_goes_through_the_fitting_step_whatever_its_letter_and_none_is_left_out_with_a_reason():
    _letters_changed()
    job, sc = _scope()
    a = f.item(sc, "A001", 2, level="assembly")
    assert [t["step"] for t in generate.plan(sc)["tasks"]] == ["FT"]
    steps.set_role("FT", None)
    plan = generate.plan(sc)
    assert plan["tasks"] == [] and any("no step is marked as Assembly (fitting): A001" in n for n in plan["notes"])
    assert a


# ---------------------------------------------------------------- the assembly sheets do not say how many are needed
def _uncounted(number, level_word, rows):
    """An assembly sheet with no '... REQUIRED' note."""
    return [line for line in _asm(number, level_word, ("ONE", 1), rows) if "REQUIRED" not in line]


def _plan(*pages, part_rows=(), counts=None):
    return drawings.build_plan(list(part_rows), drawings.read_assemblies(_pdf(list(pages)))[0], counts)


def _tops(plan):
    return [(t["number"], t["qty"], t["how"]) for t in plan["tops"]]


def test_the_number_of_assemblies_is_worked_out_from_the_sub_assemblies_that_say_how_many_are_needed():
    plan = _plan(_uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 2)]), _asm("SA001", "SUBASSEMBLIES", ("SIX", 6), [("P001", _STEEL, 1)]))
    assert _tops(plan) == [("A001", 3, "worked out")] and plan["totals"]["sa001"] == 6 and plan["totals"]["p001"] == 6
    assert plan["worked"] == ["A001: the drawings do not say how many are needed. 3 was worked out: SA001 needs 6 (from its sheet) and one A001 takes 2."]
    assert plan["notes"] == []


def test_it_is_worked_out_from_the_parts_when_no_sheet_says_a_number():
    a001 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1)])
    sa001 = _uncounted("SA001", "SUBASSEMBLIES", [("P001", _STEEL, 4)])
    cover = ["COVER", "BILL OF MATERIALS", "PART MATERIAL TYPE SIZE QUANTITY", f"P001 {_STEEL} 20", "W"]
    assert _tops(_plan(cover, a001, sa001)) == [("A001", 5, "worked out")]
    sheet = {"part_number": "P001", "material": "316 Stainless Steel", "thickness": '1/8"', "finish": "", "qty": 12, "job": None, "bends": [], "page": 1}
    assert _tops(_plan(a001, sa001, part_rows=[sheet])) == [("A001", 3, "worked out")]          # only the part drawing says a quantity


def test_two_assemblies_that_share_everything_are_worked_out_together():
    a001 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 1)])
    a002 = _uncounted("A002", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 3)])
    plan = _plan(a001, a002, _asm("SA001", "SUBASSEMBLIES", ("FIVE", 5), [("P001", _STEEL, 1)]), _asm("SA002", "SUBASSEMBLIES", ("NINE", 9), [("P002", _STEEL, 1)]))
    assert _tops(plan) == [("A001", 3, "worked out"), ("A002", 2, "worked out")] and plan["notes"] == []


def test_when_the_quantities_do_not_agree_the_most_common_answer_is_taken_and_it_says_so():
    a001 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 1), ("SA003", "SUBASSEMBLY", 1)])
    subs = [_asm(n, "SUBASSEMBLIES", (w, q), [(p, _STEEL, 1)]) for n, p, w, q in
            (("SA001", "P001", "TWO", 2), ("SA002", "P002", "TWO", 2), ("SA003", "P003", "SEVEN", 7))]
    plan = _plan(a001, *subs)
    assert _tops(plan) == [("A001", 2, "worked out")]
    assert "A001: not every quantity on the drawings gives 2. Check the number." in plan["notes"]
    assert any("SA003: its sheet says 7 needed, the tree adds up to 2." in n for n in plan["notes"])


def test_with_nothing_to_go_on_one_is_taken_and_the_person_can_put_the_right_number():
    a001 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 2)])
    sa001 = _uncounted("SA001", "SUBASSEMBLIES", [("P001", _STEEL, 1)])
    plan = _plan(a001, sa001)
    assert _tops(plan) == [("A001", 1, "not known")] and any("so 1 was taken" in n for n in plan["notes"])
    mine = _plan(a001, sa001, counts={"A001": 4})
    assert _tops(mine) == [("A001", 4, "yours")] and mine["totals"]["p001"] == 8 and not any("so 1 was taken" in n for n in mine["notes"])


def test_reading_again_corrects_a_scope_that_was_built_with_the_wrong_number():
    _job, sc = _scope()
    a001 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 2)])
    sa001 = _uncounted("SA001", "SUBASSEMBLIES", [("P001", _STEEL, 1)])
    first = _plan(a001, sa001)
    drawings.apply(sc, first["rows"], False, False, first["tree"])                                   # built with 1 assembly
    better = _plan(a001, sa001, counts={"A001": 3})
    status = {r["number"]: r["status"] for r in drawings.tree_preview(sc, better, False)}
    assert status == {"A001": "quantity changes from 1 to 3", "SA001": "quantity changes from 2 to 6", "P001": "quantity changes from 2 to 6"}
    assert {r["part_number"]: r["needs"] for r in drawings.preview(sc, better["rows"], False, False, better["tree"])}["P001"] == 6
    res = drawings.apply(sc, better["rows"], False, False, better["tree"])
    got = items.items_df([sc]).set_index("part_number")
    assert {n: int(got.loc[n, "qty_needed"]) for n in got.index} == {"A001": 3, "SA001": 6, "P001": 6}
    assert sorted(res["changed"]) == [("A001", 1, 3), ("P001", 2, 6), ("SA001", 2, 6)] and items.violations() == []


# ---------------------------------------------------------------- an assembly drawing with two sheets: the total of every part, and what one assembly is made of
_TOTALS = {"P001": 20, "P004": 60, "P007": 10, "P008": 10}


def _male_and_female(page2):
    """Ten assemblies of one male side (SA001) and one female side (SA002). Page 1, numbered A001, lists every part of all ten."""
    page1 = _uncounted("A001", "ASSEMBLIES", [(p, _STEEL, q) for p, q in _TOTALS.items()])
    sides = [_asm(n, "SUBASSEMBLIES", ("TEN", 10), [(p, _STEEL, q) for p, q in rows]) for n, rows in
             (("SA001", [("P001", 1), ("P004", 3), ("P007", 1)]), ("SA002", [("P001", 1), ("P004", 3), ("P008", 1)]))]
    return [page1, *page2, *sides]


@pytest.mark.parametrize("page2", [
    [_uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1), ("SA002", "SUBASSEMBLY", 1)])],           # what one is made of
    [_uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 10), ("SA002", "SUBASSEMBLY", 10)])],         # the totals of all ten
    [],                                                                                                     # no such list at all
], ids=["per assembly", "in totals", "no second list"])
def test_a_list_of_the_totals_is_not_taken_for_what_one_assembly_is_made_of(page2):
    plan = _plan(*_male_and_female(page2))
    assert _tops(plan) == [("A001", 10, "worked out")]
    assert [(n["number"], n["level"], n["qty"]) for n in plan["tree"] if n["depth"] < 2] == [
        ("A001", "assembly", 10), ("SA001", "subassembly", 1), ("SA002", "subassembly", 1)]
    assert {k: plan["totals"][k.lower()] for k in _TOTALS} == _TOTALS and plan["loose"] == []
    assert not any("add up" in n or "two sheets" in n for n in plan["notes"]) and plan["worked"]


def test_another_number_of_assemblies_shares_the_totals_out_again():
    plan = _plan(*_male_and_female([]), counts={"A001": 5})
    assert _tops(plan) == [("A001", 5, "yours")] and plan["totals"]["sa001"] == 10 and plan["totals"]["p004"] == 60
    odd = _plan(*_male_and_female([]), counts={"A001": 3})
    assert any("do not split evenly into 3" in n for n in odd["notes"])


def test_a_drawing_number_says_whether_it_is_an_assembly_or_a_sub_assembly():
    plan = _plan(_uncounted("A001", "ASSEMBLIES", [("P001", _STEEL, 2)]))
    assert [(n["number"], n["level"]) for n in plan["tree"]] == [("A001", "assembly"), ("P001", "part")]


def test_a_bend_is_read_without_a_degree_sign_and_when_it_reads_back_to_front():
    text_ = "\n".join(['UP  95.2  R 3/32"', ' R 3/32" DOWN  95 ', 'UP  90°  R 3/32"', 'SET UP 2 PEOPLE', 'R 5" TYP'])
    assert [(b["dir"], b["angle"], round(b["radius"], 5)) for b in drawings.parse_bends(text_)] == [
        ("UP", 95.2, 0.09375), ("UP", 90.0, 0.09375), ("DOWN", 95.0, 0.09375)]


def test_the_hardware_of_a_list_of_totals_is_not_counted_again_for_every_sheet():
    screw = '1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW'
    page1 = _uncounted("A001", "ASSEMBLIES", [("P001", _STEEL, 4)])
    page1[page1.index("- - - - -")] = f"{screw} 8"
    page2 = _uncounted("A001", "ASSEMBLIES", [("SA001", "SUBASSEMBLY", 1)])
    sa001 = _asm("SA001", "SUBASSEMBLIES", ("FOUR", 4), [("P001", _STEEL, 1)], [f"{screw} 2"])
    assert [h["qty"] for h in _plan(page1, page2, sa001)["hardware"]] == [8]
