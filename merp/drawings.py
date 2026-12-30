"""Read the title block of part drawings (PDF): the drawing number (the part number), the material and its thickness, the finish and the quantity.
Only reads text the PDF carries (a scan has none). Nothing here touches the database: the screen shows what was read and the person applies it."""
import io
import re

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 400
_ID = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,3}\d{3,4})(?![0-9])")                 # (some PDF readers glue the next word to it: P014ALL UNITS ARE IMPERIAL)
_JOB = re.compile(r"(?<![0-9])(\d{2}-\d{3})(?![0-9])")
_THICK = re.compile(r"^(?P<mat>.+?)\s+(?P<t>(?:\d+(?:\.\d+)?|\.\d+)(?:[ -]\d+/\d+|/\d+)?\s*(?:\"|\u201d|\u2033|MM|IN|INCH)?)\s*THICK(?:NESS)?\s*$", re.I)
_FORM = re.compile(r"\s+(PLATE|SHEET|BAR|COIL|STOCK)$", re.I)
_BEND = re.compile(r"(UP|DOWN)\s+(\d+(?:\.\d+)?)\s*\u00b0\s*R\s*(\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|\.\d+)", re.I)     # UP 180 deg R 14 7/8"
ROLL_STEP, BRAKE_STEP = "C", "K"
ROLL_RADIUS_IN = 1.0                                                        # an inside radius of at least this, and 10 times the thickness: rolled
_QTY = re.compile(r"\[(\d{1,7})\]")
_QTY_LINE = re.compile(r"^[A-Z][A-Z \-]*\[\d{1,7}\]$")                    # SIX [6]
_FINISH = re.compile(r"^[A-Z0-9][A-Z0-9 \-/]{1,19}$")                       # MT-02, MILL


def nice(text: str) -> str:
    """CAPITALS to Capitals; a word with a digit in it (316, A36, 5052) stays as it is."""
    return " ".join(w if any(c.isdigit() for c in w) else w.capitalize() for w in " ".join(text.split()).split())


def inches(text_: str | None) -> float | None:
    """'14 7/8' -> 14.875, '5/64' -> 0.078, '.250' -> 0.25, '3 mm' -> 0.118; None when it is not a measure."""
    s = str(text_ or "").strip().lower().replace('"', "").replace("\u201d", "").replace("\u2033", "")
    mm = s.endswith("mm")
    s = s[:-2].strip() if mm else s
    try:
        total = 0.0
        for part in s.split():
            total += (int(part.split("/")[0]) / int(part.split("/")[1])) if "/" in part else float(part)
    except (ValueError, ZeroDivisionError):
        return None
    return total / 25.4 if mm else (total or None)


def bend_kind(radius: float, thickness: float | None) -> str:
    """'roll' for a large inside radius (a half cylinder: R 14"), 'brake' for a tight one (R 1/8" or 5/64": a press brake bend)."""
    return "roll" if radius >= max(ROLL_RADIUS_IN, 10 * (thickness or 0)) else "brake"


def bend_steps(bends: list[dict], thickness: str | None) -> list[str]:
    """The steps the bends of a part need, in the order of the work: rolling (C) then press brake (K); each once."""
    t = inches(thickness)
    kinds = {bend_kind(b["radius"], t) for b in bends}
    return ([ROLL_STEP] if "roll" in kinds else []) + ([BRAKE_STEP] if "brake" in kinds else [])


def parse_bends(text_: str) -> list[dict]:
    """The bend callouts of a sheet ('UP 90 deg R 1/8"'): [{dir, angle, radius}] with the radius in inches."""
    out = []
    for m in _BEND.finditer(text_ or ""):
        r, a = inches(m.group(3)), float(m.group(2))
        if r and 0 < a <= 360:
            out.append({"dir": m.group(1).upper(), "angle": a, "radius": r})
    return out


def parse_material(line: str) -> tuple[str, str] | None:
    """'316 STAINLESS STEEL PLATE 1/8" THICK' -> ('316 Stainless Steel', '1/8"'); None when the line does not say a thickness."""
    m = _THICK.match(" ".join(line.replace("\u201d", '"').replace("\u2033", '"').split()))
    if not m:
        return None
    thick = m.group("t").strip().replace(" IN", "").replace("INCH", "").strip()
    if thick.upper().endswith("IN"):
        thick = thick[:-2].strip()
    if thick and thick[-1].isdigit() and not thick.upper().endswith("MM"):
        thick += '"'                                                               # (a thickness with no unit is inches)
    return nice(_FORM.sub("", m.group("mat").strip())), thick.lower().replace(" mm", " mm")


def parse_page(text: str) -> dict | None:
    """The title block of one page, or None when the page has none (a cover, an assembly sheet).
    {part_number, material, thickness, finish, qty, job}; part_number is None when the page has no single drawing number."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not any(ln.upper().startswith("MATERIAL") for ln in lines):
        return None
    mat = next(((i, parse_material(ln)) for i, ln in enumerate(lines) if "THICK" in ln.upper() and parse_material(ln)), None)
    if mat is None:
        return None
    i, (material, thickness) = mat
    q = next((k for k, ln in enumerate(lines) if _QTY_LINE.match(ln)), None)                        # (the values of the title block are not always in the same order)
    qty = int(_QTY.search(lines[q]).group(1)) if q is not None else None
    finish = next((c for c in ([lines[q - 1]] if q else []) + [lines[i + 1] if i + 1 < len(lines) else ""] if _FINISH.match(c)), "")
    ids = []
    for ln in lines:
        ids += _ID.findall(ln)
    ids = sorted(set(ids))
    alone = [ln for ln in lines if _ID.fullmatch(ln)]
    number = ids[0] if len(ids) == 1 else (alone[0] if len(set(alone)) == 1 else None)
    job = next((m.group(1) for ln in lines for m in [_JOB.search(ln)] if m), None)
    return {"part_number": number, "material": material, "thickness": thickness, "finish": finish, "qty": qty, "job": job, "bends": parse_bends(text)}


def read_parts(data: bytes) -> tuple[list[dict], list[str]]:
    """Every part sheet of a PDF: ([parsed sheets, each with its page], [what could not be read]). Raises ValueError for a file that is not a readable PDF."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    if len(data) > MAX_BYTES:
        raise ValueError("This file is too big (25 MB at most).")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("This PDF is protected with a password.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"This PDF has too many pages ({MAX_PAGES} at most).")
        out, notes = [], []
        for n, page in enumerate(reader.pages, 1):
            info = parse_page(page.extract_text() or "")
            if info is None:
                continue
            info["page"] = n
            if info["part_number"] is None:
                notes.append(f"Page {n}: it has a material but no single drawing number, so it was left out.")
                continue
            out.append(info)
        return out, notes
    except (PyPdfError, KeyError, ValueError, OSError, RecursionError) as ex:
        if isinstance(ex, ValueError) and not isinstance(ex, PyPdfError):
            raise
        raise ValueError("This file could not be read as a PDF.") from ex


# ---------------------------------------------------------------- putting what was read on the parts of a scope
def preview(scope_id: int, rows: list[dict], add_missing: bool = False, set_routes: bool = True) -> list[dict]:
    """What applying the sheets would do, row by row (nothing is written). Each row gets: status, item_id (None when the scope has no such part), needs (what the
    scope needs of it), and the material and thickness in the spelling the lists already have (so 5052 ALUMINUM becomes the 5052 aluminum already there)."""
    from merp import generate, items, steps
    have = {r.part_number.lower(): r for r in items.items_df([int(scope_id)]).itertuples()}
    mats, thick = generate.options()
    pick_m = {generate._norm(x): x for x in mats}
    pick_t = {generate._norm(x, True): x for x in thick}
    rules = generate.rules_df()
    active = set(steps.steps_df()["letter"])
    old = steps.routes([int(x.id) for x in have.values()])
    out, seen = [], set()
    for r in rows:
        if r["part_number"].lower() in seen:
            continue
        seen.add(r["part_number"].lower())
        row = dict(r)
        row["material"] = pick_m.get(generate._norm(r["material"]), r["material"])
        row["thickness"] = pick_t.get(generate._norm(r["thickness"], True), r["thickness"])
        it = have.get(r["part_number"].lower())
        row["item_id"] = int(it.id) if it is not None else None
        row["needs"] = int(it.qty_needed) if it is not None else None
        # the route: the cutting step of the rule that fits, then rolling (C) and / or press brake (K) when the sheet shows bends (none: the cutting step only); a part that has a route keeps it
        row["route"], row["route_note"] = None, ""
        want = bend_steps(r.get("bends") or [], row["thickness"])
        if set_routes:                                                            # (a flat part gets its cutting step only, so the Steps column shows it)
            cut = generate.rule_step(row["material"], row["thickness"], rules)
            have_route = old.get(int(it.id), []) if it is not None else []
            kind = " and ".join(("rolling" if s == ROLL_STEP else "press brake") for s in want)
            if have_route:
                row["route_note"] = f"keeps its route {' '.join(have_route)} (the drawing shows {kind})" if want else ""
            elif cut is None:
                row["route_note"] = (f"needs {kind}, but no" if want else "no") + " cutting rule fits its material and thickness, so no route"
            elif not set(want) <= active:
                row["route_note"] = "a step is switched off in Setups > Steps, so no route"
            else:
                row["route"] = list(dict.fromkeys([cut] + want))
        row["bends_text"] = ", ".join(f"{b['dir'].lower()} {b['angle']:g}\u00b0 R{b['radius']:.3g}" for b in (r.get("bends") or []))
        same = it is not None and (generate.util_nn(it.material) or "") == row["material"] and (generate.util_nn(it.thickness) or "") == row["thickness"]
        if it is None:
            row["status"] = "will be added" if add_missing else "not in this scope"
        elif same and row["route"] is None:
            row["status"] = "already set"
        else:
            row["status"] = "will be set"
        out.append(row)
    return out


def apply(scope_id: int, rows: list[dict], add_missing: bool = False, set_routes: bool = True) -> dict:
    """Put the material and thickness of the sheets on the parts of the scope (and add the parts that are not there, with the quantity of the drawing, when asked).
    A part that has no route gets one from its bends (see preview). Returns {set, added, same, skipped, routes, route_locked, notes} (notes: every part that got no route, and why). ValueError when a rule of items.py refuses."""
    from merp import items, steps
    plan = preview(scope_id, rows, add_missing, set_routes)
    added = 0
    if add_missing:
        new = [r for r in plan if r["item_id"] is None and r["qty"]]
        if new:
            items.add_items(int(scope_id), "part", [(r["part_number"], int(r["qty"]), "") for r in new])
            added = len(new)
            plan = preview(scope_id, rows, add_missing, set_routes)
    groups: dict[tuple, list[int]] = {}
    for r in plan:
        if r["item_id"] is not None and r["status"] in ("will be set", "will be added"):
            groups.setdefault((r["material"], r["thickness"]), []).append(r["item_id"])
    n = 0
    for (m, t), ids in groups.items():
        n += items.set_material(ids, m, t)
    routed = locked = 0
    notes = [f"{r['part_number']}: {r['route_note']}." for r in plan if r["route_note"] and r["item_id"] is not None]            # no route made (and why)
    for r in plan:
        if r["item_id"] is not None and r["route"]:
            try:
                steps.set_route(r["item_id"], r["route"])
                routed += 1
            except ValueError as ex:                             # for example pieces are counted through its steps: the route stays as it is
                locked += 1
                notes.append(f"{r['part_number']}: its route stays as it is. {ex}")
    return {"set": n, "added": added, "same": sum(r["status"] == "already set" for r in plan),
            "skipped": sum(r["item_id"] is None for r in plan), "routes": routed, "route_locked": locked, "notes": notes}
