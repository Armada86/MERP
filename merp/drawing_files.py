"""Keeping the drawing files (PDF) of a scope: save, delete and hand one back. (merp/drawings.py is what reads their contents.)"""
import hashlib
import io
import threading

import pypdfium2
from sqlalchemy import text

from merp import audit, db, permissions
from merp.queries import drawings as q

MAX_BYTES = 20 * 1024 * 1024        # one file
NAME_MAX = 150
SHEET_PIXELS = 4200                 # the long side of a sheet drawn for viewing: sharp enough to zoom into
_PDFIUM = threading.Lock()          # the PDF engine must not be used by two sessions at the same moment


def _clean_name(name: str) -> str:
    name = " ".join(str(name or "").replace("\\", "/").split("/")[-1].split()) or "drawing.pdf"
    return name if len(name) <= NAME_MAX else name[: NAME_MAX - 4] + name[-4:]


@permissions.guard("drawing.change")
def save(scope_id: int, files: list[tuple[str, bytes]], by: int | None = None) -> dict[str, list[str]]:
    """Keep these files with the scope, all or none: {added, replaced, same} (names). A file with the name of a kept one and other contents replaces it (the
    old one is kept, marked as replaced); the very same file again changes nothing. ValueError for a file that is not a PDF or is too large."""
    ready = []
    for name, data in files:
        name, data = _clean_name(name), bytes(data)
        if b"%PDF-" not in data[:1024]:
            raise ValueError(f"{name} is not a PDF file.")
        if len(data) > MAX_BYTES:
            raise ValueError(f"{name} is {len(data) / 1048576:.0f} MB. The largest file that can be kept is {MAX_BYTES // 1048576} MB.")
        ready.append((name, data, hashlib.sha256(data).hexdigest()))
    out: dict[str, list[str]] = {"added": [], "replaced": [], "same": []}
    with db.get_engine().begin() as conn:
        if conn.execute(text("SELECT 1 FROM scopes WHERE id = :s FOR UPDATE"), {"s": int(scope_id)}).scalar() is None:
            raise ValueError("This scope no longer exists.")
        for name, data, digest in ready:
            current = conn.execute(text("SELECT id, sha256 FROM drawings WHERE scope_id = :s AND lower(name) = lower(:n) AND replaced_at IS NULL"),
                                   {"s": int(scope_id), "n": name}).first()
            if current is not None and current[1] == digest:
                out["same"].append(name)
                continue
            if current is not None:
                conn.execute(text("UPDATE drawings SET replaced_at = now() WHERE id = :i"), {"i": current[0]})
            conn.execute(text("INSERT INTO drawings (scope_id, name, size, sha256, data, uploaded_by) VALUES (:s, :n, :z, :h, :d, :b)"),
                         {"s": int(scope_id), "n": name, "z": len(data), "h": digest, "d": data, "b": by})
            out["replaced" if current is not None else "added"].append(name)
        if out["added"] or out["replaced"]:
            audit.record("drawing.add", "scope", int(scope_id), {"added": out["added"], "replaced": out["replaced"]}, conn=conn)
    return out


@permissions.guard("drawing.change")
def delete(drawing_id: int, by: int | None = None) -> str | None:
    """Remove a file for good. When it was the current one and had replaced an older file of the same name, that one is current again. Returns its name,
    or None when it was already gone."""
    with db.get_engine().begin() as conn:
        row = conn.execute(text("DELETE FROM drawings WHERE id = :i RETURNING scope_id, name, replaced_at"), {"i": int(drawing_id)}).first()
        if row is None:
            return None
        scope_id, name, replaced_at = row
        if replaced_at is None:
            conn.execute(text("""UPDATE drawings SET replaced_at = NULL WHERE id = (SELECT id FROM drawings WHERE scope_id = :s AND lower(name) = lower(:n)
                                 ORDER BY replaced_at DESC NULLS LAST, id DESC LIMIT 1)"""), {"s": scope_id, "n": name})
        audit.record("drawing.delete", "scope", scope_id, {"file": name}, conn=conn)
    return name


def contents(drawing_id: int) -> bytes | None:
    """The file itself, for viewing or downloading."""
    r = q.drawing_file(int(drawing_id))
    return None if r.empty else bytes(r.iloc[0]["data"])


def sheet_picture(data: bytes, number: int) -> tuple[bytes, int]:
    """(sheet `number` of the PDF as a PNG, how many sheets there are). number starts at 1 and is kept inside the file. ValueError when it cannot be drawn."""
    with _PDFIUM:
        try:
            doc = pypdfium2.PdfDocument(data)
            try:
                count = len(doc)
                page = doc[min(max(int(number), 1), count) - 1]
                bitmap = page.render(scale=SHEET_PIXELS / max(page.get_size()), grayscale=False)
                out = io.BytesIO()
                bitmap.to_pil().save(out, "PNG")
            finally:
                doc.close()
        except Exception as ex:                                 # (a damaged or locked file: the engine's own errors say little)
            raise ValueError("This file could not be shown. Download it instead.") from ex
    return out.getvalue(), count
