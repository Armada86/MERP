"""Keeping the drawing files of a scope: save, replace, delete, who may, what the pages offer, and that a backup brings them back unchanged."""
import io

import pytest
from PIL import Image

from merp import backup, db, drawing_files, health, services
from merp.queries import drawings as q
from tests import factories as f
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")


def pdf(text: str = "one") -> bytes:
    return b"%PDF-1.4\n" + bytes(range(256)) + text.encode() + b"\n%%EOF\n"


@pytest.fixture
def world():
    d = f.department("Welding")
    ids = {"admin": f.employee("boss", "admin", shop_floor=False), "supervisor": f.employee("sue", "supervisor", dept=d), "operator": f.employee("omar", dept=d)}
    j = f.job("24-003")
    s = f.scope(j, "01", "Frame")
    p = f.item(s, "P001", 2)
    task = f.task(j, d, "Cut plates", assignees=[ids["operator"]], scope=s, outputs={p: 2})
    return dict(ids, job=j, scope=s, part=p, task=task, dept=d)


def names(scope, current=True):
    r = q.drawings_of_scope(scope)
    return r[r["replaced_at"].isna() == current]["name"].tolist()


def test_a_saved_file_comes_back_byte_for_byte_and_the_same_one_is_not_kept_twice(world):
    s = world["scope"]
    assert drawing_files.save(s, [("C:\\jobs\\Parts.pdf", pdf())], by=world["admin"])["added"] == ["Parts.pdf"]      # only the file's name is kept
    assert drawing_files.save(s, [("parts.pdf", pdf())], by=world["admin"]) == {"added": [], "replaced": [], "same": ["parts.pdf"]}
    rows = q.drawings_of_scope(s)
    assert len(rows) == 1 and drawing_files.contents(int(rows.iloc[0]["id"])) == pdf()
    assert q.drawing_counts([s]).iloc[0]["n"] == 1
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'drawing.add'") == 1


def test_a_newer_file_replaces_the_old_one_and_deleting_it_brings_the_old_one_back(world):
    s = world["scope"]
    drawing_files.save(s, [("Parts.pdf", pdf("R0"))], by=world["admin"])
    assert drawing_files.save(s, [("Parts.pdf", pdf("R1"))], by=world["admin"])["replaced"] == ["Parts.pdf"]
    assert names(s) == ["Parts.pdf"] and names(s, current=False) == ["Parts.pdf"]
    new = int(q.drawings_of_scope(s).iloc[0]["id"])
    assert drawing_files.delete(new, by=world["admin"]) == "Parts.pdf"
    rows = q.drawings_of_scope(s)
    assert len(rows) == 1 and names(s) == ["Parts.pdf"] and drawing_files.contents(int(rows.iloc[0]["id"])) == pdf("R0")
    assert drawing_files.delete(new, by=world["admin"]) is None and drawing_files.contents(new) is None
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'drawing.delete'") == 1


def test_only_a_pdf_of_a_sensible_size_is_kept_and_all_or_none(world, monkeypatch):
    s = world["scope"]
    with pytest.raises(ValueError, match="not a PDF"):
        drawing_files.save(s, [("good.pdf", pdf()), ("notes.pdf", b"hello")], by=world["admin"])
    monkeypatch.setattr(drawing_files, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="largest file"):
        drawing_files.save(s, [("big.pdf", pdf())], by=world["admin"])
    assert q.drawings_of_scope(s).empty
    monkeypatch.undo()
    with pytest.raises(ValueError, match="no longer exists"):
        drawing_files.save(999999, [("a.pdf", pdf())], by=world["admin"])


def test_an_operator_may_not_add_or_delete(world):
    s = world["scope"]
    drawing_files.save(s, [("a.pdf", pdf())], by=world["supervisor"])
    i = int(q.drawings_of_scope(s).iloc[0]["id"])
    with pytest.raises(PermissionError):
        drawing_files.save(s, [("b.pdf", pdf("b"))], by=world["operator"])
    with pytest.raises(PermissionError):
        drawing_files.delete(i, by=world["operator"])
    assert names(s) == ["a.pdf"]


def test_deleting_the_scope_or_the_job_deletes_its_files(world):
    other = f.scope(world["job"], "02", "Rail")
    drawing_files.save(other, [("a.pdf", pdf())], by=world["admin"])
    drawing_files.save(world["scope"], [("b.pdf", pdf())], by=world["admin"])
    services.delete_scope(other)
    assert db.scalar("SELECT COUNT(*) FROM drawings") == 1
    services.delete_job(world["job"])
    assert db.scalar("SELECT COUNT(*) FROM drawings") == 0


def test_a_backup_brings_the_files_back_unchanged(world):
    drawing_files.save(world["scope"], [("a.pdf", pdf())], by=world["admin"])
    data, manifest = backup.export()
    assert manifest["tables"]["drawings"]["rows"] == 1
    db.run("DELETE FROM drawings")
    backup.restore(db.get_engine(), data, replace_everything=True)
    rows = q.drawings_of_scope(world["scope"])
    assert len(rows) == 1 and drawing_files.contents(int(rows.iloc[0]["id"])) == pdf()


def test_health_speaks_up_when_the_database_is_getting_full(world, monkeypatch):
    assert health.database_is_filling_up() == []
    monkeypatch.setattr(health, "DATABASE_WARN_MB", 0)
    (issue,) = health.database_is_filling_up()
    assert issue["severity"] == health.CHECK and "MB used" in issue["items"][0]


def keys(at):
    return [b.key for b in at.button]


def test_the_job_page_has_the_button_and_the_window_lists_the_files(world):
    s = world["scope"]
    drawing_files.save(s, [("Parts.pdf", pdf())], by=world["admin"])
    i = int(q.drawings_of_scope(s).iloc[0]["id"])
    at = signed_in("views/jobs.py", world["admin"])
    at.session_state["job_forced"] = world["job"]
    at.run()
    assert [b.label for b in at.button if b.key == f"items-files-{s}"] == ["Drawings (1)"]
    at.button(key=f"items-files-{s}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert f"drw_view_{i}" in keys(at) and f"drw_del_{i}" in keys(at)
    at.button(key=f"drw_del_{i}").click().run()
    at.button(key=f"items-files-{s}").click().run()                                      # (AppTest draws a dialog only on the run that opens it)
    assert db.scalar("SELECT COUNT(*) FROM drawings") == 1                               # asking is not deleting


def test_an_operator_opens_the_drawings_from_their_task_and_from_find_and_can_only_look(world):
    s = world["scope"]
    at = signed_in("views/my_tasks.py", world["operator"]).run()
    assert not [k for k in keys(at) if k and k.startswith("task-files-")]                 # no drawings, no button
    drawing_files.save(s, [("Parts.pdf", pdf())], by=world["admin"])
    i = int(q.drawings_of_scope(s).iloc[0]["id"])
    at = signed_in("views/my_tasks.py", world["operator"]).run()
    assert [b.label for b in at.button if b.key == f"task-files-{world['task']}"] == ["Drawings (1)"]
    at.button(key=f"task-files-{world['task']}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert f"drw_view_{i}" in keys(at) and f"drw_del_{i}" not in keys(at) and len(at.get("file_uploader")) == 0
    for typed in ("24-003", "P001-01-24-003", f"TK{world['task']}"):
        at = signed_in("views/find.py", world["operator"]).run()
        at.text_input(key="find_box").set_value(typed).run()
        assert f"find-files-{s}" in keys(at), typed


def real_pdf(sheets: int) -> bytes:
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(sheets):
        w.add_blank_page(width=1190, height=842)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def test_a_sheet_is_drawn_as_a_picture_that_can_be_zoomed(world):
    png, count = drawing_files.sheet_picture(real_pdf(3), 2)
    assert count == 3 and png.startswith(b"\x89PNG") and Image.open(io.BytesIO(png)).width == drawing_files.SHEET_PIXELS
    assert drawing_files.sheet_picture(real_pdf(2), 99)[1] == 2                        # a number past the end shows the last sheet
    with pytest.raises(ValueError, match="could not be shown"):
        drawing_files.sheet_picture(b"%PDF-1.4 broken", 1)
