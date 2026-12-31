"""Undoing a task, or one of its labels (administrators): ask what happens to the parts the task counted and to the skid labels it made, instead of
leaving them behind. Reopening a finished task, deleting a task and voiding a single label all ask; a task that counted nothing and made no label gets
the plain question it always had."""
import pandas as pd
import streamlit as st

from merp import labels, live, services, skid, util
from screens import ui

PARTS = {"keep": "Keep them. The pieces stay in stock.",
         "take_back": "Take them back. Stock goes down by what the task made, and its counts start again from zero."}
LABELS = {"keep": "Keep them. The labels stay valid.",
          "void": "Void them. They stay in Materials > Labels, marked Voided, and are not printed again."}
PARTS_KEEP_REOPEN = "Keep them. The pieces stay in stock and the task goes on from these counts."
LABELS_VOID_REOPEN = "Void them. They stay in Materials > Labels, marked Voided, and are not printed again. A new label is made when the task is finished again."
PARTS_KEEP_DELETE = "Keep them. The pieces stay in stock, no longer tied to a task."


def _clear(prefix: str, tid: int) -> None:
    for k in [k for k in st.session_state if str(k).startswith(f"{prefix}_{tid}_")]:
        del st.session_state[k]


def open_reopen(task: dict, by: int) -> None:
    """Called by the Reopen task button."""
    tid, name = int(task["id"]), task["name"]
    pv = services.reopen_preview(tid)
    if pv["parts"].empty and pv["skids"].empty:
        ui.confirm("Reopen this task?", f"“{name}” goes back to Paused with its time kept, and the material it used is put back into stock. "
                   "Finish it again when it is really done.", "Yes, reopen the task", lambda: services.reopen_task(tid, by=by), keep_label="No, keep it done")
        return
    _clear("ro", tid)
    ui.show_dialog(_reopen_dialog, tid, name, by)


def open_delete(task: dict, by: int) -> None:
    """Called by the Delete task button."""
    tid, name = int(task["id"]), task["name"]
    pv = services.reopen_preview(tid)
    plain = f"“{name}” and its timer are permanently removed." + (" The material it used is put back into stock." if task["status"] == "completed" else "")
    if pv["parts"].empty and pv["skids"].empty:
        ui.confirm("Delete this task?", plain, "Yes, delete the task", lambda: services.delete_task(tid, by=by), keep_label="No, keep it")
        return
    _clear("rd", tid)
    st.session_state[f"rd_{tid}_parts"] = "take_back"                     # deleting a task undoes what it made; the person can still keep it
    st.session_state[f"rd_{tid}_labels"] = "void"
    ui.show_dialog(_delete_dialog, tid, name, by)


def _sync_labels(key: str) -> None:
    """The labels follow the parts by default (taking the parts back means the old labels are wrong); the person can still choose differently."""
    ss = st.session_state
    ss[f"{key}_labels"] = "void" if ss.get(f"{key}_parts") == "take_back" else "keep"


@st.dialog("Reopen this task?", width="large")
def _reopen_dialog(tid: int, name: str, by: int) -> None:
    _task_body(tid, name, by, "reopen")


@st.dialog("Delete this task?", width="large")
def _delete_dialog(tid: int, name: str, by: int) -> None:
    _task_body(tid, name, by, "delete")


def _task_body(tid: int, name: str, by: int, mode: str) -> None:
    ss = st.session_state
    key = "ro_%d" % tid if mode == "reopen" else "rd_%d" % tid
    pv = services.reopen_preview(tid)
    parts, skids = pv["parts"], pv["skids"]
    serial = util.task_code(tid)
    if mode == "reopen":
        st.write(f"**{serial}** “{name}” goes back to **Paused** with its time kept. The raw material it used is put back into stock and is taken out again "
                 "when the task is finished. This task also made the following, so choose what happens to it.")
    else:
        st.write(f"**{serial}** “{name}” and its timer are permanently removed, and the raw material it used is put back into stock. "
                 "This task also made the following, so choose what happens to it.")
    pk, lk = f"{key}_parts", f"{key}_labels"
    parts_choice, labels_choice = "keep", "keep"
    if not parts.empty:
        st.markdown("**Parts and assemblies this task counted**")
        st.dataframe(pd.DataFrame({"Code": parts["code"], "Made": parts["made"], "Scrapped": parts["scrap"], "Used": parts["used"],
                                   "In stock now": parts["stock"], "In stock if taken back": parts["stock_after"]}), hide_index=True, width="stretch")
        ss.setdefault(pk, "keep")
        opts = PARTS | {"keep": PARTS_KEEP_REOPEN if mode == "reopen" else PARTS_KEEP_DELETE}
        parts_choice = st.radio("What should happen to these counts?", list(opts), format_func=opts.get, key=pk, on_change=_sync_labels, args=(key,))
        short = parts[parts["stock_after"] < 0]
        if parts_choice == "take_back" and not short.empty:
            st.warning("Later tasks have already used some of these pieces, so taking them back leaves less than nothing in stock: "
                       + ", ".join(f"{r.code} ({int(r.stock_after)})" for r in short.itertuples()) + ".")
    if not skids.empty:
        st.markdown(f"**Skid labels made from this task ({len(skids)})**")
        for r in skids.itertuples():
            st.write(f"{r.code}: {labels.total_text(r.part_numbers) or 'no part numbers'}")
        ss.setdefault(lk, "keep")
        opts = LABELS | {"void": LABELS_VOID_REOPEN if mode == "reopen" else LABELS["void"]}
        labels_choice = st.radio("What should happen to these labels?", list(opts), format_func=opts.get, key=lk)
    reason = ""
    if parts_choice == "take_back" or labels_choice == "void":
        reason = st.text_input("Reason (optional)", key=f"{key}_reason", max_chars=200, help="Kept in the audit log and with the voided labels.")
    todo = ["The task goes back to Paused." if mode == "reopen" else "The task is deleted.", "The raw material it used goes back into stock."]
    if not parts.empty:
        n, one = len(parts), len(parts) == 1
        todo.append(f"{n} counted item{'' if one else 's'} {'is' if one else 'are'} {'taken back' if parts_choice == 'take_back' else 'kept in stock'}.")
    if not skids.empty:
        n, one = len(skids), len(skids) == 1
        todo.append(f"{n} label{'' if one else 's'} {'is' if one else 'are'} {'voided' if labels_choice == 'void' else 'kept valid'}.")
    st.caption("This will: " + " ".join(todo))
    a, b = st.columns(2)
    if a.button("Reopen the task" if mode == "reopen" else "Delete the task", type="primary", width="stretch", key=f"{key}_go"):
        live.release()
        if mode == "reopen":
            services.reopen_task(tid, by=by, parts=parts_choice, labels=labels_choice, reason=reason)
        else:
            services.delete_task(tid, by=by, parts=parts_choice, labels=labels_choice, reason=reason)
        st.rerun()
    if b.button("Cancel", width="stretch", key=f"{key}_no"):
        live.release()
        st.rerun()


# ---------------------------------------------------------------- one label
def open_void_label(skid_id: int, by: int) -> None:
    """Called by the Void label button of a label in Materials > Labels."""
    _clear("vl", skid_id)
    ui.show_dialog(_label_dialog, skid_id, by)


@st.dialog("Void this label?", width="large")
def _label_dialog(skid_id: int, by: int) -> None:
    pv = skid.preview(skid_id)
    if pv is None or pv["voided"]:
        st.info("This label is already voided." if pv else "This label no longer exists.")
        if st.button("Close", key=f"vl_{skid_id}_close"):
            live.release()
            st.rerun()
        return
    key = f"vl_{skid_id}"
    parts = pv["parts"]
    st.write(f"**{pv['code']}** stays in the list of labels, marked **Voided**, and is not printed again. The barcode may already be on a skid, "
             "so the label itself is never erased.")
    choice = "keep"
    if not parts.empty:
        st.markdown("**Parts on this label**")
        st.dataframe(pd.DataFrame({"Code": parts["code"], "On the label": parts["on_label"], "Taken back": parts["taken_back"],
                                   "In stock now": parts["stock"], "In stock if taken back": parts["stock_after"]}), hide_index=True, width="stretch")
        st.session_state.setdefault(f"{key}_parts", "take_back")
        opts = {"take_back": "Take these parts back. The pieces on this label are taken off the stock of made parts.",
                "keep": "Keep the parts. Only the label is voided; the pieces stay in stock."}
        choice = st.radio("What should happen to these parts?", list(opts), format_func=opts.get, key=f"{key}_parts")
        short = parts[parts["stock_after"] < 0]
        if choice == "take_back" and not short.empty:
            st.warning("Later tasks have already used some of these pieces, so taking them back leaves less than nothing in stock: "
                       + ", ".join(f"{r.code} ({int(r.stock_after)})" for r in short.itertuples()) + ".")
        cut = parts[parts["taken_back"] < parts["on_label"]]
        if choice == "take_back" and not cut.empty:
            st.caption("Fewer than the label says are taken back for " + ", ".join(cut["code"]) + ", because the task counted fewer.")
    else:
        st.caption("No part on this label is linked to a counted part, so there is nothing to take back.")
    if pv["unlinked"]:
        st.caption("Not linked (no quantity, or not a part of this job), so they are never taken back: " + ", ".join(pv["unlinked"]) + ".")
    reason = st.text_input("Reason (optional)", key=f"{key}_reason", max_chars=200, help="Kept with the label and in the audit log.")
    a, b = st.columns(2)
    if a.button("Void the label", type="primary", width="stretch", key=f"{key}_go"):
        live.release()
        skid.void(skid_id, by, parts=choice if not parts.empty else "keep", reason=reason)
        st.rerun()
    if b.button("Cancel", width="stretch", key=f"{key}_no"):
        live.release()
        st.rerun()
