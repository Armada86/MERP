"""Read the title block of part drawings (PDF): the drawing number (the part number), the material and its thickness, the finish and the quantity.
Only reads text the PDF carries (a scan has none). Nothing here touches the database: the screen shows what was read and the person applies it."""
import io
import math
import re
from collections import Counter
from fractions import Fraction

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 400
_ID = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,3}\d{3,4})(?![0-9])")                 # (some PDF readers glue the next word to it: P014ALL UNITS ARE IMPERIAL)
_JOB = re.compile(r"(?<![0-9])(\d{2}-\d{3})(?![0-9])")
_THICK = re.compile(r"^(?P<mat>.+?)\s+(?P<t>(?:\d+(?:\.\d+)?|\.\d+)(?:[ -]\d+/\d+|/\d+)?\s*(?:\"|\u201d|\u2033|MM|IN|INCH)?)\s*THICK(?:NESS)?\s*$", re.I)
_FORM = re.compile(r"\s+(PLATE|SHEET|BAR|COIL|STOCK)$", re.I)
_RADIUS = r"R\s*(\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|\.\d+)"
_BEND = re.compile(r"(UP|DOWN)\s+(\d+(?:\.\d+)?)\s*\u00b0?\s*" + _RADIUS, re.I)     # UP 180 deg R 14 7/8"   (some sheets give no degree sign: UP 95.2 R 3/32")
_BEND_BACK = re.compile(_RADIUS + r'\s*"?\s+(UP|DOWN)\s+(\d+(?:\.\d+)?)', re.I)          # a callout drawn upright can read back to front: R 3/32" DOWN 95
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


def bend_kinds(bends: list[dict], thickness: str | None) -> list[str]:
    """What the bends of a part need, in the order of the work: rolling ('roll') then press brake ('brake'); each once."""
    t = inches(thickness)
    kinds = {bend_kind(b["radius"], t) for b in bends}
    return [k for k in ("roll", "brake") if k in kinds]


def bend_steps(bends: list[dict], thickness: str | None) -> list[str]:
    """The steps the bends of a part need, in the order of the work: the step that is Rolling, then the one that is Press brake (Setups > Steps, whatever their
    letters). A kind that no active step has is left out."""
    from merp import steps
    return [s for s in (steps.role_letter(k) for k in bend_kinds(bends, thickness)) if s]


def _role_missing(kind: str, all_roles: dict) -> str:
    """Why the step for rolling / press brake / assembly cannot be used, in words for the person."""
    from merp import steps
    if all_roles.get(kind):
        return f"the step {all_roles[kind]} ({steps.ROLES[kind]}) is switched off in Setups > Steps"
    return f"no step is marked as {steps.ROLES[kind]} in Setups > Steps (open the step there and choose what it is for)"


def parse_bends(text_: str) -> list[dict]:
    """The bend callouts of a sheet ('UP 90 deg R 1/8"'): [{dir, angle, radius}] with the radius in inches."""
    found = [m.group(1, 2, 3) for m in _BEND.finditer(text_ or "")]
    for line in (text_ or "").splitlines():
        if not _BEND.search(line):
            found += [(m.group(2), m.group(3), m.group(1)) for m in _BEND_BACK.finditer(line)]
    out = []
    for direction, angle, radius in found:
        r, a = inches(radius), float(angle)
        if r and 0 < a <= 360:
            out.append({"dir": direction.upper(), "angle": a, "radius": r})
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


def _page_texts(data: bytes) -> list[str]:
    """The text of every page of a PDF. Raises ValueError for a file that is not a readable PDF, is protected, or is too big."""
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
        return [page.extract_text() or "" for page in reader.pages]
    except (PyPdfError, KeyError, ValueError, OSError, RecursionError) as ex:
        if isinstance(ex, ValueError) and not isinstance(ex, PyPdfError):
            raise
        raise ValueError("This file could not be read as a PDF.") from ex


def read_parts(data: bytes) -> tuple[list[dict], list[str]]:
    """Every part sheet of a PDF: ([parsed sheets, each with its page], [what could not be read]). Raises ValueError for a file that is not a readable PDF."""
    out, notes = [], []
    for n, text_ in enumerate(_page_texts(data), 1):
        info = parse_page(text_)
        if info is None:
            continue
        info["page"] = n
        if info["part_number"] is None:
            notes.append(f"Page {n}: it has a material but no single drawing number, so it was left out.")
            continue
        out.append(info)
    return out, notes


# ---------------------------------------------------------------- the assembly drawings: what every assembly and sub-assembly is made of
_REQUIRED = re.compile(r"\[(\d{1,5})\]\s+(SUB-?ASSEMBL(?:Y|IES)|ASSEMBL(?:Y|IES))\s+REQUIRED", re.I)           # THREE [3] SUBASSEMBLIES REQUIRED
_BOM_ROW = re.compile(r"^([A-Z]{1,3}\d{3,4})\s+(.+?)\s+(\d{1,6})$")                                          # P001 316 STAINLESS STEEL PLATE 1/8" THICK 6
_HW_ROW = re.compile(r"^(\d+/\d+\"?-\d+|#\d+-\d+|M\d{1,2}(?:\s*x\s*[\d.]+)?)\s+(.+?)\s+(\d{1,6})$", re.I)           # 1/4"-20 18-8 STAINLESS STEEL 3/4" BUTTON HEAD SCREW 90
_SUB_WORD = re.compile(r"^SUB-?\s?ASSEMBLY$", re.I)


def _prefix(number: str) -> str:
    return re.match(r"[A-Za-z]+", number).group(0).upper()


def parse_assembly_page(text_: str) -> dict | None:
    """The bill of materials of one page, or None when the page has none (a part sheet). {number (the drawing number of an assembly sheet, None on a cover),
    level ('assembly' | 'subassembly' | None), required (how many the notes say are needed, or None), rows [{number, kind ('part' | 'subassembly' | 'assembly'),
    qty, material, thickness}], hardware [{text, qty}], job, cover}. The drawing number is the one number of the page that is not in its own bill of materials
    and not of the kind of what it lists (an assembly sheet lists sub-assemblies: SA001, so its own number is A001)."""
    lines = [ln.strip() for ln in text_.splitlines() if ln.strip()]
    start = next((i for i, ln in enumerate(lines) if ln.upper().startswith("BILL OF MATERIALS")), None)
    if start is None:
        return None
    rows, hardware, phase = [], [], "bom"
    for ln in lines[start + 1:]:
        if ln.upper().startswith("HARDWARE"):
            phase = "hardware"
            continue
        if phase == "bom":
            m = _BOM_ROW.match(ln)
            if m is None:
                if rows:
                    phase = "between"                                        # (the rows are over: anything else on the page is the drawing)
                continue
            number, middle, qty = m.group(1), " ".join(m.group(2).split()), int(m.group(3))
            if _SUB_WORD.match(middle):
                rows.append({"number": number, "kind": "subassembly", "qty": qty, "material": None, "thickness": None})
            elif middle.upper() == "ASSEMBLY":
                rows.append({"number": number, "kind": "assembly", "qty": qty, "material": None, "thickness": None})
            else:
                mat = parse_material(middle) or (None, None)
                rows.append({"number": number, "kind": "part", "qty": qty, "material": mat[0], "thickness": mat[1]})
        elif phase == "hardware":
            m = _HW_ROW.match(ln)
            if m:
                hardware.append({"text": " ".join(f"{m.group(1)} {m.group(2)}".split()), "qty": int(m.group(3))})
            elif hardware:
                break
    req = next((_REQUIRED.search(ln) for ln in lines if _REQUIRED.search(ln)), None)
    required = int(req.group(1)) if req else None
    level = None if req is None else ("subassembly" if req.group(2).upper().startswith("SUB") else "assembly")
    if level is None and any(r["kind"] != "part" for r in rows):
        level = "assembly"
    inside = {r["number"] for r in rows}
    kinds = {_prefix(r["number"]) for r in rows}
    mine = sorted({ln for ln in lines if _ID.fullmatch(ln) and ln not in inside})
    if len(mine) > 1:                                                          # (a label of the drawing that is of the same kind as the rows is not the drawing's number)
        mine = [x for x in mine if _prefix(x) not in kinds]
    number = mine[0] if len(mine) == 1 else None
    job = next((m.group(1) for ln in lines for m in [_JOB.search(ln)] if m), None)
    return {"number": number, "level": level, "required": required, "rows": rows, "hardware": hardware, "job": job, "cover": number is None and required is None}


def read_assemblies(data: bytes) -> tuple[list[dict], list[str]]:
    """Every sheet with a bill of materials of a PDF: ([parse_assembly_page results with their page], [what could not be read]). A cover (the list of every
    part with its total) comes back with cover True. Raises ValueError for a file that is not a readable PDF."""
    out, notes = [], []
    for n, text_ in enumerate(_page_texts(data), 1):
        info = parse_assembly_page(text_)
        if info is None or not info["rows"]:
            continue
        info["page"] = n
        if info["number"] is None and not info["cover"]:
            notes.append(f"Page {n}: it has a bill of materials but its drawing number could not be told, so it was left out.")
            continue
        out.append(info)
    return out, notes


def _tree_totals(nodes: list[dict]) -> tuple[list[int], dict[str, int]]:
    """What each line of a tree needs in all (its quantity times the ones above it), and the total of every item (an item in several places adds up)."""
    line, item = [0] * len(nodes), {}
    for i, nd in enumerate(nodes):
        line[i] = nd["qty"] if nd["parent"] is None else line[nd["parent"]] * nd["qty"]
        item[nd["number"].lower()] = item.get(nd["number"].lower(), 0) + line[i]
    return line, item


# ---------------------------------------------------------------- how many of each assembly, when its sheet does not say
_FROM = {3: "its sheet", 2: "the list on the cover", 1: "its part drawing"}           # where a quantity is from, the strongest highest


def _solve(unknown: list[str], equations: list[tuple[dict, int]]) -> dict[str, int]:
    """Equations that hold several unknown counts at once ({top: how many of the item in one of it}, how many are needed): the counts they fix for certain."""
    m = [[Fraction(eq.get(u, 0)) for u in unknown] + [Fraction(rhs)] for eq, rhs in equations]
    row, pivots = 0, {}
    for col in range(len(unknown)):
        hit = next((r for r in range(row, len(m)) if m[r][col]), None)
        if hit is None:
            continue
        m[row], m[hit] = m[hit], m[row]
        m[row] = [x / m[row][col] for x in m[row]]
        for r in range(len(m)):
            if r != row and m[r][col]:
                m[r] = [a - m[r][col] * b for a, b in zip(m[r], m[row])]
        pivots[col] = row
        row += 1
    out = {}
    for col, r in pivots.items():
        if not any(m[r][c] for c in range(len(unknown)) if c != col) and m[r][-1] > 0 and m[r][-1].denominator == 1:
            out[unknown[col]] = int(m[r][-1])
    return out


def _work_out_counts(unknown: list[str], known: dict[str, int], inside: dict[str, dict[str, int]], evidence: list[tuple[str, int, int]]) -> tuple[dict, dict]:
    """How many of each top item (an assembly) whose sheet does not say. inside: {item: {top: how many of the item are in ONE of that top}};
    evidence: (item, how many the drawings say are needed, the kind of drawing that says it). A quantity that depends on one unknown assembly only gives that
    count (needed, less what the known ones take, divided by what one takes); where the quantities disagree the one most of them give wins.
    Returns ({top: count}, {top: (the item and quantity it came from, how many quantities give another count)})."""
    counts, why = dict(known), {}
    todo = list(unknown)
    while todo:
        votes: dict[str, Counter] = {}
        proof: dict[tuple, tuple] = {}
        for item, total, kind in evidence:
            tops = [t for t in todo if inside.get(item, {}).get(t)]
            if len(tops) != 1:
                continue
            top = tops[0]
            rest = total - sum(per * counts[t] for t, per in inside[item].items() if t in counts)
            n, over = divmod(rest, inside[item][top])
            seen = votes.setdefault(top, Counter())
            seen[n if (over == 0 and n > 0) else 0] += kind                  # (0: a quantity that fits no whole number of assemblies)
            if over == 0 and n > 0 and (top, n) not in proof:
                proof[(top, n)] = (item, total, kind, inside[item][top])
        best = [(score, top, n) for top, seen in votes.items() for n, score in seen.items() if n]
        if best:
            score, top, n = max(best, key=lambda x: (x[0], proof[(x[1], x[2])][2]))
            counts[top] = n
            why[top] = (*proof[(top, n)], sum(votes[top].values()) - score)
            todo.remove(top)
            continue
        together = [({t: per for t, per in inside[item].items() if t in todo}, total - sum(per * counts[t] for t, per in inside[item].items() if t in counts))
                    for item, total, _ in evidence if any(t in todo for t in inside.get(item, {}))]
        solved = _solve(todo, together)
        for top, n in solved.items():
            counts[top] = n
            why[top] = (None, None, None, None, 0)
            todo.remove(top)
        break
    return {t: counts[t] for t in unknown if t in counts}, why


# ---------------------------------------------------------------- which sheet says what an assembly is made of
def _level_of_name(number: str) -> str | None:
    """A001 is an assembly and SA001 a sub-assembly by their letters; None for other letters."""
    return {"A": "assembly", "SA": "subassembly"}.get(_prefix(number))


def _one_sheet_each(sheets: list[dict], notes: list[str]) -> tuple[dict[str, dict], list[dict]]:
    """({drawing number: the sheet that says what it is made of}, [the sheets of totals]). An assembly drawing can have two sheets with its number: the list of
    every part of all of them (totals), and the list of what it is made of. The one that lists sub-assemblies is what it is made of; a list of parts only is totals."""
    groups: dict[str, list[dict]] = {}
    for s in sheets:
        if not s["cover"] and s["number"]:
            groups.setdefault(s["number"].lower(), []).append(s)
    by_number, totals = {}, []
    for key, group in groups.items():
        made = [s for s in group if any(r["kind"] != "part" for r in s["rows"])]
        by_number[key] = (made or group)[0]
        if made:
            totals += [s for s in group if s not in made]
        for other in (made or group)[1:]:
            notes.append(f"{other['number']} has two sheets (page {by_number[key]['page']} and page {other['page']}). The first one is used.")
    return by_number, totals


def _from_totals(by_number: dict[str, dict], counts: dict[str, int], notes: list[str]) -> tuple[list[dict], dict[str, tuple[int, int]], list[str]]:
    """Some assembly drawings list the totals of ALL of them, not what ONE is made of (10 male sides and 10 female sides for 10 assemblies). Such a sheet is turned into
    what one is made of: the number of assemblies is the largest number that divides all its sub-assemblies evenly (or the person's own figure).
    Changes by_number in place. Returns (the sheets it took the totals from, {assembly: (the number worked out, the number used)}, how it was worked out)."""
    totals, found, worked = [], {}, []
    listed = {r["number"].lower() for s in by_number.values() for r in s["rows"]}
    tops = [k for k, s in by_number.items() if k not in listed and s["required"] is None and _level_of_name(s["number"]) == "assembly"]
    for key in tops:
        sheet = by_number[key]
        rows = sheet["rows"]
        if all(r["kind"] == "part" for r in rows):
            # a list of parts only: totals when the sub-assemblies that are in no other drawing add up to it exactly
            loose = [s for k, s in by_number.items() if k != key and k not in listed and s["required"] and _level_of_name(s["number"]) == "subassembly"]
            have: Counter = Counter()
            for s in loose:
                for r in s["rows"]:
                    have[r["number"].lower()] += r["qty"] * s["required"]
            if len(tops) != 1 or len(loose) < 2 or any(have[r["number"].lower()] != r["qty"] for r in rows):
                continue
            totals.append(sheet)
            rows = [{"number": s["number"], "kind": "subassembly", "qty": s["required"], "material": None, "thickness": None} for s in loose]
        else:
            subs_ = [r for r in rows if r["kind"] == "subassembly"]
            if len(subs_) < 2 or any((by_number.get(r["number"].lower()) or {}).get("required") != r["qty"] for r in subs_):
                continue
        all_of = math.gcd(*(r["qty"] for r in rows if r["kind"] == "subassembly"))
        if all_of < 2 or any(r["qty"] % all_of for r in rows):
            continue
        n = counts.get(key, all_of)
        if any(r["qty"] % n for r in rows):
            notes.append(f"{sheet['number']}: the quantities on the drawings do not split evenly into {n}. Check the number.")
            each = all_of
        else:
            each = n
        by_number[key] = {**sheet, "rows": [{**r, "qty": r["qty"] // each} for r in rows]}
        found[key] = (all_of, n)
        subs_ = [r for r in rows if r["kind"] == "subassembly"]
        worked.append(f"{sheet['number']}: the drawing gives the totals for all of them ({', '.join(f'{r['number']} {r['qty']}' for r in subs_)}), so {all_of} was worked out: "
                      f"one {sheet['number']} takes {' and '.join(f'{r['qty'] // all_of} {r['number']}' for r in subs_)}. If that is not right, change the number.")
    return totals, found, worked


def build_plan(part_rows: list[dict], sheets: list[dict], counts: dict[str, int] | None = None) -> dict:
    """Everything the drawings of a scope say, put together. part_rows: read_parts results; sheets: read_assemblies results (of any number of files).
    An assembly whose sheet does not say how many are needed gets the number worked out from the quantities of what goes into it (the sub-assembly sheets, the list on
    the cover, the part drawings). counts ({number: how many}) overrides it: the person's own figure.
    {tops: [{number, qty, how ('sheet' | 'cover' | 'worked out' | 'not known' | 'yours')}], worked: how each worked-out figure was reached, rows: one per part number for preview/apply (the part's own sheet first, else its line in a bill of materials), tree: the lines to give items.add_tree
    (assemblies at the top with the quantity the notes ask for, then what each is made of per ONE of it), tree_rows: the same for the screen, loose: part numbers on the
    drawings that are in no assembly, hardware, notes: what to check (a total that does not add up, a sheet that is missing)}."""
    from merp import items
    notes: list[str] = []
    mine = {str(k).lower(): int(v) for k, v in (counts or {}).items()}
    by_number, total_sheets = _one_sheet_each(sheets, notes)
    more_totals, from_totals, totals_worked = _from_totals(by_number, mine, notes)
    cover: dict[str, int] = {}
    for s in [s for s in sheets if s["cover"]] + total_sheets + more_totals:
        for r in s["rows"]:
            cover.setdefault(r["number"].lower(), r["qty"])
    inside = {r["number"].lower() for s in by_number.values() for r in s["rows"]}
    nodes: list[dict] = []

    def add(number: str, level: str, qty: int, parent: int | None, depth: int, trail: frozenset) -> None:
        idx = len(nodes)
        nodes.append({"line": idx + 1, "depth": depth, "number": number, "qty": int(qty), "desc": "", "level": level, "parent": parent})
        sheet = by_number.get(number.lower())
        if sheet is None:
            if level != "part":
                up = nodes[parent]["number"] if parent is not None else "the top"
                notes.append(f"{number} is listed in {up} but has no sheet of its own, so it is added with nothing inside.")
            return
        for r in sheet["rows"]:
            if items.RANK[r["kind"]] >= items.RANK[level]:
                notes.append(f"{r['number']} ({items.LEVEL_LABEL[r['kind']].lower()}) is listed on the sheet of {number} ({items.LEVEL_LABEL[level].lower()}) and was left out: a part goes into a sub-assembly or assembly, a sub-assembly into an assembly.")
            elif r["number"].lower() in trail:
                notes.append(f"{r['number']} is inside itself (on the sheet of {number}) and was left out.")
            else:
                add(r["number"], r["kind"], r["qty"], idx, depth + 1, trail | {r["number"].lower()})

    for key in sorted(k for k in by_number if k not in inside):
        s = by_number[key]
        level = s["level"] or _level_of_name(s["number"]) or ("assembly" if any(r["kind"] != "part" for r in s["rows"]) else "subassembly")
        add(s["number"], level, 1, None, 0, frozenset({key}))
    if by_number and not nodes:
        notes.append("Every assembly sheet is listed inside another one, so there is no top of the tree. Check the bills of materials.")

    # how many of each top item: its sheet's note, else the cover list, else worked out from what goes into it
    tops = {nd["number"].lower(): i for i, nd in enumerate(nodes) if nd["parent"] is None}
    inside: dict[str, dict[str, int]] = {}
    per, root = [1] * len(nodes), [""] * len(nodes)
    for i, nd in enumerate(nodes):
        per[i] = 1 if nd["parent"] is None else per[nd["parent"]] * nd["qty"]
        root[i] = nd["number"].lower() if nd["parent"] is None else root[nd["parent"]]
        share = inside.setdefault(nd["number"].lower(), {})
        share[root[i]] = share.get(root[i], 0) + per[i]
    known, how = {}, {}
    for key in tops:
        if key in from_totals:
            known[key], how[key] = from_totals[key][0], "worked out"
        elif by_number[key]["required"] is not None:
            known[key], how[key] = by_number[key]["required"], "sheet"
        elif key in cover:
            known[key], how[key] = cover[key], "cover"
    said = [(k, s["required"], 3) for k, s in by_number.items() if s["required"] is not None and k not in tops]
    said += [(k, q, 2) for k, q in cover.items() if k not in tops]
    said += [(r["part_number"].lower(), r["qty"], 1) for r in part_rows if r.get("qty")]
    found, why = _work_out_counts([t for t in tops if t not in known], known, inside, said)
    worked, top_list = list(totals_worked), []
    for key, i in tops.items():
        name = nodes[i]["number"]
        if key in found:
            how[key] = "worked out"
            item, total, kind, each, against = why[key]
            if item is None:
                worked.append(f"{name}: the drawings do not say how many are needed. {found[key]} was worked out from the quantities of the parts the assemblies share.")
            else:
                shown = next(nd["number"] for nd in nodes if nd["number"].lower() == item)
                worked.append(f"{name}: the drawings do not say how many are needed. {found[key]} was worked out: {shown} needs {total} (from {_FROM[kind]}) and one {name} takes {each}.")
            if against:
                notes.append(f"{name}: not every quantity on the drawings gives {found[key]}. Check the number.")
        elif key not in known:
            how[key] = "not known"
            if key not in mine:
                notes.append(f"{name}: the drawings do not say how many are needed and it could not be worked out, so 1 was taken. Put the right number in below.")
        qty = known.get(key, found.get(key, 1))
        top_list.append({"number": name, "qty": int(qty), "how": how[key]})
        if key in mine and mine[key] != qty:
            qty, top_list[-1]["how"] = mine[key], "yours"
        nodes[i]["qty"] = top_list[-1]["qty"] = int(qty)
    line, total = _tree_totals(nodes)
    for key, s in sorted(by_number.items()):
        if s["required"] is not None and key in total and total[key] != s["required"]:
            notes.append(f"{s['number']}: its sheet says {s['required']} needed, the tree adds up to {total[key]}.")
    for key, want in sorted(cover.items()):
        if key in total and total[key] != want:
            notes.append(f"{key.upper()}: the assembly sheets add up to {total[key]}, the cover list says {want}.")
    rows = {r["part_number"].lower(): r for r in part_rows}
    for s in sheets:
        for r in s["rows"]:
            if r["kind"] != "part":
                continue
            k = r["number"].lower()
            mine = rows.get(k)
            if mine is None:
                rows[k] = {"part_number": r["number"], "material": r["material"] or "", "thickness": r["thickness"] or "", "finish": "", "qty": cover.get(k),
                           "job": s["job"], "bends": [], "page": s["page"], "source": "assembly"}
            elif mine.get("source") != "assembly" and r["material"] and (mine["material"].lower(), mine["thickness"].lower()) != (r["material"].lower(), (r["thickness"] or "").lower()):
                msg = (f"{r['number']}: the bill of materials says {r['material']} {r['thickness']}, its own sheet says {mine['material']} {mine['thickness']}. The part's own sheet is used.")
                if msg not in notes:
                    notes.append(msg)
    where = {n["number"].lower() for n in nodes}
    overall = [s for s in sheets if s["cover"]] + total_sheets + more_totals          # the lists for the whole scope: their hardware is not counted again per sheet
    hardware = [{"on": "cover", **h} for s in overall for h in s["hardware"]] or [{"on": s["number"], **h} for s in sheets for h in s["hardware"]]
    return {"rows": sorted(rows.values(), key=lambda r: r["part_number"]), "tree": nodes, "totals": total, "tops": top_list, "worked": worked,
            "tree_rows": [{"number": nd["number"], "level": nd["level"], "depth": nd["depth"], "per_parent": None if nd["parent"] is None else nd["qty"], "needed": line[i]}
                          for i, nd in enumerate(nodes)],
            "loose": sorted(r["part_number"] for r in rows.values() if r["part_number"].lower() not in where) if nodes else [],
            "hardware": hardware, "notes": notes}


def tree_preview(scope_id: int, plan: dict, set_routes: bool = True) -> list[dict]:
    """The tree of a plan next to the scope: each line gets status ('will be added', 'already in this scope', or what is in the way) and the route it gets."""
    from merp import items, steps
    have = {r.part_number.lower(): r for r in items.items_df([int(scope_id)]).itertuples()}
    old = steps.routes([int(r.id) for r in have.values()])
    active = set(steps.steps_df()["letter"])
    asm_step = steps.role_letter("assembly")
    out = []
    for r in plan["tree_rows"]:
        it = have.get(r["number"].lower())
        row = dict(r)
        needed = plan["totals"][r["number"].lower()]                                  # (an item in several places: all of them together)
        if it is None:
            row["status"] = "will be added"
        elif it.level != r["level"]:
            row["status"] = f"in the way: it is a {items.LEVEL_LABEL[it.level].lower()} in this scope"
        elif int(it.qty_needed) != needed:
            row["status"] = f"quantity changes from {int(it.qty_needed)} to {needed}"
        else:
            row["status"] = "already in this scope"
        have_route = old.get(int(it.id), []) if it is not None else []
        row["route"], row["new_route"] = "", False
        if r["level"] != "part" and set_routes and asm_step in active:
            row["route"] = " ".join(have_route) if have_route else asm_step
            row["new_route"] = not have_route
        out.append(row)
    return out


# ---------------------------------------------------------------- putting what was read on the parts of a scope
def preview(scope_id: int, rows: list[dict], add_missing: bool = False, set_routes: bool = True, tree: list[dict] | None = None) -> list[dict]:
    """What applying the sheets would do, row by row (nothing is written). Each row gets: status, item_id (None when the scope has no such part), needs (what the
    scope needs of it; for a part the tree is going to add, what the tree calculates), and the material and thickness in the spelling the lists already have
    (so 5052 ALUMINUM becomes the 5052 aluminum already there). tree: the lines (build_plan) that Apply is going to add first."""
    from merp import generate, items, steps
    have = {r.part_number.lower(): r for r in items.items_df([int(scope_id)]).itertuples()}
    planned = _tree_totals(tree)[1] if tree else {}
    mats, thick = generate.options()
    pick_m = {generate._norm(x): x for x in mats}
    pick_t = {generate._norm(x, True): x for x in thick}
    rules = generate.rules_df()
    mats = generate.sheet_materials()
    roles = {k: steps.role_letter(k) for k in steps.ROLES}                 # the step that is rolling, press brake, assembly (active ones)
    all_roles = {k: steps.role_letter(k, False) for k in steps.ROLES}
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
        row["needs"] = planned.get(r["part_number"].lower(), int(it.qty_needed) if it is not None else None)            # (what the tree is going to set)
        hits = generate.setups_match(row["material"], row["thickness"], mats)
        row["setups"] = ", ".join(h["name"] for h in hits[:2]) + (f" (+{len(hits) - 2} more)" if len(hits) > 2 else "")
        row["new_material"] = generate._norm(r["material"]) not in pick_m and not hits
        # the route: the cutting step of the rule that fits, then rolling (C) and / or press brake (K) when the sheet shows bends (none: the cutting step only); a part that has a route keeps it
        row["route"], row["route_note"] = None, ""
        kinds = bend_kinds(r.get("bends") or [], row["thickness"])
        want = [roles[k] for k in kinds if roles.get(k)]
        if set_routes:                                                            # (a flat part gets its cutting step only, so the Steps column shows it)
            cut = generate.rule_step(row["material"], row["thickness"], rules, mats)
            have_route = old.get(int(it.id), []) if it is not None else []
            kind = " and ".join(steps.ROLES[k].lower() for k in kinds)
            lacking = [k for k in kinds if not roles.get(k)]
            if have_route:
                row["route_note"] = f"keeps its route {' '.join(have_route)} (the drawing shows {kind})" if kinds else ""
            elif cut is None:
                row["route_note"] = (f"needs {kind}, but " if kinds else "") + generate.why_no_rule(row["material"], row["thickness"], mats) + ", so no route"
            elif lacking:
                row["route_note"] = "; ".join(_role_missing(k, all_roles) for k in lacking) + ", so no route"
            else:
                row["route"] = list(dict.fromkeys([cut] + want))
        row["bends_text"] = ", ".join(f"{b['dir'].lower()} {b['angle']:g}\u00b0 R{b['radius']:.3g}" for b in (r.get("bends") or []))
        same = it is not None and (generate.util_nn(it.material) or "") == row["material"] and (generate.util_nn(it.thickness) or "") == row["thickness"]
        if it is None:
            row["status"] = "will be added" if (add_missing or r["part_number"].lower() in planned) else "not in this scope"
        elif same and row["route"] is None:
            row["status"] = "already set"
        else:
            row["status"] = "will be set"
        out.append(row)
    return out


def apply(scope_id: int, rows: list[dict], add_missing: bool = False, set_routes: bool = True, tree: list[dict] | None = None) -> dict:
    """Put the material and thickness of the sheets on the parts of the scope (and add the parts that are not there, with the quantity of the drawing, when asked).
    A part that has no route gets one from its bends (see preview). tree (the lines of build_plan): the assemblies, sub-assemblies and parts of the assembly drawings
    are added first, all or none, linked with the quantity in one of their parent; an assembly or sub-assembly of the tree that has no route gets the Assembly (fitting) step of Setups > Steps.
    Returns {set, added, same, skipped, routes, route_locked, notes, tree {assembly, subassembly, part}, linked, asm_routes} (notes: every part that got no route,
    and why). ValueError when a rule of items.py refuses."""
    from merp import items, steps
    made = {"assembly": 0, "subassembly": 0, "part": 0}
    linked, changed = 0, []
    if tree:
        before = {r.part_number: int(r.qty_needed) for r in items.items_df([int(scope_id)]).itertuples()}
        res = items.add_tree(scope_id, tree)
        level_of = {nd["number"].lower(): nd["level"] for nd in tree}
        for number in res["created"]:
            made[level_of[number.lower()]] += 1
        linked = res["linked"]
        changed = [(r.part_number, before[r.part_number], int(r.qty_needed)) for r in items.items_df([int(scope_id)]).itertuples()          # the top items too
                   if r.part_number in before and int(r.qty_needed) != before[r.part_number]]
    plan = preview(scope_id, rows, add_missing, set_routes, tree)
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
    asm_routes = 0
    asm_step = steps.role_letter("assembly")
    if tree and set_routes and asm_step:
        mine = {nd["number"].lower() for nd in tree if nd["level"] != "part"}
        df = items.items_df([int(scope_id)])
        old = steps.routes([int(i) for i in df["id"]])
        for r in df.itertuples():
            if r.part_number.lower() in mine and not old.get(int(r.id)):
                steps.set_route(int(r.id), [asm_step])
                asm_routes += 1
    return {"set": n, "added": added, "same": sum(r["status"] == "already set" for r in plan),
            "skipped": sum(r["item_id"] is None for r in plan), "routes": routed, "route_locked": locked, "notes": notes,
            "tree": made, "linked": linked, "asm_routes": asm_routes, **({"changed": changed} if changed else {})}
