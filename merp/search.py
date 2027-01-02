"""The one search box (views/find.py): what a scanned or typed text means, and which of the matches to open. Read only."""
import re

from merp.queries import search as q

LIMIT = 8                                        # matches shown of each kind
_CODE = re.compile(r"^(TK|SK|LT)-?(\d+)$")       # a task, a skid label, a material label
_MAX_ID = 2_147_483_647


def _label_hits(codes: list[str], exact: bool) -> list[dict]:
    return [{"kind": "label", "id": int(r.id), "title": r.code, "sub": f"{r.what} · {r.sub}" + (" · voided" if r.voided else ""), "exact": exact}
            for r in q.labels_with_codes(codes).itertuples()]


def _task_hits(number: int, exact: bool) -> list[dict]:
    if number > _MAX_ID:
        return []
    return [{"kind": "task", "id": int(r.id), "title": f"TK{int(r.id):06d}", "sub": f"Task · {r.name} · job {r.job_number}", "exact": exact}
            for r in q.task_facts(number).itertuples()]


def find(text: str) -> tuple[list[dict], bool]:
    """(matches, there are more than shown). A match: {kind: job | part | task | label | material, id, title, sub, exact}. A code with its
    letters (TK, SK, LT) means exactly that one thing. A bare number is also tried as a task and a label number."""
    term = " ".join(str(text or "").split())
    if not term:
        return [], False
    m = _CODE.match("".join(term.split()).upper())
    if m:
        kind, n = m.group(1), int(m.group(2))
        return (_task_hits(n, True) if kind == "TK" else _label_hits([f"{kind}{n:06d}"], True)), False
    hits, more = [], False
    number = int(term) if term.isascii() and term.isdigit() else None
    if number is not None:
        hits += _task_hits(number, False) + _label_hits([f"SK{number:06d}", f"LT{number:06d}"], False)
    if len(term) < 2 and number is None:
        return hits, False
    for kind, rows in (("job", q.jobs_matching(term, LIMIT + 1)), ("part", q.parts_matching(term, LIMIT + 1)),
                       ("material", q.materials_matching(term, LIMIT + 1))):
        more = more or len(rows) > LIMIT
        for r in rows.head(LIMIT).itertuples():
            if kind == "job":
                title, sub = r.job_number, " · ".join(x for x in ("Job", r.project, r.customer) if isinstance(x, str) and x)
            elif kind == "part":
                title, sub = r.code, " · ".join(x for x in (r.level.replace("subassembly", "sub-assembly").capitalize(), r.description) if isinstance(x, str) and x)
            else:
                title, sub = r.name, f"Material · {float(r.stock_qty):g} {r.unit} in stock" + ("" if r.active else " · not in use")
            hits.append({"kind": kind, "id": int(r.id), "title": title, "sub": sub, "exact": bool(r.exact)})
    return hits, more


def only(hits: list[dict]) -> dict | None:
    """The match to open straight away: the one exact match, or the only match there is."""
    exact = [h for h in hits if h["exact"]]
    if len(exact) == 1:
        return exact[0]
    return hits[0] if len(hits) == 1 else None
