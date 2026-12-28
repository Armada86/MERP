"""Screens for the parts and assemblies of a scope (rules and data: items.py): the list in a scope, the add and edit dialogs,
and the "makes / uses" part of the task dialogs."""
import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import items, live, ui, util

LABEL, RANK = items.LEVEL_LABEL, items.RANK
PLURAL = {"part": "Parts", "subassembly": "Sub-assemblies", "assembly": "Assemblies"}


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


def _tree_rows(df: pd.DataFrame, links: pd.DataFrame) -> str:
    """The rows of the tree table: each assembly with what goes into it below, indented; progress only on the first time an item is listed."""
    number = {int(r.id): r.part_number for r in df.itertuples()}
    out = []
    for x in items.tree_order(df, links):
        r, d, first = x["row"], x["depth"], x["first"]
        desc = util.nn(r.description) or ""
        per = (f'<td class="per n" data-l="In one {ui.e(number.get(x["parent"], ""))}">× {int(x["qty_per"])}</td>' if x["qty_per"] else '<td class="n"></td>')
        item = (f'<td class="item" data-l="Item"><span class="ind" style="padding-left:{d * 1.4:.1f}rem">{"<span class=arr>↳</span>" if d else ""}'
                f'<b>{ui.e(r.part_number)}</b><span class="lvl">{ui.e(LABEL[r.level])}</span></span>'
                + (f'<div class="d" style="padding-left:{d * 1.4:.1f}rem">{ui.e(desc)}</div>' if desc else "") + "</td>")
        if first:
            cells = (f'<td data-l="Needed" class="n">{int(r.qty_needed)}</td>'
                     f'<td data-l="Planned" class="{"ok" if int(r.planned) == int(r.qty_needed) else "warn"}">{ui.e(_plan(r))}</td>'
                     f'<td data-l="Made" class="{"ok" if int(r.made) >= int(r.qty_needed) else ""}">{ui.e(_made(r))}</td>'
                     f'<td data-l="Available" class="n {"warn" if int(r.made) - int(r.used) < 0 else ""}">'
                     f'{int(r.made) - int(r.used) if (int(r.made) or int(r.used)) else ""}</td>')
        else:
            cells = '<td class="n"></td><td></td><td></td><td class="n"></td>'
        out.append(f'<tr class="{"top" if d == 0 else ""}{" rep" if not first else ""}" style="--d:{d}">{item}{per}{cells}</tr>')
    return "".join(out)


def items_section(sc: dict, df: pd.DataFrame, links: pd.DataFrame) -> None:
    """A scope's assembly tree as a table (assemblies, what goes into them, and so on, with the quantity in one of the item above and the total
    needed); pick an item below it to edit or delete it. Add to the tree opens the builder."""
    sid = int(sc["id"])
    ss = st.session_state
    name = ui.scope_name(sc["number"], sc["title"])
    with st.expander(f"Parts and assemblies ({len(df)})", expanded=True, icon=":material/category:", key=f"items-exp-{sid}"):
        picked = None
        if df.empty:
            st.caption("Nothing listed yet. Start with the assemblies and how many of each this scope needs, then add what goes into each one: "
                       "sub-assemblies, and under them the parts, with how many go into ONE of the item above.")
        else:
            st.html('<div class="itbl"><table><thead><tr><th>Item</th><th class="n">In one</th><th class="n">Needed</th><th>Planned</th><th>Made</th>'
                    f'<th class="n">Available</th></tr></thead><tbody>{_tree_rows(df, links)}</tbody></table></div>')
            lines, stack = {}, []                                   # every line of the tree, once: "A001 › SA001 › P001 (× 3)"
            for x in items.tree_order(df, links):
                stack = stack[:x["depth"]] + [x["row"].part_number]
                key = f"{x['parent'] or 0}:{int(x['row'].id)}"
                lines.setdefault(key, " › ".join(stack) + (f"  (× {int(x['qty_per'])})" if x["qty_per"] else f"  (needs {int(x['row'].qty_needed)})"))
            pk = f"items-pick-{sid}"
            if ss.get(pk) not in lines:
                ss.pop(pk, None)
            pick = st.selectbox("Pick a line to change or take out", list(lines), index=None, format_func=lines.get, key=pk,
                                placeholder="Pick a line of the tree")
            if pick is not None:
                parent_txt, item_txt = pick.split(":")
                picked, parent = df[df["id"] == int(item_txt)].iloc[0], (int(parent_txt) or None)
        c1, c2, c3 = st.columns(3)
        if c1.button("Add to the tree", key=f"items-add-{sid}", icon=":material/account_tree:", width="stretch",
                     help="Add assemblies, then what goes into them, with quantities. Step by step, or paste an indented list."):
            ui.show_dialog(tree_dialog, sid, name)
        if picked is not None:
            num = picked["part_number"]
            pnum = df[df["id"] == parent].iloc[0]["part_number"] if parent else None
            if picked["level"] != "part" and c2.button(f"Add under {num}", key=f"items-addunder-{sid}", icon=":material/subdirectory_arrow_right:", width="stretch"):
                ss[f"tb{sid}_parent"] = int(picked["id"])
                ui.show_dialog(tree_dialog, sid, name)
            if c3.button("Change quantity", key=f"items-qty-{sid}", icon=":material/pin:", width="stretch"):
                ui.show_dialog(qty_dialog, parent, int(picked["id"]), sid)
            d1, d2, d3 = st.columns(3)
            if pnum and d1.button(f"Take {num} out of {pnum}", key=f"danger-items-unlink-{sid}", icon=":material/link_off:", width="stretch"):
                ui.confirm(f"Take {num} out of {pnum}?", f"{num} stays in the scope. If it goes into no other item it is at the top of the tree again, keeping the quantity it had; "
                           "you can put it under another item or delete it.", "Yes, take it out", lambda p=parent, i=int(picked["id"]): _unlink(p, i), keep_label="No, keep it")
            if d2.button(f"Edit {num}", key=f"items-edit-{sid}", icon=":material/edit:", width="stretch"):
                ui.show_dialog(edit_item_dialog, int(picked["id"]), sid)
            if d3.button(f"Delete {num}", key=f"danger-items-del-{sid}", icon=":material/delete:", width="stretch"):
                where = items.usage(int(picked["id"]))
                if where:
                    ss[f"_items_err_{sid}"] = f"{num} is still used in " + " and in ".join(where) + ". Take it out there first."
                else:
                    ui.confirm(f"Delete {num}?", "It is removed from the scope's list (what is inside it stays, at the top of the tree).", "Yes, delete it",
                               lambda i=int(picked["id"]): items.delete_item(i), keep_label="No, keep it")
        err = ss.pop(f"_items_err_{sid}", None)
        if err:
            st.error(err)


# ---------------------------------------------------------------- changing a line of the tree
def _unlink(parent: int, item: int) -> None:
    """Confirm action: take an item out of one parent."""
    try:
        res = items.unlink(parent, item)
    except ValueError:
        return                                               # somebody took it out a moment ago: it is out, as wanted
    st.session_state["_flash_ok"] = (f"{res['number']} is out of it." if res["inside_other"]
                                     else f"{res['number']} is out of it and is at the top of the tree now ({res['needed']} needed).")


@st.dialog("Change quantity")
def qty_dialog(parent: int | None, item_id: int, scope_id: int) -> None:
    ss = st.session_state
    df, links = items.items_df([scope_id]), items.links_df([scope_id])
    mine = df[df["id"] == item_id]
    if mine.empty:
        st.warning("This item was deleted.")
        return
    num = mine.iloc[0]["part_number"]
    if parent:
        cur = links[(links["item_id"] == parent) & (links["component_id"] == item_id)]
        if cur.empty:
            st.warning("It is not in that item any more.")
            return
        pnum = df[df["id"] == parent].iloc[0]["part_number"]
        value, label = int(cur.iloc[0]["qty_per"]), f"How many {num} go into ONE {pnum}"
    else:
        value, label = int(mine.iloc[0]["qty_needed"]), f"How many {num} does this scope need"
    q = st.number_input(label, min_value=1, max_value=items.MAX_QTY, step=1, value=value, key=f"qd{scope_id}_{parent}_{item_id}")
    st.caption("The totals below it are calculated again from this." if mine.iloc[0]["level"] != "part" else "Its total is calculated from this and the quantity of what it goes into.")
    if st.button("Save", type="primary", key=f"qd{scope_id}_{parent}_{item_id}_save"):
        try:
            changed = items.set_link_qty(parent, item_id, int(q)) if parent else items.set_top_qty(item_id, int(q))
        except ValueError as ex:
            st.error(str(ex))
            return
        live.release()
        ss["_flash_ok"] = "Saved." + (" Quantities now calculated from the tree: " + ", ".join(f"{n} {was} → {now}" for n, was, now in changed[:6])
                                      + (" ..." if len(changed) > 6 else "") + "." if changed else "")
        st.rerun()


# ---------------------------------------------------------------- adding to the tree
def _summary(res: dict, parent: str | None) -> str:
    """The message after an add: what is new, and which existing items got a calculated quantity."""
    n = len(res["created"])
    new = f"{n} new ({', '.join(res['created'][:6])}{', ...' if n > 6 else ''})" if n else "nothing new, the quantities were saved"
    msg = f"Saved{' under ' + parent if parent else ''}: {new}."
    if res["changed"]:
        msg += " Quantities now calculated from the tree: " + ", ".join(f"{x} {was} → {now}" for x, was, now in res["changed"][:6]) + \
               (" ..." if len(res["changed"]) > 6 else "") + "."
    return msg


def _do_add(sid: int, parent: int | None, parent_label: str | None) -> None:
    """Callback of the builder's Add button."""
    ss = st.session_state
    rk = f"tb{sid}_raw"
    rows, errors = items.parse_item_lines(ss.get(rk, ""))
    picks = {int(i): int(ss.get(f"tb{sid}_exq_{parent}_{i}", 1)) for i in ss.get(f"tb{sid}_ex_{parent}", [])}
    if errors:
        ss[f"tb{sid}_err"] = "\n\n".join(errors[:8]) + (f"\n\n... and {len(errors) - 8} more lines to fix." if len(errors) > 8 else "")
        return
    if not rows and not picks:
        ss[f"tb{sid}_err"] = "Type at least one line, or pick an item that is already in the scope."
        return
    try:
        res = items.add_under(sid, parent, ss.get(f"tb{sid}_lvl_{parent}") or "assembly", rows, picks)
    except ValueError as ex:
        ss[f"tb{sid}_err"] = str(ex)
        return
    except IntegrityError:                                  # somebody added one of these part numbers a moment ago
        ss[f"tb{sid}_err"] = "One of these part numbers was added a moment ago by someone else. Check the list and try again."
        return
    ss[rk] = ""
    ss[f"tb{sid}_ex_{parent}"] = []
    ss[f"tb{sid}_ok"] = _summary(res, parent_label)


def _do_paste(sid: int) -> None:
    """Callback of the paste tab's button."""
    ss = st.session_state
    nodes, errors = items.parse_tree(ss.get(f"tp{sid}_raw", ""))
    if errors:
        ss[f"tb{sid}_err"] = "\n\n".join(errors[:8]) + (f"\n\n... and {len(errors) - 8} more lines to fix." if len(errors) > 8 else "")
        return
    try:
        res = items.add_tree(sid, nodes)
    except ValueError as ex:
        ss[f"tb{sid}_err"] = str(ex)
        return
    except IntegrityError:
        ss[f"tb{sid}_err"] = "One of these part numbers was added a moment ago by someone else. Check the list and try again."
        return
    ss[f"tp{sid}_raw"] = ""
    ss[f"tb{sid}_ok"] = _summary(res, None)


def _builder(sid: int) -> None:
    ss = st.session_state
    df, links = items.items_df([sid]), items.links_df([sid])
    by_id = {int(r.id): r for r in df.itertuples()}
    holders = [int(x["row"].id) for x in items.tree_order(df, links) if x["first"] and RANK[x["row"].level] >= 1]
    options = [None] + holders
    pk = f"tb{sid}_parent"
    if ss.get(pk) not in options:
        ss.pop(pk, None)
    parent = st.selectbox("Add under", options, format_func=lambda i: "Top of the tree (nothing above it)" if i is None
                          else f"{by_id[i].part_number} · {LABEL[by_id[i].level]}", key=pk,
                          help="Start at the top with the assemblies. Then choose an assembly and add its sub-assemblies and parts, then a sub-assembly and add its parts.")
    plabel = by_id[parent].part_number if parent is not None else None
    top_rank = RANK[by_id[parent].level] if parent is not None else len(items.LEVELS)
    lvls = [lv for lv in reversed(items.LEVELS) if RANK[lv] < top_rank]
    st.selectbox("What are you adding?", lvls, format_func=PLURAL.get, key=f"tb{sid}_lvl_{parent}")
    if parent is not None:
        cands = df[(df["level"].map(RANK) < top_rank) & ~df["id"].isin(links[links["item_id"] == parent]["component_id"])]
        cands_ids = [int(i) for i in cands["id"]]
        if cands_ids:
            names = {int(r.id): f"{r.part_number} · {LABEL[r.level]}" for r in cands.itertuples()}
            ek = f"tb{sid}_ex_{parent}"
            ss.setdefault(ek, [])
            chosen = st.multiselect(f"Items already in this scope that go into {plabel}", cands_ids, format_func=names.get, key=ek,
                                    placeholder="Pick items you added before")
            for iid in chosen:
                qk = f"tb{sid}_exq_{parent}_{iid}"
                ss.setdefault(qk, 1)
                st.number_input(f"{names[iid].split(' · ')[0]}: quantity in ONE {plabel}", min_value=1, max_value=items.MAX_QTY, step=1, key=qk)
    st.text_area(("New ones, one per line: part number, quantity needed, description (optional)" if parent is None else
                  f"New ones, one per line: part number, quantity in ONE {plabel}, description (optional)"),
                 key=f"tb{sid}_raw", height=170, placeholder="A001, 6, Frame\nA002, 4, Gate" if parent is None else
                 ("SA001, 2, Weldment\nSA002, 1" if top_rank >= 2 else "P001, 3, Base plate\nP002, 1, Side bracket"),
                 help="Separate the three with commas, semicolons or tabs, so a list copied from Excel can be pasted as it is. A number the scope "
                      "already has is linked, not added twice.")
    st.button("Add", key=f"tb{sid}_add", type="primary", width="stretch", on_click=_do_add, args=(sid, parent, plabel))


def _paster(sid: int) -> None:
    st.caption("Paste or type the whole tree. Indent what goes into an item under it (a tab, or spaces). The quantity of a top line is what the scope "
               "needs; the quantity of an indented line is how many go into ONE of the line above.")
    st.code("A001, 6, Frame\n  SA001, 2, Weldment\n    P001, 3, Base plate\n    P002, 1, Side bracket\n  P009, 4, Loose bracket, part\nA002, 4, Gate\n  SA001, 1",
            language=None)
    st.caption("Top lines are assemblies, one step in are sub-assemblies, two steps in are parts. To say otherwise end the line with `, part`, "
               "`, sub-assembly` or `, assembly`. A part number the scope already has keeps its level and is linked, not added twice. "
               "An item that goes into several places is simply listed under each.")
    st.text_area("The tree", key=f"tp{sid}_raw", height=260, label_visibility="collapsed")
    st.button("Add the tree", key=f"tp{sid}_add", type="primary", width="stretch", on_click=_do_paste, args=(sid,))


@st.dialog("Add to the assembly tree", width="large")
def tree_dialog(scope_id: int, scope_name: str) -> None:
    ss = st.session_state
    st.caption(f"Scope {scope_name}. Each press of Add is saved at once; press Done when you have finished.")
    if ss.get(f"tb{scope_id}_err"):
        st.error(ss.pop(f"tb{scope_id}_err"))
    if ss.get(f"tb{scope_id}_ok"):
        st.success(ss.pop(f"tb{scope_id}_ok"))
    t1, t2 = st.tabs(["Step by step", "Paste a tree"])
    with t1:
        _builder(scope_id)
    with t2:
        _paster(scope_id)
    if st.button("Done", key=f"tb{scope_id}_done", width="stretch"):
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
    parents = items.parents_of(item_id)
    qty = c2.number_input("Quantity needed" + (" (calculated)" if parents else ""), min_value=1, max_value=items.MAX_QTY, step=1,
                          value=int(row["qty_needed"]), disabled=bool(parents), key=f"{k}_qty")
    if parents:
        names_up = df.set_index("id")["part_number"].to_dict()
        st.caption("Goes into " + ", ".join(f"{names_up.get(p, '?')} (× {q})" for p, q in parents.items())
                   + ". Its quantity is calculated from those: change how many are needed on the item above it.")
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
