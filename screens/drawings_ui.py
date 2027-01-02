"""The Drawings window of a scope: open, download, add and delete its PDF files. Everybody may open them; the office adds and deletes."""
import base64

import streamlit as st

from merp import drawing_files, live, util
from merp.queries import drawings as q
from screens import ui


def button(scope_id: int, scope_name: str, count: int, key: str, label: str = "Drawings") -> None:
    if st.button(f"{label} ({count})", key=key, icon=":material/folder_open:", help="Open, download or add the drawing files (PDF) of this scope."):
        for k in [x for x in list(st.session_state) if str(x).startswith(f"drw{scope_id}_")]:      # (a new opening starts clean)
            st.session_state.pop(k, None)
        ui.show_dialog(files_dialog, int(scope_id), scope_name)


def _office() -> bool:
    return (st.session_state.get("user") or {}).get("role") in ("admin", "supervisor")


def _size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def _upload(scope_id: int) -> None:
    ss = st.session_state
    turn = ss.get(f"drw{scope_id}_turn", 0)
    files = ss.get(f"drw{scope_id}_up{turn}") or []
    if not files:
        return
    try:
        done = drawing_files.save(scope_id, [(f.name, f.getvalue()) for f in files], by=ss["user"]["id"])
        said = [f"{len(done['added'])} added" if done["added"] else "", f"{len(done['replaced'])} replaced by a newer file" if done["replaced"] else "",
                f"{len(done['same'])} already kept" if done["same"] else ""]
        ss[f"drw{scope_id}_ok"] = ", ".join(x for x in said if x).capitalize() + "."
    except (ValueError, PermissionError) as ex:
        ss[f"drw{scope_id}_err"] = str(ex)
    ss[f"drw{scope_id}_turn"] = turn + 1                          # (an empty box again for the next files)


def _set(key: str, value) -> None:
    st.session_state[key] = value


def _delete(scope_id: int, drawing_id: int) -> None:
    ss = st.session_state
    if str(ss.get(f"drw{scope_id}_typed", "")).strip().lower() != "delete":
        ss[f"drw{scope_id}_err"] = "Nothing was deleted: type the word delete first."
        return
    try:
        name = drawing_files.delete(drawing_id, by=ss["user"]["id"])
        if name:
            ss[f"drw{scope_id}_ok"] = f"{name} deleted."
    except PermissionError as ex:
        ss[f"drw{scope_id}_err"] = str(ex)
    ss.pop(f"drw{scope_id}_ask", None)
    ss.pop(f"drw{scope_id}_view", None)


ZOOMS = {100: "Whole sheet", 200: "2×", 400: "4×", 800: "8×"}


@st.cache_data(max_entries=12, show_spinner="Drawing the sheet…")
def _sheet(drawing_id: int, number: int) -> tuple[str, int]:
    """A sheet as a picture for the page (kept: a drawing's contents never change under its id), and how many sheets the file has."""
    data = drawing_files.contents(drawing_id)
    if data is None:
        raise ValueError("This file is no longer there.")
    png, count = drawing_files.sheet_picture(data, number)
    return base64.b64encode(png).decode(), count


def _view(drawing_id: int) -> None:
    ss = st.session_state
    key = f"drwv{drawing_id}_sheet"
    number = ss.get(key, 1)
    try:
        picture, count = _sheet(drawing_id, number)
    except ValueError as ex:
        st.error(str(ex))
        return
    zoom = st.segmented_control("Zoom", list(ZOOMS), default=100, format_func=ZOOMS.get, key=f"drwv{drawing_id}_zoom", label_visibility="collapsed") or 100
    if count > 1:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("Previous sheet", key=f"drwv{drawing_id}_prev", icon=":material/chevron_left:", disabled=number <= 1, on_click=_set, args=(key, number - 1))
            st.button("Next sheet", key=f"drwv{drawing_id}_next", icon=":material/chevron_right:", disabled=number >= count, on_click=_set, args=(key, number + 1))
            st.caption(f"Sheet {number} of {count}")
    st.html(f'<div class="drw-sheet"><img alt="Sheet {number}" style="width:{zoom}%" src="data:image/png;base64,{picture}"></div>')


def _row(scope_id: int, r, current: bool) -> None:
    ss = st.session_state
    i = int(r.id)
    when = f"{util.local(r.uploaded_at):%b %d, %Y}"
    who = f" by {r.uploaded_by}" if isinstance(r.uploaded_by, str) else ""
    old = "" if current else f" · replaced {util.local(r.replaced_at):%b %d, %Y}"
    with st.container(border=True, key=f"drw-row-{i}"):
        st.html(f'<div><b>{ui.e(r.name)}</b><div class="il-sub">{_size(int(r.size))} · added {when}{ui.e(who)}{old}</div></div>')
        with st.container(horizontal=True):
            shown = ss.get(f"drw{scope_id}_view") == i
            st.button("Close view" if shown else "View", key=f"drw_view_{i}", icon=":material/visibility:", type="primary" if current and not shown else "secondary",
                      on_click=_set, args=(f"drw{scope_id}_view", None if shown else i))
            st.download_button("Download", data=lambda i=i: drawing_files.contents(i) or b"", file_name=r.name, mime="application/pdf",
                               icon=":material/download:", key=f"drw_down_{i}", on_click="ignore")
            if _office():
                st.button("Delete", key=f"drw_del_{i}", icon=":material/delete:", on_click=_set, args=(f"drw{scope_id}_ask", i))
        if ss.get(f"drw{scope_id}_ask") == i:
            st.warning(f"Delete {r.name} for good? This cannot be undone.")
            st.text_input("Type delete to confirm", key=f"drw{scope_id}_typed")
            with st.container(horizontal=True):
                st.button("Yes, delete it", key=f"drw_yes_{i}", type="primary", on_click=_delete, args=(scope_id, i))
                st.button("Keep it", key=f"drw_no_{i}", on_click=_set, args=(f"drw{scope_id}_ask", None))
        if ss.get(f"drw{scope_id}_view") == i:
            _view(i)


@st.dialog("Drawings", width="large", on_dismiss=live.release)
def files_dialog(scope_id: int, scope_name: str) -> None:
    ss = st.session_state
    st.caption(f"Scope {scope_name}.")
    for kind, show in (("ok", st.success), ("err", st.error)):
        msg = ss.pop(f"drw{scope_id}_{kind}", None)
        if msg:
            show(msg)
    rows = q.drawings_of_scope(scope_id)
    current, old = rows[rows["replaced_at"].isna()], rows[rows["replaced_at"].notna()]
    if current.empty:
        st.info("No drawings are kept with this scope yet." + (" Add them below, or with Read drawings." if _office() else ""))
    for r in current.itertuples():
        _row(scope_id, r, True)
    if not old.empty:
        with st.expander(f"Replaced files ({len(old)})"):
            for r in old.itertuples():
                _row(scope_id, r, False)
    if _office():
        st.file_uploader("Add drawings (PDF)", type=["pdf"], accept_multiple_files=True, key=f"drw{scope_id}_up{ss.get(f'drw{scope_id}_turn', 0)}",
                         on_change=_upload, args=(scope_id,))
        st.caption("A file with the same name as a kept one replaces it; the old one stays under Replaced files.")
