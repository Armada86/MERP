"""Reopening a finished task (administrators): ask what happens to the parts the task counted and to the skid labels it made, instead of leaving
them behind. A task that counted nothing and made no label gets the plain question it always had."""
import pandas as pd
import streamlit as st

from merp import labels, live, services, ui

PARTS = {"keep": "Keep them. The pieces stay in stock and the task goes on from these counts.",
         "take_back": "Take them back. Stock goes down by what the task made, and its counts start again from zero."}
LABELS = {"keep": "Keep them. The labels stay valid.",
          "void": "Void them. They stay in Labels made, marked Voided, and are not printed again. A new label is made when the task is finished again."}


def open_reopen(task: dict, by: int) -> None:
    """Called by the Reopen task button."""
    tid, name = int(task["id"]), task["name"]
    pv = services.reopen_preview(tid)
    if pv["parts"].empty and pv["skids"].empty:
        ui.confirm("Reopen this task?", f"“{name}” goes back to Paused with its time kept, and the material it used is put back into stock. "
                   "Finish it again when it is really done.", "Yes, reopen the task", lambda: services.reopen_task(tid, by=by), keep_label="No, keep it done")
        return
    for k in [k for k in st.session_state if str(k).startswith(f"ro_{tid}_")]:
        del st.session_state[k]
    ui.show_dialog(_dialog, tid, name, by)


def _sync_labels(tid: int) -> None:
    """The labels follow the parts by default (taking the parts back means the old labels are wrong); the person can still choose differently."""
    ss = st.session_state
    ss[f"ro_{tid}_labels"] = "void" if ss.get(f"ro_{tid}_parts") == "take_back" else "keep"


@st.dialog("Reopen this task?", width="large")
def _dialog(tid: int, name: str, by: int) -> None:
    ss = st.session_state
    pv = services.reopen_preview(tid)
    parts, skids = pv["parts"], pv["skids"]
    st.write(f"“{name}” goes back to **Paused** with its time kept. The raw material it used is put back into stock and is taken out again when the task "
             "is finished. This task also made the following, so choose what happens to it.")
    pk, lk = f"ro_{tid}_parts", f"ro_{tid}_labels"
    parts_choice, labels_choice = "keep", "keep"
    if not parts.empty:
        st.markdown("**Parts and assemblies this task counted**")
        st.dataframe(pd.DataFrame({"Code": parts["code"], "Made": parts["made"], "Scrapped": parts["scrap"], "Used": parts["used"],
                                   "In stock now": parts["stock"], "In stock if taken back": parts["stock_after"]}), hide_index=True, width="stretch")
        parts_choice = st.radio("What should happen to these counts?", list(PARTS), format_func=PARTS.get, key=pk, on_change=_sync_labels, args=(tid,))
        short = parts[parts["stock_after"] < 0]
        if parts_choice == "take_back" and not short.empty:
            st.warning("Later tasks have already used some of these pieces, so taking them back leaves less than nothing in stock: "
                       + ", ".join(f"{r.code} ({int(r.stock_after)})" for r in short.itertuples()) + ".")
    if not skids.empty:
        st.markdown("**Skid labels made from this task**")
        st.write(", ".join(f"{r.code} ({labels.total_text(r.part_numbers) or 'no part numbers'})" for r in skids.itertuples()))
        ss.setdefault(lk, "keep")
        labels_choice = st.radio("What should happen to these labels?", list(LABELS), format_func=LABELS.get, key=lk)
    reason = ""
    if parts_choice == "take_back" or labels_choice == "void":
        reason = st.text_input("Reason (optional)", key=f"ro_{tid}_reason", max_chars=200, help="Kept in the audit log and with the voided labels.")
    todo = ["The task goes back to Paused.", "The raw material it used goes back into stock."]
    if not parts.empty:
        n, one = len(parts), len(parts) == 1
        todo.append(f"{n} counted item{'' if one else 's'} {'is' if one else 'are'} {'taken back' if parts_choice == 'take_back' else 'kept in stock'}.")
    if not skids.empty:
        n, one = len(skids), len(skids) == 1
        todo.append(f"{n} label{'' if one else 's'} {'is' if one else 'are'} {'voided' if labels_choice == 'void' else 'kept valid'}.")
    st.caption("This will: " + " ".join(todo))
    a, b = st.columns(2)
    if a.button("Reopen the task", type="primary", width="stretch", key=f"ro_{tid}_go"):
        live.release()
        services.reopen_task(tid, by=by, parts=parts_choice, labels=labels_choice, reason=reason)
        st.rerun()
    if b.button("Cancel", width="stretch", key=f"ro_{tid}_no"):
        live.release()
        st.rerun()
