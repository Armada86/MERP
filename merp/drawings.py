"""Read the title block of part drawings (PDF): the drawing number (the part number), the material and its thickness, the finish and the quantity.
Only reads text the PDF carries (a scan has none). Nothing here touches the database: the screen shows what was read and the person applies it."""
import io
import re

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 400
_ID = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,3}\d{3,4})(?![A-Za-z0-9])")
_JOB = re.compile(r"(?<![0-9])(\d{2}-\d{3})(?![0-9])")
_THICK = re.compile(r"^(?P<mat>.+?)\s+(?P<t>(?:\d+(?:\.\d+)?|\.\d+)(?:[ -]\d+/\d+|/\d+)?\s*(?:\"|\u201d|\u2033|MM|IN|INCH)?)\s*THICK(?:NESS)?\s*$", re.I)
_FORM = re.compile(r"\s+(PLATE|SHEET|BAR|COIL|STOCK)$", re.I)
_QTY = re.compile(r"\[(\d{1,7})\]")
_QTY_LINE = re.compile(r"^[A-Z][A-Z \-]*\[\d{1,7}\]$")                    # SIX [6]
_FINISH = re.compile(r"^[A-Z0-9][A-Z0-9 \-/]{1,19}$")                       # MT-02, MILL


def nice(text: str) -> str:
    """CAPITALS to Capitals; a word with a digit in it (316, A36, 5052) stays as it is."""
    return " ".join(w if any(c.isdigit() for c in w) else w.capitalize() for w in " ".join(text.split()).split())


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
    return {"part_number": number, "material": material, "thickness": thickness, "finish": finish, "qty": qty, "job": job}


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
def preview(scope_id: int, rows: list[dict], add_missing: bool = False) -> list[dict]:
    """What applying the sheets would do, row by row (nothing is written). Each row gets: status, item_id (None when the scope has no such part), needs (what the
    scope needs of it), and the material and thickness in the spelling the lists already have (so 5052 ALUMINUM becomes the 5052 aluminum already there)."""
    from merp import generate, items
    have = {r.part_number.lower(): r for r in items.items_df([int(scope_id)]).itertuples()}
    mats, thick = generate.options()
    pick_m = {generate._norm(x): x for x in mats}
    pick_t = {generate._norm(x, True): x for x in thick}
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
        if it is None:
            row["status"] = "will be added" if add_missing else "not in this scope"
        elif (generate.util_nn(it.material) or "") == row["material"] and (generate.util_nn(it.thickness) or "") == row["thickness"]:
            row["status"] = "already set"
        else:
            row["status"] = "will be set"
        out.append(row)
    return out


def apply(scope_id: int, rows: list[dict], add_missing: bool = False) -> dict:
    """Put the material and thickness of the sheets on the parts of the scope (and add the parts that are not there, with the quantity of the drawing, when asked).
    Returns {set, added, same, skipped}. ValueError when a rule of items.py refuses."""
    from merp import items
    plan = preview(scope_id, rows, add_missing)
    added = 0
    if add_missing:
        new = [r for r in plan if r["item_id"] is None and r["qty"]]
        if new:
            items.add_items(int(scope_id), "part", [(r["part_number"], int(r["qty"]), "") for r in new])
            added = len(new)
            plan = preview(scope_id, rows, add_missing)
    groups: dict[tuple, list[int]] = {}
    for r in plan:
        if r["item_id"] is not None and r["status"] in ("will be set", "will be added"):
            groups.setdefault((r["material"], r["thickness"]), []).append(r["item_id"])
    n = 0
    for (m, t), ids in groups.items():
        n += items.set_material(ids, m, t)
    return {"set": n, "added": added, "same": sum(r["status"] == "already set" for r in plan),
            "skipped": sum(r["item_id"] is None for r in plan)}
