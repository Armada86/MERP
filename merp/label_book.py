"""The labels that were made, all in one list (Materials > Labels made): the skid labels of finished tasks (SK000123) and the labels of received
material lots (LT000123). A label opens by its number, typed or scanned, or from the list; the label itself is shown again, ready to print."""
import re

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from merp import auth, db, labels, lots_ui, reopen_ui, services, skid, ui, util

_SPLIT = re.compile(r"^(SK|LT)?(\d+)$")


def count() -> int:
    return int(db.scalar("SELECT (SELECT COUNT(*) FROM skids) + (SELECT COUNT(*) FROM material_lots)") or 0)


def labels_df() -> pd.DataFrame:
    """Every label, newest first. id is the skid's id, or minus the lot's id (the two tables count separately)."""
    return db.df("""
        SELECT * FROM (
            SELECT s.id::bigint AS id, s.code, 'skid' AS kind, j.job_number AS title, COALESCE(p.name, '') AS sub,
                   CASE WHEN t.id IS NULL THEN '' ELSE COALESCE(s.step || ' · ', '') || 'TK' || lpad(t.id::text, 6, '0') || ' · ' || t.name END AS what,
                   s.part_numbers AS detail, s.created_at AS at, COALESCE(e.full_name, '') AS who, (s.voided_at IS NOT NULL) AS voided
            FROM skids s JOIN jobs j ON j.id = s.job_id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN tasks t ON t.id = s.task_id
                 LEFT JOIN employees e ON e.id = s.created_by
            UNION ALL
            SELECT -l.id, l.code, 'lot', m.name, COALESCE(l.supplier, ''), COALESCE(l.reference, ''),
                   trim(trailing '.' FROM trim(trailing '0' FROM l.qty_received::text)) || ' ' || m.unit, l.received_at, COALESCE(e.full_name, ''), FALSE
            FROM material_lots l JOIN raw_materials m ON m.id = l.material_id LEFT JOIN employees e ON e.id = l.received_by
        ) x ORDER BY at DESC, code DESC LIMIT 3000""")


def find(text: str) -> tuple[int | None, str]:
    """(id, '') of the label with this number, or (None, why not). Takes what a scanner or a person types: SK000003, sk000003, SK3, a plain 3
    (when a skid and a lot both have that number the letters are needed)."""
    code = services.normalize_code(text)
    m = _SPLIT.match(code)
    if m:
        n = f"{int(m.group(2)):06d}"
        cands = [m.group(1) + n] if m.group(1) else [f"SK{n}", f"LT{n}"]
    else:
        cands = [code]
    hits = []
    for c in cands:
        sid = db.scalar("SELECT id FROM skids WHERE code = :c", c=c)
        if sid is not None:
            hits.append((int(sid), c))
        lid = db.scalar("SELECT id FROM material_lots WHERE code = :c", c=c)
        if lid is not None:
            hits.append((-int(lid), c))
    if not hits:
        return None, f"No label is numbered {code}."
    if len(hits) > 1:
        return None, f"{' and '.join(c for _, c in hits)} both exist: type the letters too."
    return hits[0][0], ""


def skid_fields(skid_id: int) -> dict | None:
    """What the label of a skid shows, from what is stored (the person who finished the task; the date it was made)."""
    r = db.df_fresh("""
        SELECT s.id, s.code, s.part_numbers, s.created_at, j.id AS job_id, j.job_number, p.name AS project, t.name AS task,
               CASE WHEN t.id IS NULL THEN NULL ELSE 'TK' || lpad(t.id::text, 6, '0') END AS task_code, d.name AS department,
               sc.number || ' · ' || sc.title AS scope, COALESCE(ce.full_name, e.full_name) AS finished_by,
               s.voided_at, s.void_reason, ve.full_name AS voided_by, s.step, ps.name AS step_name
        FROM skids s JOIN jobs j ON j.id = s.job_id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN tasks t ON t.id = s.task_id
             LEFT JOIN departments d ON d.id = t.department_id LEFT JOIN scopes sc ON sc.id = t.scope_id
             LEFT JOIN employees ce ON ce.id = t.completed_by LEFT JOIN employees e ON e.id = s.created_by LEFT JOIN employees ve ON ve.id = s.voided_by
             LEFT JOIN process_steps ps ON ps.letter = s.step
        WHERE s.id = :i""", i=int(skid_id))
    return None if r.empty else {k: util.nn(v) for k, v in r.iloc[0].to_dict().items()}


def _scan() -> None:
    """Callback of the scan box: open the label with that number (the box is emptied for the next scan)."""
    ss = st.session_state
    text = ss.get("lbl_scan") or ""
    ss["lbl_scan"] = ""
    if not text.strip():
        return
    found, why = find(text)
    if found is None:
        ss["_lbl_msg"] = why
        return
    ss.pop("_lbl_msg", None)
    ui.open_item("mlabel", found)


def _contents(r) -> str:
    if r["kind"] == "skid":
        return ui.e(labels.total_text(r["detail"]) or "no part numbers") + (' <span class="chip chip-blocked">Voided</span>' if r["voided"] else "")
    return ui.e(r["detail"])


def view() -> None:
    """The Labels made tab: the scan box, the list of every label, and the label that was opened."""
    ss = st.session_state
    if ss.get("mlabel_forced") is None and ss.get("mlabel_mode") is None:
        if msg := ss.pop("_lbl_msg", None):
            st.warning(msg)
        st.text_input("Scan or type a label number", key="lbl_scan", on_change=_scan, icon=":material/qr_code_scanner:", placeholder="SK000003 or LT000123",
                      help="Scan the barcode of a label (a keyboard-style scanner types the number and presses Enter) or type its number, then press Enter. "
                           "Skid labels start with SK, material lot labels with LT. The search box below the list also finds a job, a part number or a supplier.")
    df = labels_df()
    iid, _mode = ui.master_detail(
        "mlabel", df, df["id"],
        [ui.Col("Label", kind="html", fmt=lambda r: f'<b>{ui.e(r["code"])}</b><div class="il-sub" style="font-weight:400;font-stretch:100%;font-variation-settings:\'wdth\' 100;'
                                                  f'font-size:.82rem">{"Skid label" if r["kind"] == "skid" else "Material lot"}</div>', width="1.3fr"),
         ui.Col("For", kind="html", fmt=lambda r: f'{ui.e(r["title"])}<div class="il-sub">{ui.e(r["sub"])}</div>', width="1.6fr"),
         ui.Col("Task / reference", kind="html", fmt=lambda r: ui.e(r["what"]), width="1.2fr", mobile=False),
         ui.Col("Contents", kind="html", fmt=_contents, width="1.5fr"),
         ui.Col("Made", kind="html", fmt=lambda r: util.local(r["at"]).strftime("%Y-%m-%d %H:%M"), width="1.1fr"),
         ui.Col("By", kind="html", fmt=lambda r: ui.e(r["who"]), width="1fr", mobile=False)],
        empty=("No labels made yet", "A skid label is made when a task is finished (Print barcode). A material label is made when material is received."),
        back="All labels")
    if iid is not None:
        _detail(int(iid))


def _detail(label_id: int) -> None:
    if label_id < 0:
        _lot_detail(-label_id)
    else:
        _skid_detail(label_id)


def _size_and_copies() -> tuple[str, int]:
    a, b = st.columns([2, 1])
    size = a.selectbox("Label size", list(labels.SIZES), key="label_size", help="Set the same paper size in the print window.")
    return size, int(b.number_input("Copies", 1, 20, 1, key="mlabel_copies"))


def _skid_detail(skid_id: int) -> None:
    d = skid_fields(skid_id)
    if d is None:
        ui.close_detail("mlabel")
        return
    t = labels.parts_summary(d["part_numbers"])
    ui.detail_header("mlabel", d["code"], f'Skid label{" · step " + d["step"] + " " + (d.get("step_name") or "") if d.get("step") else ""} · job {d["job_number"]}{" · " + d["project"] if d.get("project") else ""}'
                     f'{" · " + d["task_code"] + " " + d["task"] if d.get("task") else ""}')
    a, b, c = st.columns(3)
    a.metric("Total pieces", "-" if t["pieces"] is None else t["pieces"], help="The quantities of the part numbers on the label added up.")
    b.metric("Part numbers", t["count"])
    c.metric("Made", util.local(d["created_at"]).strftime("%Y-%m-%d"))
    if d.get("voided_at"):
        st.error(f'This label was voided on {util.local(d["voided_at"]).strftime("%Y-%m-%d %H:%M")}'
                 f'{" by " + d["voided_by"] if d.get("voided_by") else ""}{": " + d["void_reason"] if d.get("void_reason") else ""}. '
                 "Do not use it: it was voided, so it must not be used or scanned as parts.")
    if st.button(f"Open job {d['job_number']}", key=f"mlabel_job_{skid_id}", icon=":material/open_in_new:"):
        ui.open_item("job", int(d["job_id"]))
        st.switch_page("views/jobs.py")
    with db.get_engine().connect() as conn:
        linked, unlinked = skid.lines(conn, skid_id)
    if linked:
        st.caption(f"Parts on this label, tied to {d['task_code'] or 'their task'}" + (f" ({d['task']})" if d.get("task") else "") + ": voiding the label takes these back.")
        st.dataframe(pd.DataFrame({"Part": [x["code"] for x in linked], "Pieces on this label": [x["qty"] for x in linked]}), hide_index=True, width="stretch")
    rows = [(c, q) for c, q in labels.parse_parts(d["part_numbers"]) if c in unlinked]
    if rows or (not linked and d["part_numbers"].strip()):
        rows = rows or labels.parse_parts(d["part_numbers"])
        st.caption("Printed on the label but not tied to a counted part (no quantity, or not a part of this job):")
        st.dataframe(pd.DataFrame({"Part number": [c for c, _ in rows], "Pieces": [q for _, q in rows]}), hide_index=True, width="stretch")
    user = auth.current_user()
    if user and user["role"] == "admin" and not d.get("voided_at"):
        if st.button("Void this label", key=f"mlabel_void_{skid_id}", icon=":material/block:",
                     help="Takes the label out of use and, if you choose, takes back the parts that were made with it."):
            reopen_ui.open_void_label(skid_id, user["id"])
    size, copies = _size_and_copies()
    f = {"job_number": d["job_number"], "project": d.get("project") or "", "scope": d.get("scope") or "", "task": d.get("task") or "",
         "task_code": d.get("task_code") or "", "step": d.get("step") or "", "step_name": d.get("step_name") or "", "department": d.get("department") or "", "finished_by": d.get("finished_by") or "", "parts": d["part_numbers"],
         "date": util.local(d["created_at"]).strftime("%Y-%m-%d"), "void": bool(d.get("voided_at"))}
    html, height = labels.label_html(d["code"], f, size, copies)
    components.html(html, height=height)


def _open_material(material_id: int, label_id: int) -> None:
    ss = st.session_state
    ss["mlabel_forced"] = None
    ss["mat_kind"] = "raw"
    ui.open_item("mat", int(material_id))


def _lot_detail(lot_id: int) -> None:
    lot = services.lot_info(lot_id)
    if lot is None:
        ui.close_detail("mlabel")
        return
    ui.detail_header("mlabel", lot["code"], f'Material lot · {lot["material"]}{" · " + lot["supplier"] if lot.get("supplier") else ""}')
    a, b, c = st.columns(3)
    a.metric("Received", f'{float(lot["qty_received"]):g} {lot["unit"]}')
    b.metric("Left in the lot", f'{float(lot["qty_left"]):g} {lot["unit"]}')
    c.metric("Received on", util.local(lot["received_at"]).strftime("%Y-%m-%d"))
    st.button(f"Open {lot['material']}", key=f"mlabel_mat_{lot_id}", icon=":material/open_in_new:", on_click=_open_material, args=(int(lot["material_id"]), lot_id))
    size, copies = _size_and_copies()
    lots_ui.show_label(lot_id, size, copies)
