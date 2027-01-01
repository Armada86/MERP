"""The "makes / uses" part of the task dialogs and the counting of pieces on a task: the items a task makes and uses, Count pieces (Made / Scrap / Used) and the
Pieces section of the Finish box. The list of a scope's items and the tree editor are in screens/items_ui.py; the rules are in merp/items.py."""
import pandas as pd
import streamlit as st

from merp import db, items, steps
from screens import ui

LABEL, RANK = items.LEVEL_LABEL, items.RANK


# ---------------------------------------------------------------- inside the task dialogs
def _fill_from_recipe(k: str) -> None:
    """Button callback: put what the recipes ask for into 'This task uses'."""
    ss = st.session_state
    outs = {int(i): int(ss[f"{k}_oq_{i}"]) for i in ss.get(f"{k}_out", [])}
    need = items.recipe_inputs(outs)
    ss[f"{k}_in"] = [i for i in need if i not in outs]
    for i, q in need.items():
        ss[f"{k}_iq_{i}"] = max(1, min(items.MAX_QTY, q))


def task_items_editor(scope_id: int | None, key: str, task_id: int | None = None) -> tuple[dict[int, int], dict[int, int]] | None:
    """What this task makes and uses, chosen from the parts of the task's scope. Returns (inputs, outputs) as {item id: qty},
    or None when the task has no scope (nothing to choose from). Raw material stays in the task's materials."""
    if scope_id is None:
        return None
    ss = st.session_state
    df = items.items_df([scope_id])
    st.markdown("**What this task makes and uses**")
    if df.empty:
        st.caption("This scope has no parts yet. Add them on the job page (the scope's *Parts and assemblies* list) and this task can say which ones it makes and uses. Raw material goes under Materials.")
        return {}, {}
    k = f"{key}_s{int(scope_id)}"
    info = {int(r.id): r for r in df.itertuples()}
    name = {i: f"{r.part_number} · {LABEL[r.level]}" for i, r in info.items()}
    cur_in, cur_out = items.task_io(task_id) if task_id else ({}, {})
    elsewhere = items.planned_elsewhere(scope_id, task_id)

    ss.setdefault(f"{k}_out", [i for i in cur_out if i in info])
    outs_ids = st.multiselect("This task makes", list(info), format_func=name.get, key=f"{k}_out",
                              help="Raw material turned into parts, parts into sub-assemblies, sub-assemblies into assemblies.")
    outputs = {}
    for i in outs_ids:
        qk = f"{k}_oq_{i}"
        ss.setdefault(qk, cur_out.get(i) or max(1, int(info[i].qty_needed) - elsewhere.get(i, 0)))
        outputs[i] = int(st.number_input(f"{info[i].part_number}: quantity made", min_value=1, max_value=items.MAX_QTY, step=1, key=qk))

    top = min((RANK[info[i].level] for i in outputs), default=len(items.LEVELS))
    allowed = [i for i in info if i not in outputs and RANK[info[i].level] < top]
    ss.setdefault(f"{k}_in", [i for i in cur_in if i in allowed])
    ss[f"{k}_in"] = [i for i in ss[f"{k}_in"] if i in allowed]               # a choice that no longer fits (another output) is dropped
    in_ids = st.multiselect("This task uses", allowed, format_func=name.get, key=f"{k}_in",
                            help="Items of a lower level than what the task makes. Raw material is listed under Materials, not here.")
    inputs = {}
    for i in in_ids:
        qk = f"{k}_iq_{i}"
        ss.setdefault(qk, cur_in.get(i) or 1)
        inputs[i] = int(st.number_input(f"{info[i].part_number}: quantity used", min_value=1, max_value=items.MAX_QTY, step=1, key=qk))

    need = items.recipe_inputs(outputs)
    if need:
        text = ", ".join(f"{q} × {info[i].part_number}" for i, q in sorted(need.items(), key=lambda x: info[x[0]].part_number) if i in info)
        st.caption(f"The recipes say this takes: {text}.")
        if {i: q for i, q in need.items() if i not in outputs} != inputs:
            st.button("Fill 'uses' from the recipes", key=f"{k}_fill", icon=":material/auto_fix_high:", on_click=_fill_from_recipe, args=(k,))
            if inputs:
                st.caption(":material/warning: What the task uses is not what the recipes say.")
    return inputs, outputs


# ---------------------------------------------------------------- counting while the work is done
def route_check(step: str | None, io) -> None:
    """Under the makes-and-uses boxes of a task dialog: a note for each item the task makes whose route does not include the task's step."""
    if not step or not io or not io[1]:
        return
    routes = steps.routes(list(io[1]))
    odd = [r for iid, r in routes.items() if step not in r]
    if not odd:
        return
    pn = {int(r.id): r.part_number for r in db.df("SELECT id, part_number FROM scope_items WHERE id = ANY(:i)", i=[int(i) for i in routes]).itertuples()}
    st.caption(":material/info: This task is step " + step + ", but " + ", ".join(f"{pn.get(i, i)} ({steps.route_text(routes[i])})" for i in routes if step not in routes[i])
               + " does not go through it. Its pieces will count as made when this task counts them.")


def _count(task_id: int, item_id: int, kind: str, qkey: str, user_id: int) -> None:
    """Button callback: the operator counts pieces made / used / scrapped."""
    ss = st.session_state
    try:
        res = items.record(task_id, item_id, kind, int(ss.get(qkey, 1)), by=user_id)
    except ValueError as ex:
        ss["_flash_err"] = str(ex)
        return
    n = int(ss.get(qkey, 1))
    ss[qkey] = 1
    if kind == "used" and res["available"] < 0:
        ss["_flash_warn"] = (f"{res['part_number']}: {-res['available']} more were used than were made. "
                             "Tell your supervisor so the counts are checked.")
    else:
        ss["_flash_ok"] = f"{res['part_number']}: {items.KIND_LABEL[kind].lower()} {n} (this task: {res['total']})."


def _undo(task_id: int, item_id: int, kind: str, user_id: int) -> None:
    ss = st.session_state
    try:
        res = items.undo_last(task_id, item_id, kind, by=user_id)
    except ValueError as ex:
        ss["_flash_err"] = str(ex)
        return
    ss["_flash_ok"] = f"{res['part_number']}: the last count ({items.KIND_LABEL[res['kind']].lower()}) was taken back (this task: {res['total']})."


def count_panel(task_id: int, key: str, tio: pd.DataFrame, counts: pd.DataFrame, all_items: pd.DataFrame, user_id: int) -> None:
    """The 'Count pieces' popover of a task that is running or paused: for each part the task makes, add made or scrapped pieces; for each it uses,
    add pieces used; and take the last count back. Everything is saved as it is pressed (a ledger, items.record)."""
    lines = tio[tio["task_id"] == task_id]
    if lines.empty:
        return
    c = counts[counts["task_id"] == task_id].set_index("item_id") if not counts.empty else counts
    info = {int(r.id): r for r in all_items.itertuples()}
    with st.popover("Count pieces", icon=":material/pin:", width="stretch", key=f"count-pop-{key}"):
        st.caption("Count what you made or used as you go; each press is saved. Scrap is not counted as made.")
        for r in lines.sort_values(["role", "part_number"], ascending=[False, True]).itertuples():
            iid = int(r.item_id)
            made = used = scrap = 0
            if not counts.empty and iid in c.index:
                made, used, scrap = int(c.loc[iid, "made"]), int(c.loc[iid, "used"]), int(c.loc[iid, "scrap"])
            it = info.get(iid)
            left = (int(it.made) - int(it.used)) if it is not None else 0
            if r.role == "output":
                st.markdown(f"**{ui.e(r.part_number)}** makes: {made} of {int(r.qty)}" + (f" · {scrap} scrapped" if scrap else ""))
            else:
                st.markdown(f"**{ui.e(r.part_number)}** uses: {used} of {int(r.qty)} · {left} available")
            qk = f"cnt_{key}_{iid}"
            st.session_state.setdefault(qk, 1)
            c1, c2, c3, c4 = st.columns([1.2, 1, 1, 1])
            c1.number_input("Pieces", min_value=1, max_value=items.MAX_QTY, step=1, key=qk, label_visibility="collapsed")
            kinds = ["made", "scrap"] if r.role == "output" else ["used"]
            for col, kind in zip((c2, c3), kinds):
                col.button("Made" if kind == "made" else "Scrap" if kind == "scrap" else "Used", key=f"{qk}_{kind}", width="stretch",
                           type="primary" if kind != "scrap" else "secondary", on_click=_count, args=(task_id, iid, kind, qk, user_id))
            c4.button("Undo", key=f"{qk}_undo", width="stretch", help="Takes back the latest count of this part (made, scrapped or used).",
                      on_click=_undo, args=(task_id, iid, None, user_id))


class FinishKeys(dict):
    """{item id: widget key} of the Pieces boxes of a Finish popover. extra_key / extra_q: the 'parts made' picker that is shown when the task did not say
    what it makes (the key of its list and {item id: key of its quantity box})."""
    extra_key: str | None = None
    extra_q: dict


def finish_inputs(task_id: int, key: str, tio: pd.DataFrame, counts: pd.DataFrame, all_items: pd.DataFrame, scope_id: int | None = None) -> FinishKeys:
    """In the Finish popover: confirm how many of each part were made and used. Starts from what was counted (the plan when nothing was counted).
    A task in a scope that does not say what it makes gets a picker for the parts it made (otherwise nothing would be added to Materials).
    Returns the widget keys; the Mark as done callback reads the values with item_final() and item_extra()."""
    lines = tio[tio["task_id"] == task_id]
    keys = FinishKeys()
    keys.extra_q = {}
    if not lines[lines["role"] == "output"].shape[0] and scope_id is not None:
        _also_made(task_id, key, int(scope_id), lines, keys)
    if lines.empty:
        return keys
    c = counts[counts["task_id"] == task_id].set_index("item_id") if not counts.empty else counts
    info = {int(r.id): r for r in all_items.itertuples()}
    st.markdown("**Pieces**")
    for r in lines.sort_values(["role", "part_number"], ascending=[False, True]).itertuples():
        iid = int(r.item_id)
        counted = int(c.loc[iid, "made" if r.role == "output" else "used"]) if (not counts.empty and iid in c.index) else 0
        k = f"fin_{key}_{iid}"
        default = counted or int(r.qty)
        # the starting value is passed as value= and is part of the key: when the counts change the box is a new one that starts from them again
        # (setting it through session_state is not enough: a popover that was closed at that moment shows the widget's own default, 0)
        k = f"{k}_{default}"
        v = st.number_input(f"{r.part_number}: {'made' if r.role == 'output' else 'used'} (planned {int(r.qty)})", min_value=0, max_value=items.MAX_QTY,
                            value=min(default, items.MAX_QTY), step=1, key=k)
        keys[iid] = k
        it = info.get(iid)
        if r.role == "input" and it is not None:
            avail = int(it.made) - int(it.used)
            if int(v) - counted > avail:
                have = f"Only {avail} {r.part_number} are" if avail > 0 else f"No {r.part_number} is"
                st.warning(f"{have} available (made minus used). You can still finish; the counts will show it as short.")
    return keys


def item_final(keys: dict[int, str]) -> dict[int, int]:
    ss = st.session_state
    return {iid: int(ss[k]) for iid, k in keys.items() if k in ss}


def _also_made(task_id: int, key: str, scope_id: int, lines: pd.DataFrame, keys: FinishKeys) -> None:
    """The picker of a task that has no 'makes' line: which parts of its scope did it make, and how many."""
    df = items.items_df([scope_id])
    if df.empty:
        return
    level = {int(r.id): r.level for r in df.itertuples()}
    used = [int(i) for i in lines[lines["role"] == "input"]["item_id"]]
    floor = max((RANK[level[i]] for i in used if i in level), default=-1)
    allowed = [r for r in df.itertuples() if int(r.id) not in used and RANK[r.level] > floor]
    if not allowed:
        return
    info = {int(r.id): r for r in allowed}
    k = f"finx_{key}"
    st.markdown("**Parts this task made**")
    st.caption("This task was not set to make any part, so nothing would be added to Materials. Choose the parts it made and how many: "
               "they are counted as made when you press Mark as done.")
    chosen = st.multiselect("Parts made", list(info), format_func=lambda i: f"{info[i].part_number} · {LABEL[info[i].level]}", key=k, placeholder="Choose the parts")
    for i in chosen:
        default = max(1, int(info[i].qty_needed) - int(info[i].made))
        qk = f"{k}_q_{i}_{default}"
        st.number_input(f"{info[i].part_number}: made (needed {int(info[i].qty_needed)})", min_value=1, max_value=items.MAX_QTY, value=min(default, items.MAX_QTY),
                        step=1, key=qk)
        keys.extra_q[i] = qk
    keys.extra_key = k


def item_extra(keys: FinishKeys) -> dict[int, int]:
    """{item id: quantity} of the parts picked in the Finish popover for a task that was not set to make any."""
    ss = st.session_state
    k = getattr(keys, "extra_key", None)
    if not k:
        return {}
    return {int(i): int(ss[qk]) for i, qk in keys.extra_q.items() if i in (ss.get(k) or []) and qk in ss}
