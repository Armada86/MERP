"""The labels that were made, all in one list (Materials > Labels): the skid labels of finished tasks (SK000123) and the labels of received
material lots (LT000123). A label opens by its number, typed or scanned, or from the list; the label itself is shown again, ready to print."""

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from merp import auth, db, label_book, labels, services, skid, util
from screens import lots_ui, reopen_ui, ui











def _scan() -> None:
    """Callback of the scan box: open the label with that number (the box is emptied for the next scan)."""
    ss = st.session_state
    text = ss.get("lbl_scan") or ""
    ss["lbl_scan"] = ""
    if not text.strip():
        return
    found, why = label_book.find(text)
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
    """The Labels tab: the scan box, the list of every label, and the label that was opened."""
    ss = st.session_state
    if ss.get("mlabel_forced") is None and ss.get("mlabel_mode") is None:
        if msg := ss.pop("_lbl_msg", None):
            st.warning(msg)
        st.text_input("Scan or type a label number", key="lbl_scan", on_change=_scan, icon=":material/qr_code_scanner:", placeholder="SK000003 or LT000123",
                      help="Scan the barcode of a label (a keyboard-style scanner types the number and presses Enter) or type its number, then press Enter. "
                           "Skid labels start with SK, material lot labels with LT. The search box below the list also finds a job, a part number or a supplier.")
    df = label_book.labels_df()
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
    d = label_book.skid_fields(skid_id)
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
