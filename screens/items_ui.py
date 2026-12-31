"""Screens for the parts and assemblies of a scope (rules and data: items.py): the list in a scope, the add and edit dialogs,
and the "makes / uses" part of the task dialogs."""
import re

import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import db, drawings, generate, items, live, steps, util
from screens import ui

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


SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"


def _sup(n: int) -> str:
    return "".join(SUP[int(c)] for c in str(n))


def _chips(rid: int, need: int, routes: dict, prog: dict, names: dict) -> str:
    """The route of an item as chips, in order: L M F. A step with pieces counted shows the number (green once it reached what is needed)."""
    out = []
    for letter in routes.get(rid, []):
        got = prog.get(rid, {}).get(letter)
        cls = "stp" + (" done" if got is not None and got >= need else " part" if got else "")
        out.append(f'<span class="{cls}" title="{ui.e(names.get(letter, letter))}">{letter}' + (f'<i>{got}</i>' if got else "") + "</span>")
    return "".join(out)


def _tree_rows(df: pd.DataFrame, links: pd.DataFrame, routes: dict | None = None, prog: dict | None = None, names: dict | None = None) -> str:
    """The rows of the tree table: each assembly with what goes into it below, indented; progress only on the first time an item is listed."""
    number = {int(r.id): r.part_number for r in df.itertuples()}
    routes, prog, names = routes or {}, prog or {}, names or {}
    out = []
    for x in items.tree_order(df, links):
        r, d, first = x["row"], x["depth"], x["first"]
        desc = util.nn(r.description) or ""
        per = (f'<td class="per n" data-l="In one {ui.e(number.get(x["parent"], ""))}">× {int(x["qty_per"])}</td>' if x["qty_per"] else '<td class="n"></td>')
        item = (f'<td class="item" data-l="Item"><span class="ind" style="padding-left:{d * 1.4:.1f}rem">{"<span class=arr>↳</span>" if d else ""}'
                f'<b>{ui.e(r.part_number)}</b><span class="lvl">{ui.e(LABEL[r.level])}</span></span>'
                + (f'<div class="d" style="padding-left:{d * 1.4:.1f}rem">{ui.e(desc)}</div>' if desc else "")
                + (f'<div class="d" style="padding-left:{d * 1.4:.1f}rem">{ui.e(items.spec(r.material, r.thickness))}</div>' if items.spec(r.material, r.thickness) else "") + "</td>")
        chips = f'<td class="steps" data-l="Steps">{_chips(int(r.id), int(r.qty_needed), routes, prog if first else {}, names)}</td>'
        if first:
            cells = (chips + f'<td data-l="Needed" class="n">{int(r.qty_needed)}</td>'
                     f'<td data-l="Planned" class="{"ok" if int(r.planned) == int(r.qty_needed) else "warn"}">{ui.e(_plan(r))}</td>'
                     f'<td data-l="Made" class="{"ok" if int(r.made) >= int(r.qty_needed) else ""}">{ui.e(_made(r))}</td>'
                     f'<td data-l="Available" class="n {"warn" if int(r.made) - int(r.used) < 0 else ""}">'
                     f'{int(r.made) - int(r.used) if (int(r.made) or int(r.used)) else ""}</td>')
        else:
            cells = chips + '<td class="n"></td><td></td><td></td><td class="n"></td>'
        out.append(f'<tr class="{"top" if d == 0 else ""}{" rep" if not first else ""}" style="--d:{d}">{item}{per}{cells}</tr>')
    return "".join(out)


def _totals_html(df: pd.DataFrame) -> str:
    """The line under the tree: what the whole scope needs, added up from the tree."""
    parts, subs, asm = (df[df["level"] == lv] for lv in ("part", "subassembly", "assembly"))
    bits = [f"<b>{int(parts['qty_needed'].sum())}</b> pieces of parts ({len(parts)} part number{'' if len(parts) == 1 else 's'})"]
    if len(subs):
        bits.append(f"<b>{int(subs['qty_needed'].sum())}</b> sub-assemblies ({len(subs)} kind{'' if len(subs) == 1 else 's'})")
    if len(asm):
        bits.append(f"<b>{int(asm['qty_needed'].sum())}</b> assemblies ({len(asm)} kind{'' if len(asm) == 1 else 's'})")
    return '<div class="tri-total">This scope needs in total: ' + " · ".join(bits) + "</div>"


def _open(sid: int, editing: bool) -> None:
    """Callback: open the list of this scope, in editing mode (the tree: quantities, new items, deletions) or not."""
    ss = st.session_state
    ss[f"topen{sid}"] = True
    ss[f"tedit{sid}"] = editing
    ss[f"tsteps{sid}"] = False
    _forget_drafts(sid)


def _open_steps(sid: int) -> None:
    """Callback: the steps editor (the letters of every item, with Save changes and Discard changes)."""
    ss = st.session_state
    ss[f"topen{sid}"] = True
    ss[f"tedit{sid}"] = False
    ss[f"tsteps{sid}"] = True
    _forget_drafts(sid)


def _leave_steps(sid: int) -> None:
    """Back to the table after Save changes or Discard changes (the editor, a fragment, reruns the whole page on its next run)."""
    ss = st.session_state
    _forget_drafts(sid)
    ss[f"tsteps{sid}"] = False
    ss[f"tedit{sid}"] = False
    ss[f"_leave{sid}"] = True


def _forget_drafts(sid: int) -> None:
    """Drop the step clicks that were not saved, the ticked items and the letters of the 'same steps for several' bar."""
    ss = st.session_state
    for k in [k for k in ss if isinstance(k, str) and (k.startswith(f"sel{sid}_") or k in (f"sd{sid}", f"bd{sid}"))]:
        del ss[k]


def _start_add(sid: int, parent: int | None, at: int | None, label: str | None, level: str) -> None:
    """Callback of a plus button: the form to add an item appears under `parent` (None = the top of the tree)."""
    ss = st.session_state
    ss[f"ia{sid}"] = {"parent": parent, "at": at, "label": label, "default": level}
    ss[f"ial{sid}"] = level
    ss[f"ian{sid}"], ss[f"iad{sid}"], ss[f"iaq{sid}"] = "", "", 1
    _open(sid, True)


def _cancel_add(sid: int) -> None:
    st.session_state.pop(f"ia{sid}", None)


def _submit_add(sid: int) -> None:
    """Callback of the inline form: add ONE item under the parent, and keep the form for the next one."""
    ss = st.session_state
    ia = ss.get(f"ia{sid}")
    if not ia:
        return
    err = f"_items_err_{sid}"
    number, desc = (ss.get(f"ian{sid}") or "").strip(), " ".join((ss.get(f"iad{sid}") or "").split())
    if not number:
        ss[err] = "Type a part number."
        return
    if any(c in number for c in ",;\t\n"):
        ss[err] = "A part number cannot contain commas or semicolons."
        return
    try:
        qty = int(ss.get(f"iaq{sid}") or 0)
    except (TypeError, ValueError):
        qty = 0
    level = ss.get(f"ial{sid}") or ia["default"]
    try:
        rows, errors = items.parse_item_lines(f"{number}\t{qty}\t{desc}")
        if errors:
            ss[err] = errors[0]
            return
        res = items.add_under(sid, ia["parent"], level, rows)
    except ValueError as ex:
        ss[err] = str(ex)
        return
    except IntegrityError:
        ss[err] = "That part number was added a moment ago by someone else. Check the list and try again."
        return
    ss[f"ian{sid}"], ss[f"iad{sid}"], ss[f"iaq{sid}"] = "", "", 1
    ss[f"_items_ok_{sid}"] = _summary(res, ia["label"])
    _open(sid, True)


def _set_qty(sid: int, parent: int | None, item: int, key: str) -> None:
    """Callback of a quantity box in the tree: how many go into ONE of the parent, or (at the top) how many the scope needs."""
    ss = st.session_state
    try:
        q = int(ss[key])
        changed = items.set_link_qty(parent, item, q) if parent else items.set_top_qty(item, q)
    except (TypeError, ValueError) as ex:
        ss[f"_items_err_{sid}"] = str(ex) if isinstance(ex, ValueError) and str(ex) else "Type a whole number, 1 or more."
        return
    ss[f"_items_ok_{sid}"] = "Saved." + (" Quantities now calculated from the tree: " + ", ".join(f"{n} {was} → {now}" for n, was, now in changed[:6])
                                         + (" ..." if len(changed) > 6 else "") + "." if changed else "")


def _toggle_step(sid: int, item_id: int, letter: str, saved: list[str]) -> None:
    """A click on a step letter of an item in the tree: the letter joins the end of its draft route, or leaves it. Nothing is written until Save changes."""
    d = st.session_state.setdefault(f"sd{sid}", {})
    cur = list(d.get(item_id, saved))
    cur = [x for x in cur if x != letter] if letter in cur else cur + [letter]
    if cur == list(saved):
        d.pop(item_id, None)                                # back to what is saved: not a change any more
    else:
        d[item_id] = cur


def _toggle_bulk(sid: int, letter: str) -> None:
    cur = list(st.session_state.get(f"bd{sid}", []))
    st.session_state[f"bd{sid}"] = [x for x in cur if x != letter] if letter in cur else cur + [letter]


def _tick(sid: int, ids: list[int], value: bool) -> None:
    for i in ids:
        st.session_state[f"sel{sid}_{i}"] = value


def _apply_bulk(sid: int, info: dict[int, tuple[list[str], bool]]) -> None:
    """Callback: the letters clicked in the 'same steps for several items' bar go into the draft of every ticked item (a locked item is skipped)."""
    ss = st.session_state
    ticked = [i for i in info if ss.get(f"sel{sid}_{i}")]
    if not ticked:
        ss[f"_items_err_{sid}"] = "Tick the items first: the box beside Steps on each line."
        return
    bulk = list(ss.get(f"bd{sid}", []))
    d = ss.setdefault(f"sd{sid}", {})
    done = skipped = 0
    for i in ticked:
        saved, lock = info[i]
        if lock:
            skipped += 1
            continue
        if bulk == list(saved):
            d.pop(i, None)
        else:
            d[i] = list(bulk)
        done += 1
        ss[f"sel{sid}_{i}"] = False
    what = steps.route_text(bulk) if bulk else "no steps"
    ss[f"_items_ok_{sid}"] = (f"{what} put on {done} item{'s' if done != 1 else ''}. Press Save changes to keep it." if done else "") + \
        (f" {skipped} left as they were: pieces are counted through their steps." if skipped else "")
    if not done:
        ss.pop(f"_items_ok_{sid}")
        ss[f"_items_err_{sid}"] = "Those items have pieces counted through their steps, so their routes cannot change."


def _set_material(sid: int, ids: list[int]) -> None:
    """Callback: the material note typed in the bar goes on every ticked item at once (not part of the step draft)."""
    ss = st.session_state
    ticked = [i for i in ids if ss.get(f"sel{sid}_{i}")]
    if not ticked:
        ss[f"_items_err_{sid}"] = "Tick the items first: the box beside Steps on each line."
        return
    try:
        n = items.set_material(ticked, ss.get(f"bmat{sid}"), ss.get(f"bthk{sid}"))
    except ValueError as e:
        ss[f"_items_err_{sid}"] = str(e)
        return
    none = not (ss.get(f"bmat{sid}") or "").strip() and not (ss.get(f"bthk{sid}") or "").strip()
    ss[f"_items_ok_{sid}"] = "Material and thickness " + ("cleared on" if none else "put on") + f" {n} item{'s' if n != 1 else ''}. This one is saved at once."
    for i in ticked:
        ss[f"sel{sid}_{i}"] = False


def _do_generate(sid: int) -> None:
    """Callback of the Create button in Generate tasks: makes the tasks the person has just looked at, all or none."""
    ss = st.session_state
    try:
        ids = generate.create(sid, ss.get(f"gen{sid}_plan"))
    except ValueError as ex:
        ss[f"gen{sid}_err"] = str(ex)
        return
    ss[f"gen{sid}_done"] = len(ids)
    live.hold(600)                                            # the result is shown in the dialog


def _do_stations(sid: int) -> None:
    """Callback of the station button in Generate tasks: the open tasks of the scope with a step and no station get one."""
    ss = st.session_state
    ss[f"gen{sid}_done_st"] = (generate.assign_stations(sid), generate.assign_operators(sid))
    live.hold(600)


def _save_changes(sid: int) -> None:
    """Callback of Save changes: the step clicks of this visit go into the database together (all or none), then the editor closes."""
    ss = st.session_state
    d = dict(ss.get(f"sd{sid}", {}))
    try:
        n = steps.set_routes(d, (ss.get("user") or {}).get("id")) if d else 0
    except ValueError as e:
        ss[f"_items_err_{sid}"] = f"Nothing was saved. {e}"
        return
    _leave_steps(sid)
    ss[f"_items_ok_{sid}"] = f"Saved the steps of {n} item{'s' if n != 1 else ''}." if n else "Saved."


def _discard_changes(sid: int) -> None:
    _leave_steps(sid)
    st.session_state[f"_items_ok_{sid}"] = "Step changes discarded."


def _ticked(sid: int) -> list[int]:
    """The items whose tick box is ticked in this scope's tree (an item listed in two places counts once)."""
    ss = st.session_state
    rx = re.compile(rf"^dsel{sid}_\d+_(\d+)(?:_o\d+)?$")
    return sorted({int(m[1]) for k, v in ss.items() if isinstance(k, str) and v and (m := rx.match(k))})


def _tick_all(sid: int, on: bool) -> None:
    """Callback of Tick all / Untick all."""
    for k in st.session_state.get(f"_dkeys{sid}", []):
        st.session_state[k] = on


def _delete_many(sid: int, ids: list[int], erase: bool = False) -> None:
    """Confirm action: delete the items together (all or none), with their counted history when an administrator accepted that. What was refused is told in the
    message above the tree."""
    ss = st.session_state
    try:
        gone = items.delete_items(ids, erase_history=erase, by=(ss.get("user") or {}).get("id"))
    except ValueError as ex:
        ss[f"_items_err_{sid}"] = str(ex)
        return
    ss[f"_items_ok_{sid}"] = f"Deleted {', '.join(gone[:8])}{' ...' if len(gone) > 8 else ''}." if len(gone) != 1 else f"Deleted {gone[0]}."


def _delete_bar(sid: int) -> None:
    """Above the tree: tick all / untick all, and Delete ticked (n), which asks first."""
    n = len(_ticked(sid))
    with st.container(key=f"tselbar-{sid}"):
        a, b, c = st.columns([1, 1, 1.6], vertical_alignment="center")
        a.button("Tick all", key=f"dtick{sid}", icon=":material/check_box:", on_click=_tick_all, args=(sid, True), width="stretch")
        b.button("Untick all", key=f"duntick{sid}", icon=":material/check_box_outline_blank:", on_click=_tick_all, args=(sid, False), width="stretch")
        if c.button(f"Delete ticked ({n})", key=f"ddel{sid}", icon=":material/delete:", disabled=not n, width="stretch",
                    help="Tick the boxes beside the items to delete, then press this. It asks first."):
            _ask_delete(sid, _ticked(sid), show=True)


def _ask_delete(sid: int, ids: list[int], show: bool = False) -> None:
    """Delete these items after asking. Nothing stands in the way: one question. Pieces counted or tasks that make or use them: an administrator is asked whether to
    erase that history too (it says how much); anybody else is told why not. A recipe of an item that is not being deleted always stops it (tick that item too)."""
    ss = st.session_state
    ids = [int(i) for i in ids]
    why = items.delete_blockers(ids)
    names = db.df("SELECT part_number FROM scope_items WHERE id = ANY(:i) ORDER BY part_number", i=ids)["part_number"].tolist()
    shown = ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")
    n = len(ids)
    keep = "No, keep them" if n != 1 else "No, keep it"
    if not why:
        ui.confirm(f"Delete {n} item{'s' if n != 1 else ''}?",
                   f"{shown}. {'They are' if n != 1 else 'It is'} removed from the scope's list, together (all or none). What is inside a deleted item and is not ticked stays, at the top of the tree.",
                   f"Yes, delete {'them' if n != 1 else 'it'}", lambda i=ids, s=sid: _delete_many(s, i), keep_label=keep)
        return
    hard = items.delete_blockers(ids, erase_history=True)
    admin = (ss.get("user") or {}).get("role") == "admin"
    if hard or not admin:
        msg = items.blocked_message(why)
        if not hard:
            msg += " An administrator can delete them together with their history."
        if show:
            st.error(msg)                                              # (the top button: this run's messages above the tree were drawn already)
        else:
            ss[f"_items_err_{sid}"] = msg                              # (a row's menu: the messages under the rows are drawn after it)
        return
    h = items.history_summary(ids)
    bits = [f"{h['counts']} counted entr{'ies' if h['counts'] != 1 else 'y'} (made, used or scrapped)"] if h["counts"] else []
    if h["task_lines"]:
        bits.append(f"{h['task_lines']} line{'s' if h['task_lines'] != 1 else ''} of tasks that make or use {'them' if n != 1 else 'it'}")
    if h["labels"]:
        bits.append(f"the links of {h['labels']} label{'s' if h['labels'] != 1 else ''} to {'them' if n != 1 else 'it'}")
    ui.confirm(f"Delete {n} item{'s' if n != 1 else ''} and erase {'their' if n != 1 else 'its'} history?",
               f"{shown}.\n\n" + "; ".join(why) + f".\n\nDeleting {'them' if n != 1 else 'it'} erases {', '.join(bits) or 'their history'}. The counted pieces disappear from the made-parts lists, "
               "nothing is put back into stock, and it cannot be undone. The printed labels stay in Labels made. It is written in the audit log.",
               "Yes, erase the history and delete", lambda i=ids, s=sid: _delete_many(s, i, True), keep_label=keep, type_to_confirm="erase")


def _row(sid: int, x: dict, number: dict[int, str], occ: int = 0, route: list[str] | None = None) -> None:
    """One line of the interactive tree: the item, its quantity boxes, a plus button (add inside it) and a menu (edit, take out, delete)."""
    r, d, par, first = x["row"], x["depth"], x["parent"], x["first"]
    rid = int(r.id)
    sfx = f"_o{occ}" if occ else ""                         # an item that goes into two places is listed twice under the same parent: its widgets need their own keys
    desc = util.nn(r.description) or ""
    with st.container(key=f"trow-{sid}-{par or 0}-{rid}{sfx}"):
        c = st.columns([6, 2, 2, 2.4], vertical_alignment="center")
        with c[0], st.container(key=f"tsel-{sid}-{par or 0}-{rid}{sfx}"):               # a tick box, then the item
            tick = f"dsel{sid}_{par or 0}_{rid}{sfx}"
            st.session_state.setdefault(f"_dkeys{sid}", []).append(tick)
            cc = st.columns([1, 12], vertical_alignment="center")
            cc[0].checkbox(f"Tick {r.part_number} to delete it with others", key=tick, label_visibility="collapsed")
            cc[1].html(f'<div class="tri" style="padding-left:{d * 1.1:.1f}rem">{"<span class=arr>↳</span>" if d else ""}<b>{ui.e(r.part_number)}</b>'
                       f'<span class="lvl">{ui.e(LABEL[r.level])}</span>' + (f'<span class="rt" title="Steps: Edit steps changes them">{ui.e(steps.route_text(route))}</span>' if route else "")
                       + (f'<div class="d">{ui.e(desc)}</div>' if desc else "") + (f'<div class="d">{ui.e(items.spec(r.material, r.thickness))}</div>' if items.spec(r.material, r.thickness) else "") + "</div>")
        if par:
            per = int(x["qty_per"])
            k = f"q{sid}_{par}_{rid}_{per}{sfx}"                 # the value is part of the key: a change from elsewhere shows up as a fresh box
            c[1].number_input(f"How many {r.part_number} go into ONE {number.get(par, '')}", min_value=1, max_value=items.MAX_QTY, step=1, value=per, key=k,
                              label_visibility="collapsed", on_change=_set_qty, args=(sid, par, rid, k))
            if first:                                       # (st.html needs something to show: a repeated listing has no total of its own)
                c[2].html(f'<div class="tri-n">{int(r.qty_needed)}</div>')
        else:
            need = int(r.qty_needed)
            k = f"q{sid}_0_{rid}_{need}{sfx}"
            c[2].number_input(f"How many {r.part_number} the scope needs", min_value=1, max_value=items.MAX_QTY, step=1, value=need, key=k,
                              label_visibility="collapsed", on_change=_set_qty, args=(sid, None, rid, k))
        b1, b2 = c[3].columns(2, vertical_alignment="center")
        if RANK[r.level] >= 1:
            sub = "part" if RANK[r.level] == 1 else "subassembly"
            b1.button("", icon=":material/add:", key=f"ip{sid}_{par or 0}_{rid}{sfx}", help=f"Add a {'part' if sub == 'part' else 'sub-assembly or part'} inside {r.part_number}",
                      on_click=_start_add, args=(sid, rid, par, r.part_number, sub), width="stretch")
        with b2.popover("", icon=":material/more_vert:", key=f"ipop{sid}_{par or 0}_{rid}{sfx}", width="stretch"):
            if st.button("Edit", key=f"ie{sid}_{par or 0}_{rid}{sfx}", icon=":material/edit:", width="stretch"):
                ui.show_dialog(edit_item_dialog, rid, sid)
            if par and st.button(f"Take out of {number.get(par, '')}", key=f"danger-iu{sid}_{par}_{rid}{sfx}", icon=":material/link_off:", width="stretch"):
                ui.confirm(f"Take {r.part_number} out of {number.get(par, '')}?",
                           f"{r.part_number} stays in the scope. If it goes into no other item it is at the top of the tree again, keeping the quantity it had; "
                           "you can put it under another item or delete it.", "Yes, take it out", lambda p=par, i=rid: _unlink(p, i), keep_label="No, keep it")
            if st.button("Delete", key=f"danger-id{sid}_{par or 0}_{rid}{sfx}", icon=":material/delete:", width="stretch"):
                _ask_delete(sid, [rid])


def _add_form(sid: int, depth: int, by_id: dict) -> None:
    """The form that appears inside the tree, under the item the plus button belongs to (or at the bottom for a new assembly)."""
    ia = st.session_state[f"ia{sid}"]
    parent = ia["parent"]
    p = by_id.get(parent) if parent is not None else None
    if parent is not None and p is None:
        _cancel_add(sid)                                    # the item was deleted meanwhile
        return
    pl = ia["label"]
    with st.container(key=f"iaform-{sid}"):
        sp, body = st.columns([max(depth, 0) * .5 + .05, 12])
        with body:
            if p is not None and RANK[p.level] == 2:                         # inside an assembly: a sub-assembly or a part
                st.segmented_control("What goes in", ["subassembly", "part"], format_func=lambda lv: LABEL[lv], key=f"ial{sid}", label_visibility="collapsed")
            else:
                st.caption("New assembly" if p is None else f"New part inside {pl}")
            with st.form(f"iaf{sid}", border=True):
                c = st.columns([3, 4, 2.4, 2])
                c[0].text_input("Part number", key=f"ian{sid}", placeholder="A001" if p is None else "P001")
                c[1].text_input("Description (optional)", key=f"iad{sid}", placeholder="Frame" if p is None else "Base plate")
                c[2].number_input("How many needed" if p is None else f"How many in ONE {pl}", min_value=1, max_value=items.MAX_QTY, step=1, key=f"iaq{sid}")
                c[3].form_submit_button("Add", type="primary", width="stretch", on_click=_submit_add, args=(sid,))
            st.button("Close", key=f"iacl{sid}", icon=":material/close:", on_click=_cancel_add, args=(sid,))


# Warns before the page is closed, reloaded or left by a link of the app while step clicks are unsaved (a row with an unsaved change carries '_dirty' in its class).
_GUARD = """<script>(function () {
  if (window.__merpStepsGuard) return;
  window.__merpStepsGuard = true;
  const dirty = () => !!document.querySelector('[class*="st-key-sname-"][class*="_dirty"]');
  window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });
  document.addEventListener('click', (e) => {
    const a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (!a || a.target === '_blank' || !dirty()) return;
    const h = (a.getAttribute('href') || '').trim();
    if (h.startsWith('#') || h.startsWith('mailto:') || h.startsWith('javascript:')) return;      // (the link of the first page has an empty href: it still leaves)
    if (!window.confirm('You have step changes that are not saved. Leave without saving?')) { e.preventDefault(); e.stopPropagation(); }
  }, true);
})();</script>"""


@st.fragment
def _steps_editor(sid: int, rows: list[dict], routes: dict, lock: set, letters: pd.DataFrame, ids: list[int], levels: dict[int, str],
                  mats: tuple[list[str], list[str]] = ([], [])) -> None:
    """The steps of a scope's items: the tree with the step letters under every item. A fragment: a click, a tick, a bar button, Apply, all rerun only
    this, from the draft in the session, with no database read, so nothing fades. Nothing is written until Save changes."""
    ss = st.session_state
    if ss.pop(f"_leave{sid}", False):
        st.rerun()                                          # Save changes / Discard changes: back to the whole page
    st.html(_GUARD, unsafe_allow_javascript=True)
    for kind, show in (("err", st.error), ("ok", st.success)):
        msg = ss.pop(f"_items_{kind}_{sid}", None)
        if msg:
            show(msg)
    draft = ss.get(f"sd{sid}", {})
    top = st.columns([1.3, 1.3, 2.4])
    top[0].button("Save changes", key=f"items-save-{sid}", icon=":material/check:", type="primary", on_click=_save_changes, args=(sid,), width="stretch",
                  help="Save the steps you clicked and go back to the table.")
    top[1].button("Discard changes", key=f"items-discard-{sid}", icon=":material/undo:", on_click=_discard_changes, args=(sid,), width="stretch",
                  help="Forget the steps you clicked since you opened this and go back to the table.")
    st.caption("Nothing is saved until you press Save changes, and clicking here never waits for the database. Leaving the page with unsaved changes asks first.")
    info = {i: (list(routes.get(i, [])), i in lock) for i in ids}
    with st.container(key=f"bulk-{sid}", border=True):
        st.markdown("**Same steps for several items**")
        st.caption("1. Tick the box beside each item, or tick all of a level. 2. Click the letters in the order of the work. 3. Press Apply.")
        a, b, c, d = st.columns(4)
        for col, (lv, label) in zip((a, b, c), (("part", "All parts"), ("subassembly", "All sub-assemblies"), ("assembly", "All assemblies"))):
            col.button(label, key=f"btick_{lv}_{sid}", icon=":material/check_box:", width="stretch", on_click=_tick, args=(sid, [i for i in ids if levels[i] == lv], True))
        d.button("Untick all", key=f"buntick{sid}", icon=":material/check_box_outline_blank:", width="stretch", on_click=_tick, args=(sid, list(ids), False))
        bulk = ss.get(f"bd{sid}", [])
        st.caption("These steps, in this order: " + (steps.route_text(bulk) if bulk else "none (Apply then clears the steps of the ticked items)"))
        with st.container(key=f"tstep-bulk{sid}"):
            cols = st.columns([1.2] + [1] * len(letters), vertical_alignment="center")
            cols[0].html('<div class="tri-steps">Steps</div>')
            for col, s_ in zip(cols[1:], letters.itertuples()):
                on = s_.letter in bulk
                col.button(f"{s_.letter}{_sup(bulk.index(s_.letter) + 1)}" if on else s_.letter, key=f"bst{sid}_{s_.letter}", width="stretch", type="primary" if on else "secondary",
                           on_click=_toggle_bulk, args=(sid, s_.letter), help=f"{s_.name}: " + ("click to take it out." if on else "click to add it as the next step."))
        st.button("Apply to the ticked items", key=f"bapply{sid}", icon=":material/done_all:", type="primary", on_click=_apply_bulk, args=(sid, info),
                  help="Puts these steps in the draft of every ticked item. Nothing is saved until you press Save changes.")
        m1, m2, m3 = st.columns([2, 1, 1.2], vertical_alignment="bottom")
        m1.selectbox("Material of the ticked items", mats[0], index=None, accept_new_options=True, key=f"bmat{sid}", placeholder="Choose or type a new one",
                     help="What the ticked items are cut from. Parts of the same material and thickness share a cutting task when the tasks are generated. Empty clears it.")
        m2.selectbox("Thickness", mats[1], index=None, accept_new_options=True, key=f"bthk{sid}", placeholder='3/4"')
        m3.button("Set material", key=f"bmatset{sid}", icon=":material/layers:", width="stretch", on_click=_set_material, args=(sid, ids),
                  help="Saved at once, it is not part of the steps you have not saved yet.")
    for x in rows:
        r, depth, par = x["row"], x["depth"], x["parent"]
        rid = int(r.id)
        meta = (f"× {int(x['qty_per'])} in one · " if par else "") + f"{int(r.qty_needed)} needed"
        name = (f'<div class="tri" style="padding-left:{depth * 1.1:.1f}rem">{"<span class=arr>↳</span>" if depth else ""}<b>{ui.e(r.part_number)}</b>'
                f'<span class="lvl">{ui.e(LABEL[r.level])}</span><span class="tri-meta">{ui.e(meta)}</span></div>')
        if not x["first"]:                                  # a second place of the same item: its steps are set where it is listed first
            st.html(name.replace("</div>", ' <span class="tri-meta">· steps are set where it is listed first</span></div>'))
            continue
        saved = routes.get(rid, [])
        route = draft.get(rid, saved)
        locked = rid in lock
        with st.container(key=f"sname-{sid}-{par or 0}-{rid}" + ("_dirty" if rid in draft else "")):
            c = st.columns([1, 12], vertical_alignment="center")
            c[0].checkbox(f"Tick {r.part_number}", key=f"sel{sid}_{rid}", label_visibility="collapsed")
            c[1].html(name)
            cols = st.columns([1] + [1] * len(letters), vertical_alignment="center")
            for col, s_ in zip(cols[1:], letters.itertuples()):
                on = s_.letter in route
                col.button(f"{s_.letter}{_sup(route.index(s_.letter) + 1)}" if on else s_.letter, key=f"st{sid}_{par or 0}_{rid}_{s_.letter}", width="stretch", disabled=locked,
                           type="primary" if on else "secondary", on_click=_toggle_step, args=(sid, rid, s_.letter, saved),
                           help=("Pieces are counted through its steps, so its route cannot change. Take those counts back first." if locked else
                                 f"{s_.name}: " + (f"step {route.index(s_.letter) + 1} of {len(route)}. Click to take it out." if on else "click to add it as the next step.")))


def _edit_tree(sid: int, df: pd.DataFrame, links: pd.DataFrame) -> None:
    """The scope's tree with its controls: plus buttons to add inside an item, quantity boxes, a menu per item, and the totals."""
    ss = st.session_state
    number = {int(r.id): r.part_number for r in df.itertuples()}
    by_id = {int(r.id): r for r in df.itertuples()}
    def messages() -> None:
        for kind, show in (("err", st.error), ("ok", st.success)):
            msg = ss.pop(f"_items_{kind}_{sid}", None)
            if msg:
                show(msg)
    messages()                                              # what a button callback set before this run
    ia = ss.get(f"ia{sid}")
    rows = items.tree_order(df, links)
    routes = steps.routes(df["id"]) if not df.empty else {}
    ss[f"_dkeys{sid}"] = []                                  # (the tick boxes of this run: Tick all / Untick all set them)
    if rows:
        _delete_bar(sid)
        with st.container(key=f"trow-head-{sid}"):                 # a row container too: the headings stay on one line on a phone
            for col, t in zip(st.columns([6, 2, 2, 2.4]), ("Item", "In one", "Needed", "")):
                col.html(f'<div class="tri-h" style="padding-left:{1.95 if t == "Item" else 0}rem">{t}</div>')
    pending = None                                          # depth of the item the open form belongs to: the form goes after everything inside it
    seen: dict[tuple, int] = {}
    for x in rows:
        if ia and pending is not None and x["depth"] <= pending:
            _add_form(sid, pending + 1, by_id)
            pending = None
        k2 = (x["parent"], int(x["row"].id))
        _row(sid, x, number, seen.get(k2, 0), routes.get(int(x["row"].id)))
        seen[k2] = seen.get(k2, 0) + 1
        if ia and pending is None and ia["parent"] is not None and ia["parent"] == int(x["row"].id) and x["first"]:
            pending = x["depth"]                            # (one form only: under the first place the item is listed)
    messages()                                              # what a button of a row set during this run (a refused delete)
    if ia and ia["parent"] is not None and pending is not None:
        _add_form(sid, pending + 1, by_id)
    if ia and ia["parent"] is None:
        _add_form(sid, 0, by_id)
    elif not ia:
        st.button("Add assembly", key=f"iaa{sid}", icon=":material/add:", on_click=_start_add, args=(sid, None, None, None, "assembly"),
                  help="Add an assembly the scope needs. Then use the plus button on it to add its sub-assemblies and parts.")
    if rows:
        st.html(_totals_html(df))


def items_section(sc: dict, df: pd.DataFrame, links: pd.DataFrame) -> None:
    """A scope's assembly tree. Closed when the page opens (open at once for a scope with nothing in it); a table with the progress, or, after
    Edit tree, the tree itself with plus buttons and quantity boxes to build and change it from top to bottom, or, after Edit steps, the tree with
    the step letters of every item (saved only by Save changes)."""
    sid = int(sc["id"])
    ss = st.session_state
    name = ui.scope_name(sc["number"], sc["title"])
    stepping = bool(ss.get(f"tsteps{sid}")) and not df.empty
    editing = (df.empty or bool(ss.get(f"tedit{sid}"))) and not stepping
    opened = df.empty or bool(ss.get(f"topen{sid}"))
    routes = steps.routes(df["id"]) if not df.empty else {}
    prog = items.step_progress(df["id"]) if routes and not stepping else {}
    names = steps.names() if routes and not stepping else {}
    mode = 2 if stepping else int(editing)
    paste_help = "Add many at once: type or paste lines, or a whole indented tree copied from Excel."

    def buttons(where: str) -> None:                        # the same buttons at the top of the list and under it
        if stepping:
            return
        cols = st.columns([1.3, 1.3, 1.3, 1.3, 1.3])
        slot = iter(cols)
        if editing:
            next(slot).button("Done editing", key=f"items-done-{where}{sid}", icon=":material/check:", type="primary", on_click=_open, args=(sid, False), width="stretch")
        else:
            next(slot).button("Edit tree", key=f"items-edit-tree-{where}{sid}", icon=":material/edit:", on_click=_open, args=(sid, True), width="stretch",
                              help="Add and change assemblies, sub-assemblies and parts right in the tree.")
            next(slot).button("Edit steps", key=f"items-edit-steps-{where}{sid}", icon=":material/format_list_numbered:", on_click=_open_steps, args=(sid,), width="stretch",
                              help="Choose the steps (J, L, M ...) every part, sub-assembly and assembly goes through. Nothing is saved until Save changes.")
        if next(slot).button("Paste a list", key=f"items-add-{where}{sid}", icon=":material/content_paste:", width="stretch", help=paste_help):
            ui.show_dialog(tree_dialog, sid, name)
        if next(slot).button("Read drawings", key=f"items-dw-{where}{sid}", icon=":material/picture_as_pdf:", width="stretch",
                             help="Add the assembly and part drawings (PDF): the app builds the tree, the materials, the quantities and the steps from them."):
            ui.show_dialog(drawings_dialog, sid, name)
        if next(slot).button("Generate tasks", key=f"items-gen-{where}{sid}", icon=":material/auto_awesome:", width="stretch",
                             help="Make the tasks of the departments from this list: what each step has to make, in order."):
            ui.show_dialog(generate_dialog, sid, name)

    with st.expander(f"Parts and assemblies ({len(df)})", expanded=opened, icon=":material/category:", key=f"items-exp-{sid}-{mode}-{int(opened)}"):
        if stepping:
            letters = steps.steps_df()
            if letters.empty:
                st.warning("There are no active steps. Add them in Setups > Steps.")
            else:
                rows = items.tree_order(df, links)
                _steps_editor(sid, rows, routes, steps.locked(df["id"]), letters, [int(i) for i in df["id"]], {int(r.id): r.level for r in df.itertuples()},
                              generate.options())
            return
        if not df.empty:                                       # the buttons are at the top of the list too (and again at the bottom, after a long list)
            buttons("top-")
        if df.empty and not ss.get(f"ia{sid}"):
            st.caption("Nothing here yet. The quickest start is Read drawings: add the assembly and part drawings (PDF) and the app builds the tree, the materials, "
                       "the quantities and the steps. Or start by hand with the assemblies and how many of each this scope needs, then use the plus button on an assembly "
                       "to add its sub-assemblies and parts, and on a sub-assembly to add its parts. The totals are worked out for you.")
        if editing:
            _edit_tree(sid, df, links)
        else:
            for kind, show in (("err", st.error), ("ok", st.success)):
                msg = ss.pop(f"_items_{kind}_{sid}", None)
                if msg:
                    show(msg)
            st.html('<div class="itbl"><table><thead><tr><th>Item</th><th class="n">In one</th><th>Steps</th><th class="n">Needed</th><th>Planned</th><th>Made</th>'
                    f'<th class="n">Available</th></tr></thead><tbody>{_tree_rows(df, links, routes, prog, names)}</tbody></table></div>')
            st.html(_totals_html(df))
        if df.empty:                                           # (a scope with nothing in it: start from the drawings, or paste a list)
            a, b, _ = st.columns([1.3, 1.3, 2.6])
            if a.button("Read drawings", key=f"items-dw-empty{sid}", icon=":material/picture_as_pdf:", type="primary", width="stretch",
                        help="Add the assembly and part drawings (PDF): the app builds the tree, the materials, the quantities and the steps from them."):
                ui.show_dialog(drawings_dialog, sid, name)
            if b.button("Paste a list", key=f"items-add-{sid}", icon=":material/content_paste:", width="stretch", help=paste_help):
                ui.show_dialog(tree_dialog, sid, name)
        else:
            buttons("")


# ---------------------------------------------------------------- changing a line of the tree
def _unlink(parent: int, item: int) -> None:
    """Confirm action: take an item out of one parent."""
    try:
        res = items.unlink(parent, item)
    except ValueError:
        return                                               # somebody took it out a moment ago: it is out, as wanted
    st.session_state["_flash_ok"] = (f"{res['number']} is out of it." if res["inside_other"]
                                     else f"{res['number']} is out of it and is at the top of the tree now ({res['needed']} needed).")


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


def _do_drawings(sid: int) -> None:
    """Callback of the Apply button in Read drawings: the tree of the assembly drawings is built (when asked), the material and thickness of the sheets go on the
    parts, the routes are set (and parts in no assembly are added when asked)."""
    ss = st.session_state
    k = f"dw{sid}"
    plan = ss.get(f"{k}_plan") or {}
    try:
        res = drawings.apply(sid, ss.get(f"{k}_rows", []), bool(ss.get(f"{k}_add")), bool(ss.get(f"{k}_route", True)),
                             plan.get("tree") if ss.get(f"{k}_tree", True) else None)
    except ValueError as ex:
        ss[f"{k}_err"] = str(ex)
        return
    ss[f"{k}_done"] = res
    ss[f"topen{sid}"] = True                                  # (the list was open because it was empty: it stays open now that it has the tree)
    live.hold(600)                                            # the result is shown in the dialog


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


@st.dialog("Read drawings", width="large")
def drawings_dialog(scope_id: int, scope_name: str) -> None:
    """The drawings (PDF) of a scope in, the tree, the material, thickness, quantity and steps of every item out: a preview, then Apply."""
    ss = st.session_state
    k = f"dw{scope_id}"
    done = ss.get(f"{k}_done")
    if done is not None:
        t = done["tree"]
        bits = []
        if sum(t.values()):
            bits.append("the tree was built: " + ", ".join(x for x in (_plural(t["assembly"], "assembly", "assemblies") if t["assembly"] else "",
                                                                      _plural(t["subassembly"], "sub-assembly", "sub-assemblies") if t["subassembly"] else "",
                                                                      _plural(t["part"], "part", "parts") if t["part"] else "") if x))
        bits.append(f"material and thickness put on {_plural(done['set'], 'part', 'parts')}")
        if done["added"]:
            bits.append(f"{_plural(done['added'], 'part', 'parts')} in no assembly added")
        if done["routes"]:
            bits.append(f"a route (cutting, then rolling or press brake) set on {done['routes']} part{'s' if done['routes'] != 1 else ''}")
        if done["asm_routes"]:
            bits.append(f"fitting ({steps.role_letter('assembly') or 'the Assembly step'}) set as the route of {_plural(done['asm_routes'], 'assembly or sub-assembly', 'assemblies and sub-assemblies')}")
        if done["route_locked"]:
            bits.append(f"{done['route_locked']} kept their route because pieces are already counted on it")
        if done["same"]:
            bits.append(f"{done['same']} already had them")
        if done["skipped"] and not done["added"] and not sum(t.values()):
            bits.append(f"{done['skipped']} not in this scope, left out")
        st.success("Done: " + ", ".join(bits) + ". Press Generate tasks to see the tasks.")
        if done.get("notes"):
            st.warning("These parts did not get a route:\n\n" + "\n".join(f"- {n}" for n in done["notes"]))
        if st.button("Close", key=f"{k}_close", width="stretch", type="primary"):
            for key in [x for x in list(ss) if str(x).startswith(k + "_")]:
                ss.pop(key, None)
            live.release()
            st.rerun()
        return
    st.caption(f"Scope {scope_name}. Add the drawings of this scope (PDF): the assembly drawings, the part drawings, or both at once. From the assembly drawings the app reads what every "
               "assembly and sub-assembly is made of and how many; from the part drawings the material, thickness, finish, quantity and bends of every part. Nothing is saved until "
               "you press Apply. A PDF that is a scan (a picture) has no text to read.")
    if ss.get(f"{k}_err"):
        st.error(ss.pop(f"{k}_err"))
    files = st.file_uploader("Drawings", type=["pdf"], accept_multiple_files=True, key=f"{k}_files", label_visibility="collapsed")
    cache = ss.setdefault(f"{k}_cache", {})
    rows: list[dict] = []
    sheets: list[dict] = []
    for f in files or []:
        ck = (f.name, f.size)
        if ck not in cache:
            try:
                got_parts, parts_notes = drawings.read_parts(f.getvalue())
                got_sheets, sheet_notes = drawings.read_assemblies(f.getvalue())
                cache[ck] = (got_parts, got_sheets, parts_notes + sheet_notes)
            except ValueError as ex:
                cache[ck] = ([], [], [str(ex)])
        got_parts, got_sheets, notes = cache[ck]
        rows += got_parts
        sheets += got_sheets
        for n in notes:
            st.warning(f"{f.name}: {n}")
        if got_parts or got_sheets:
            st.caption(f"{f.name}: {_plural(len(got_parts), 'part sheet', 'part sheets')}, {_plural(sum(not x['cover'] for x in got_sheets), 'assembly sheet', 'assembly sheets')}"
                       + (", a cover with the list of all parts" if any(x["cover"] for x in got_sheets) else "") + ".")
        elif not notes:
            st.info(f"{f.name}: nothing to read here. The part drawings have a material in their title block, the assembly drawings a bill of materials.")
    plan = drawings.build_plan(rows, sheets)
    ss[f"{k}_rows"], ss[f"{k}_plan"] = plan["rows"], plan
    if not plan["rows"] and not plan["tree"]:
        return
    use_tree = False
    if plan["tree"]:
        use_tree = st.checkbox("Build the tree from the assembly drawings", value=True, key=f"{k}_tree",
                               help="Assemblies at the top with the quantity the notes ask for, what each is made of below it with the quantity in ONE of it. The totals of the parts are calculated.")
        tp = drawings.tree_preview(scope_id, plan, bool(ss.get(f"{k}_route", True)))
        counts = {lv: len({r["number"] for r in tp if r["level"] == lv}) for lv in ("assembly", "subassembly", "part")}
        st.markdown(f"**The tree:** {_plural(counts['assembly'], 'assembly', 'assemblies')}, {_plural(counts['subassembly'], 'sub-assembly', 'sub-assemblies')}, "
                    f"{_plural(counts['part'], 'part', 'parts')}.")
        st.dataframe(pd.DataFrame([{"Item": "\u2003" * r["depth"] + ("\u21b3 " if r["depth"] else "") + r["number"], "Level": items.LEVEL_LABEL[r["level"]],
                                    "In one parent": r["per_parent"] if r["per_parent"] is not None else "", "Needed in the scope": r["needed"], "Route": r["route"] or "–",
                                    "": r["status"].capitalize()} for r in tp]), hide_index=True, width="stretch", height=min(38 + 35 * len(tp), 420))
        for n in plan["notes"]:
            st.warning(n)
        if not plan["notes"]:
            st.caption("The totals of the sheets and of the cover list agree.")
    add = False
    if plan["loose"]:
        add = st.checkbox(f"Also add the parts that are in no assembly ({', '.join(plan['loose'][:8])}{'...' if len(plan['loose']) > 8 else ''}) as loose parts",
                          key=f"{k}_add", help="They are added as parts at the top of the tree, with the quantity of the drawing. Left unticked, they stay out.")
    elif not plan["tree"]:
        add = st.checkbox("Also add the parts the drawings have and this scope does not", key=f"{k}_add",
                          help="They are added as parts with the quantity on the drawing. Without this, those sheets are left out.")
    route = st.checkbox("Also set the routes: cutting, then rolling or press brake for a part; fitting for an assembly or sub-assembly", value=True, key=f"{k}_route",
                        help="The cutting step comes from the cutting rule of the material (Setups > Materials). A bend with a large inside radius (R 1\" or more, and at least 10 times the thickness) "
                             "is rolling (C); a tight radius (R 1/8\", R 5/64\") is a press brake bend (K). Flat parts only get the cutting step. An item that already has a route keeps it.")
    prev = drawings.preview(scope_id, plan["rows"], bool(add), bool(route), plan["tree"] if use_tree else None)
    job = db.scalar("SELECT j.job_number FROM jobs j JOIN scopes s ON s.job_id = j.id WHERE s.id = :s", s=scope_id)
    other = sorted({r["job"] for r in prev if r["job"] and r["job"] != job})
    if other:
        st.warning(f"These drawings say job {', '.join(other)}, and this scope is in job {job}. Check that they are the right drawings.")
    if plan["rows"]:
        st.markdown("**The parts**")
        table = pd.DataFrame([{"Part": r["part_number"], "Material": r["material"] + (" (new: not in Setups yet)" if r["new_material"] and r["material"] else ""), "Thickness": r["thickness"],
                               "Finish": r["finish"], "On the drawing": r["qty"], "This scope needs": r["needs"], "Bends": r["bends_text"] or "none", "Material in Setups": r["setups"] or "none",
                               "Route": " \u2192 ".join(r["route"]) if r["route"] else (r["route_note"] or "\u2013"),
                               "": ("Quantity differs. " if r["needs"] is not None and r["qty"] not in (None, r["needs"]) else "") + r["status"].capitalize()}
                              for r in prev])
        st.dataframe(table, hide_index=True, width="stretch", height=min(38 + 35 * len(table), 460))
    if plan["hardware"] and use_tree:
        shown = "; ".join(f"{h['qty']} \u00d7 {h['text']}" for h in plan["hardware"][:6])
        st.caption(f"Hardware on the drawings, not made into items or tasks: {shown}{'...' if len(plan['hardware']) > 6 else ''}.")
    tpv = drawings.tree_preview(scope_id, plan, bool(route)) if use_tree else []
    todo = sum(r["status"] in ("will be set", "will be added") for r in prev) + sum(r["status"] == "will be added" for r in tpv)
    asm_todo = sum(bool(r["new_route"]) for r in tpv)
    label = (f"Apply: build the tree ({_plural(len({r['number'] for r in plan['tree_rows']}), 'item', 'items')}) and set the parts" if use_tree
             else f"Apply to {_plural(todo, 'part', 'parts')}")
    st.button(label if (todo or asm_todo) else "Nothing to change", key=f"{k}_go", type="primary", width="stretch",
              icon=":material/picture_as_pdf:", disabled=not (todo or asm_todo), on_click=_do_drawings, args=(scope_id,))
    if st.button("Close", key=f"{k}_close2", width="stretch"):
        for key in [x for x in list(ss) if str(x).startswith(k + "_")]:
            ss.pop(key, None)
        live.release()
        st.rerun()


@st.dialog("Generate tasks", width="large")
def generate_dialog(scope_id: int, scope_name: str) -> None:
    """The tasks the scope's list asks for, as a preview; Create makes them (nothing is made before)."""
    ss = st.session_state
    k = f"gen{scope_id}"
    st.caption(f"Scope {scope_name}. One task per step and material: the parts that go through the same steps and are cut from the same material share a task. "
               "Each task makes its parts, uses what the recipes ask for and waits for the task before it. A task is put at the station that does its step and given to a person of its "
               "department: the only one, or of several a free one, or the one with the least work.")
    if ss.get(f"{k}_done") is not None:
        st.success(f"{ss[f'{k}_done']} task{'s' if ss[f'{k}_done'] != 1 else ''} created. They are in the list of tasks of this job, each at its station and with an operator where its department has people.")
        if st.button("Close", key=f"{k}_close", width="stretch", type="primary"):
            for key in (f"{k}_done", f"{k}_plan", f"{k}_err"):
                ss.pop(key, None)
            live.release()
            st.rerun()
        return
    if ss.get(f"{k}_err"):
        st.error(ss.pop(f"{k}_err"))
    if ss.get(f"{k}_done_st") is not None:
        n_set, n_ppl = ss.pop(f"{k}_done_st")
        st.success(f"{n_set} task{'s' if n_set != 1 else ''} got a station and {n_ppl} got an operator." if n_set or n_ppl else "No task needed a station or an operator.")
    p = generate.plan(scope_id)
    ss[f"{k}_plan"] = p
    for b in p["blocked"]:
        st.error(b)
    for n in p["notes"]:
        st.info(n)
    if p["tasks"]:
        df = items.items_df([scope_id])
        num = {int(r.id): r.part_number for r in df.itertuples()}

        def line(d: dict) -> str:
            return ", ".join(f"{num.get(i, '?')} × {q}" for i, q in d.items())
        rows = [{"#": t["key"] + 1, "Task": t["name"], "Step": t["step"], "Department": t["department"] or "none", "Station": t["station"] or "any", "Operator": t["employee"] or "nobody",
                 "Makes": line(t["outputs"]), "Uses": line(t["inputs"]), "Waits for": ", ".join([f"#{w + 1}" for w in t["waits"]] + [util.task_code(a) for a in t["after"]])} for t in p["tasks"]]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=min(38 + 35 * len(rows), 460))
    if not p["tasks"] and (generate.tasks_without_station(scope_id) or generate.tasks_without_operator(scope_id)):
        n_st, n_op = generate.tasks_without_station(scope_id), generate.tasks_without_operator(scope_id)
        st.button(f"Choose the station of {n_st} and the operator of {n_op} open task{'s' if max(n_st, n_op) != 1 else ''} that have none", key=f"{k}_stations", width="stretch",
                  on_click=_do_stations, args=(scope_id,), help="Gives each open task of this scope that has a step but no station the station that does the step, and each one with nobody "
                  "assigned a person of its department: the only one, or of several a free one, or the one with the least work.")
    st.button(f"Create {len(p['tasks'])} task{'s' if len(p['tasks']) != 1 else ''}" if p["tasks"] else "Nothing to create", key=f"{k}_go", type="primary", width="stretch",
              icon=":material/auto_awesome:", disabled=bool(p["blocked"]) or not p["tasks"], on_click=_do_generate, args=(scope_id,))
    if st.button("Close", key=f"{k}_close2", width="stretch"):
        ss.pop(f"{k}_plan", None)
        live.release()
        st.rerun()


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
    mats = generate.options()
    cur_m, cur_t = util.nn(row["material"]) or None, util.nn(row["thickness"]) or None
    c1, c2 = st.columns(2)
    material = c1.selectbox("Material", mats[0] + ([cur_m] if cur_m and cur_m not in mats[0] else []), index=(mats[0] + [cur_m]).index(cur_m) if cur_m else None,
                            accept_new_options=True, key=f"{k}_mat", placeholder="Choose or type a new one",
                            help="What it is cut from. A new material typed here is offered in the other boxes too. Parts of the same material and thickness share a cutting task when the tasks are generated, and a cutting rule can choose their first step from them.")
    thickness = c2.selectbox("Thickness", mats[1] + ([cur_t] if cur_t and cur_t not in mats[1] else []), index=(mats[1] + [cur_t]).index(cur_t) if cur_t else None,
                             accept_new_options=True, key=f"{k}_thk", placeholder='3/4"')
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
                items.save_item(item_id, level, number, desc, int(qty), comps, material or "", thickness or "")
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
