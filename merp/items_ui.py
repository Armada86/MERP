"""Screens for the parts and assemblies of a scope (rules and data: items.py): the list in a scope, the add and edit dialogs,
and the "makes / uses" part of the task dialogs."""
import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import items, live, ui, util

LABEL, RANK = items.LEVEL_LABEL, items.RANK


def _plan(r) -> str:
    """What the tasks are set to make of an item, against what is needed."""
    need, got = int(r.qty_needed), int(r.planned)
    if got == 0:
        return "No task makes it yet"
    return f"{got} of {need}" + ("" if got == need else f" ({need - got} missing)" if got < need else f" ({got - need} extra)")


def _made(r) -> str:
    """What has really been counted: 6 of 10, with the scrap beside it."""
    if not int(r.made) and not int(r.scrap):
        return ""
    return f"{int(r.made)} of {int(r.qty_needed)}" + (f" · {int(r.scrap)} scrapped" if int(r.scrap) else "")


def items_section(sc: dict, df: pd.DataFrame) -> None:
    """The list of a scope as a table; pick an item below it to edit or delete it. Add parts opens the dialog that takes pasted lines."""
    sid = int(sc["id"])
    ss = st.session_state
    name = ui.scope_name(sc["number"], sc["title"])
    with st.expander(f"Parts and assemblies ({len(df)})", expanded=len(df) > 0, icon=":material/category:", key=f"items-exp-{sid}"):
        picked = None
        if df.empty:
            st.caption("Nothing listed yet. Add the parts of this scope with their quantities, then the sub-assemblies and assemblies they go into.")
        else:
            body = "".join(
                f'<tr><td data-l="Level">{ui.e(LABEL[r.level])}</td><td data-l="Part number"><b>{ui.e(r.part_number)}</b></td>'
                f'<td data-l="Description">{ui.e(util.nn(r.description) or "")}</td><td data-l="Needed" class="n">{int(r.qty_needed)}</td>'
                f'<td data-l="Planned" class="{"ok" if int(r.planned) == int(r.qty_needed) else "warn"}">{ui.e(_plan(r))}</td>'
                f'<td data-l="Made" class="{"ok" if int(r.made) >= int(r.qty_needed) else ""}">{ui.e(_made(r))}</td>'
                f'<td data-l="Available" class="n {"warn" if int(r.made) - int(r.used) < 0 else ""}">{int(r.made) - int(r.used) if (int(r.made) or int(r.used)) else ""}</td>'
                f'<td data-l="Made of (per one)">{ui.e(r.made_of)}</td></tr>' for r in df.itertuples())
            st.html('<div class="itbl"><table><thead><tr><th>Level</th><th>Part number</th><th>Description</th><th class="n">Needed</th>'
                    f'<th>Planned</th><th>Made</th><th class="n">Available</th><th>Made of (per one)</th></tr></thead><tbody>{body}</tbody></table></div>')
            ids = [int(i) for i in df["id"]]
            names = {int(r.id): f"{r.part_number} · {LABEL[r.level]}" for r in df.itertuples()}
            pk = f"items-pick-{sid}"
            if ss.get(pk) not in ids:
                ss.pop(pk, None)
            pick = st.selectbox("Edit or delete an item", ids, index=None, format_func=names.get, key=pk, placeholder="Pick an item")
            picked = None if pick is None else df[df["id"] == pick].iloc[0]
        c1, c2, c3 = st.columns(3)
        if c1.button("Add parts", key=f"items-add-{sid}", icon=":material/add:", width="stretch",
                     help="Type or paste a list: part number, quantity, description."):
            ui.show_dialog(add_items_dialog, sid, name)
        if picked is not None:
            if c2.button(f"Edit {picked['part_number']}", key=f"items-edit-{sid}", icon=":material/edit:", width="stretch"):
                ui.show_dialog(edit_item_dialog, int(picked["id"]), sid)
            if c3.button(f"Delete {picked['part_number']}", key=f"danger-items-del-{sid}", icon=":material/delete:", width="stretch"):
                where = items.usage(int(picked["id"]))
                if where:
                    ss[f"_items_err_{sid}"] = f"{picked['part_number']} is still used in " + " and in ".join(where) + ". Take it out there first."
                else:
                    ui.confirm(f"Delete {picked['part_number']}?", "It is removed from the scope's list (and its own recipe with it).", "Yes, delete it",
                               lambda i=int(picked["id"]): items.delete_item(i), keep_label="No, keep it")
        err = ss.pop(f"_items_err_{sid}", None)
        if err:
            st.error(err)


@st.dialog("Add parts and assemblies", width="large")
def add_items_dialog(scope_id: int, scope_name: str) -> None:
    st.caption(f"Scope {scope_name}")
    with st.form(f"add_items_{scope_id}"):
        level = st.selectbox("What are you adding?", items.LEVELS, format_func=LABEL.get,
                             help="Add the parts first, then the sub-assemblies, then the assemblies. A recipe (what a sub-assembly or assembly is made of) is set by editing it.")
        raw = st.text_area("One per line: part number, quantity, description (optional)", height=220,
                           placeholder="P001, 10, Base plate\nP002, 20, Side bracket",
                           help="Separate the three with commas, semicolons or tabs, so a list copied from Excel can be pasted as it is.")
        if st.form_submit_button("Add", type="primary"):
            rows, errors = items.parse_item_lines(raw)
            if errors:
                for e in errors[:8]:
                    st.error(e)
                if len(errors) > 8:
                    st.caption(f"... and {len(errors) - 8} more lines to fix.")
                return
            if not rows:
                st.error("Type at least one line.")
                return
            try:
                items.add_items(scope_id, level, rows)
            except ValueError as ex:
                st.error(str(ex))
                return
            except IntegrityError:                          # somebody added one of these part numbers a moment ago
                st.error("One of these part numbers was added a moment ago by someone else. Open the list again and check.")
                return
            live.release()
            st.rerun()


@st.dialog("Edit part or assembly", width="large")
def edit_item_dialog(item_id: int, scope_id: int) -> None:
    ss = st.session_state
    df = items.items_df([scope_id])
    mine = df[df["id"] == item_id]
    if mine.empty:
        st.warning("This item was deleted.")
        return
    row = mine.iloc[0]
    k = f"ei{item_id}"
    cur = items.components_of(item_id)
    level = st.selectbox("Level", items.LEVELS, index=items.LEVELS.index(row["level"]), format_func=LABEL.get, key=f"{k}_lvl")
    c1, c2 = st.columns([2, 1])
    number = c1.text_input("Part number", row["part_number"], max_chars=60, key=f"{k}_num")
    qty = c2.number_input("Quantity needed", min_value=1, max_value=items.MAX_QTY, step=1, value=int(row["qty_needed"]), key=f"{k}_qty")
    desc = st.text_input("Description", util.nn(row["description"]) or "", max_chars=120, key=f"{k}_desc")
    comps: dict[int, int] = {}
    if level != "part":
        cands = df[(df["level"].map(RANK) < RANK[level]) & (df["id"] != item_id)]
        ids = [int(i) for i in cands["id"]]
        names = {int(r.id): f"{r.part_number} · {LABEL[r.level]}" for r in cands.itertuples()}
        st.markdown(f"**Made of** (what goes into one {number.strip() or 'unit'})")
        if not ids:
            st.caption("There is nothing of a lower level in this scope yet. Add the parts it is made of first.")
        else:
            ck = f"{k}_mk_{level}"
            ss.setdefault(ck, [i for i in cur if i in ids])
            chosen = st.multiselect("Items it is made of", ids, format_func=names.get, key=ck, label_visibility="collapsed",
                                    placeholder="Choose the parts (and sub-assemblies) that go into it")
            for cid in chosen:
                qk = f"{k}_q_{cid}"
                ss.setdefault(qk, cur.get(cid, 1))
                comps[cid] = st.number_input(f"{names[cid].split(' · ')[0]}: quantity in one {number.strip() or 'unit'}", min_value=1,
                                             max_value=items.MAX_QTY, step=1, key=qk)
    where = items.usage(item_id)
    if where:
        st.caption("Used in " + " and in ".join(where) + ".")
    hist = items.history(item_id, 12)
    if not hist.empty:
        with st.expander(f"Counts so far (made {int(row['made'])}, used {int(row['used'])}, scrapped {int(row['scrap'])})"):
            st.html("<table class='itbl-h'>" + "".join(
                f"<tr><td>{ui.e(h.created_at.strftime('%b %d %H:%M'))}</td><td>{ui.e(items.KIND_LABEL[h.kind])} {int(h.qty):+d}</td>"
                f"<td>{ui.e(util.nn(h.task) or 'deleted task')}</td><td>{ui.e(util.nn(h.person) or '')}</td><td>{ui.e(util.nn(h.note) or '')}</td></tr>"
                for h in hist.itertuples()) + "</table>")
    if st.button("Save", type="primary", key=f"{k}_save"):
        if not number.strip():
            st.error("Enter a part number.")
        elif items.number_taken(scope_id, number, item_id):
            st.error(f"This scope already has an item numbered {number.strip()}.")
        else:
            try:
                items.save_item(item_id, level, number, desc, int(qty), comps)
            except ValueError as ex:
                st.error(str(ex))
                return
            except IntegrityError:
                st.error(f"This scope already has an item numbered {number.strip()}.")
                return
            live.release()
            st.rerun()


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


def finish_inputs(task_id: int, key: str, tio: pd.DataFrame, counts: pd.DataFrame, all_items: pd.DataFrame) -> dict[int, str]:
    """In the Finish popover: confirm how many of each part were made and used. Starts from what was counted (the plan when nothing was counted).
    Returns {item id: widget key}; the Mark as done callback reads the values with item_final()."""
    lines = tio[tio["task_id"] == task_id]
    keys: dict[int, str] = {}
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
