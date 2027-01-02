"""Screens for the parts and assemblies of a scope (rules and data: items.py): the list in a scope, the add and edit dialogs,
and the "makes / uses" part of the task dialogs."""
import re

import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import db, generate, items, steps, util
from screens import drawings_ui, ui
from screens.item_dialogs import drawings_dialog, edit_item_dialog, forget_generate, generate_dialog, summary, tree_dialog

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
    ss[f"_items_ok_{sid}"] = summary(res, ia["label"])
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


def scope_actions(sc: dict, df: pd.DataFrame, has_tasks: bool, drawings: int = 0) -> None:
    """The two main actions of a scope, right under its title (not inside the folded list, where they were hard to find). The next step is highlighted:
    Read drawings for a scope with nothing in it, then Generate tasks while the scope has parts and no tasks."""
    sid = int(sc["id"])
    name = ui.scope_name(sc["number"], sc["title"])
    busy = bool(st.session_state.get(f"tsteps{sid}")) and not df.empty          # (step changes that are not saved yet: they would be lost under a new list)
    wait = "Save or discard the step changes first."
    with st.container(horizontal=True, key=f"scope-act-{sid}"):
        if st.button("Read drawings", key=f"items-dw-{sid}", icon=":material/picture_as_pdf:", type="primary" if df.empty else "secondary", disabled=busy,
                     help=wait if busy else "Add the assembly and part drawings (PDF): the app builds the tree, the materials, the quantities and the steps from them."):
            ui.show_dialog(drawings_dialog, sid, name)
        if st.button("Generate tasks", key=f"items-gen-{sid}", icon=":material/auto_awesome:",
                     type="primary" if not df.empty and not has_tasks else "secondary", disabled=busy or df.empty,
                     help=wait if busy else "Add the parts and assemblies first (Read drawings)." if df.empty
                     else "Make the tasks of the departments from the list: what each step has to make, in order."):
            forget_generate(sid)
            ui.show_dialog(generate_dialog, sid, name)
        drawings_ui.button(sid, name, drawings, key=f"items-files-{sid}")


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
        cols = st.columns([1.3, 1.3, 1.3, 2.6])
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
            st.caption("Nothing here yet. The quickest start is Read drawings, above: add the assembly and part drawings (PDF) and the app builds the tree, the materials, "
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
        if df.empty:                                           # (a scope with nothing in it: Read drawings is above the list; a pasted list starts it too)
            if st.button("Paste a list", key=f"items-add-{sid}", icon=":material/content_paste:", help=paste_help):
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


