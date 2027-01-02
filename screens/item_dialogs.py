"""The dialogs of a scope's list of items: Paste a list, the tree builder, Read drawings, Generate tasks and Edit item. The list itself, the tree editor and the
steps editor are in screens/items_ui.py; the rules are in merp/items.py."""

import datetime as dt

import pandas as pd
import streamlit as st
from sqlalchemy.exc import IntegrityError

from merp import db, drawing_files, drawings, generate, items, live, steps, util
from merp.queries import drawings as drawing_q
from screens import ui

LABEL, RANK = items.LEVEL_LABEL, items.RANK
PLURAL = {"part": "Parts", "subassembly": "Sub-assemblies", "assembly": "Assemblies"}


ANY_STATION = "Any station"


def table_details(rows: list[dict], edited: dict, stations: dict[str, str], people: dict[int, str]) -> dict[int, dict]:
    """The preview table of Generate tasks as generate.create wants it: {task key: fields}. rows is what the table was filled with, edited is what the
    person changed in it ({row position: {column: value}}, as st.data_editor keeps it)."""
    station_of = {label: sid for sid, label in stations.items()}
    person_of = {label: eid for eid, label in people.items()}

    def day(v):
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    out = {}
    for n, base in enumerate(rows):
        r = base | edited.get(n, edited.get(str(n), {}))
        hours = r["Hours"]
        out[r["#"] - 1] = {"name": r["Task"], "description": r["Instructions"], "start_date": day(r["Start"]), "due_date": day(r["Due"]),
                           "est_hours": None if hours is None or pd.isna(hours) else float(hours), "station_id": station_of.get(r["Station"]),
                           "employee_ids": [person_of[x] for x in r["Operators"] or [] if x in person_of]}
    return out


def _do_generate(sid: int) -> None:
    """Callback of the Create button in Generate tasks: makes the tasks the person has just looked at, with what they typed in the table, all or none."""
    ss = st.session_state
    try:
        details = None
        if ss.get(f"gen{sid}_base") is not None:
            edited = ss.get(f"gen{sid}_ed{ss.get(f'gen{sid}_ver', 0)}", {}).get("edited_rows", {})
            details = table_details(ss[f"gen{sid}_base"], edited, *ss[f"gen{sid}_choices"])
        ids = generate.create(sid, ss.get(f"gen{sid}_plan"), details)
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


def forget_generate(sid: int) -> None:
    """Drop what the Generate tasks window remembered (the button that opens it calls this, so it never opens on an old table or message)."""
    for key in ("done", "done_st", "plan", "err", "shape", "base", "choices"):
        st.session_state.pop(f"gen{sid}_{key}", None)


def summary(res: dict, parent: str | None) -> str:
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
    ss[f"tb{sid}_ok"] = summary(res, parent_label)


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
    ss[f"tb{sid}_ok"] = summary(res, None)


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


def _drawings_result(k: str, done: dict) -> None:
    """The screen after Apply: what was done (the tree, materials, routes ...), what was left out, and Close."""
    ss = st.session_state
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
    if done.get("changed"):
        st.info("Quantities changed: " + ", ".join(f"{n} {was} \u2192 {now}" for n, was, now in done["changed"]) + ". Check tasks that were already made for these.")
    if done.get("notes"):
        st.warning("These parts did not get a route:\n\n" + "\n".join(f"- {n}" for n in done["notes"]))
    if st.button("Close", key=f"{k}_close", width="stretch", type="primary"):
        for key in [x for x in list(ss) if str(x).startswith(k + "_")]:
            ss.pop(key, None)
        live.release()
        st.rerun()


def _read_drawing_files(k: str, files) -> tuple[list[dict], list[dict]]:
    """Read every uploaded PDF once (the result is kept for the dialog's reruns) and show what was found in each. Returns (part rows, assembly sheets)."""
    ss = st.session_state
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
    return rows, sheets


class _Kept:
    """A drawing that is already kept, read like an uploaded file. Its contents are fetched only when it is read."""

    def __init__(self, r) -> None:
        self.id, self.name, self.size = int(r.id), r.name, int(r.size)

    def getvalue(self) -> bytes:
        return drawing_files.contents(self.id) or b""


def _keep_files(scope_id: int, k: str, files) -> None:
    """Every uploaded PDF is kept with the scope, once, as soon as it is uploaded."""
    ss = st.session_state
    kept = ss.setdefault(f"{k}_kept", set())
    for f in files or []:
        if (f.name, f.size) in kept:
            continue
        kept.add((f.name, f.size))
        try:
            drawing_files.save(scope_id, [(f.name, f.getvalue())], by=(ss.get("user") or {}).get("id"))
        except (ValueError, PermissionError) as ex:
            st.warning(f"Not kept: {ex}")


@st.dialog("Read drawings", width="large")
def drawings_dialog(scope_id: int, scope_name: str) -> None:
    """The drawings (PDF) of a scope in, the tree, the material, thickness, quantity and steps of every item out: a preview, then Apply."""
    ss = st.session_state
    k = f"dw{scope_id}"
    done = ss.get(f"{k}_done")
    if done is not None:
        _drawings_result(k, done)
        return
    st.caption(f"Scope {scope_name}. Add the drawings of this scope (PDF): the assembly drawings, the part drawings, or both at once. From the assembly drawings the app reads what every "
               "assembly and sub-assembly is made of and how many; from the part drawings the material, thickness, finish, quantity and bends of every part. The files are kept "
               "with the scope (its Drawings button); nothing else in the scope changes until you press Apply. A PDF that is a scan (a picture) has no text to read.")
    if ss.get(f"{k}_err"):
        st.error(ss.pop(f"{k}_err"))
    files = st.file_uploader("Drawings", type=["pdf"], accept_multiple_files=True, key=f"{k}_files", label_visibility="collapsed")
    _keep_files(scope_id, k, files)
    if not files:
        kept = drawing_q.drawings_of_scope(scope_id)
        kept = kept[kept["replaced_at"].isna()]
        if not kept.empty and not ss.get(f"{k}_saved"):
            st.button(f"Read the {_plural(len(kept), 'kept drawing', 'kept drawings')} again", key=f"{k}_again", icon=":material/folder_open:", width="stretch",
                      on_click=ss.__setitem__, args=(f"{k}_saved", True))
        elif ss.get(f"{k}_saved"):
            files = [_Kept(r) for r in kept.itertuples()]
    rows, sheets = _read_drawing_files(k, files)
    plan = drawings.build_plan(rows, sheets)
    # how many of each assembly: what the drawings say or what was worked out from them, and the person may put another figure
    typed = {t["number"]: ss.get(f"{k}_n_{t['number']}_{t['qty']}", t["qty"]) for t in plan["tops"]}
    mine = {t["number"]: typed[t["number"]] for t in plan["tops"] if typed[t["number"]] not in (None, t["qty"])}
    base_tops = plan["tops"]
    if mine:
        plan = drawings.build_plan(rows, sheets, mine)
    ss[f"{k}_rows"], ss[f"{k}_plan"] = plan["rows"], plan
    if not plan["rows"] and not plan["tree"]:
        return
    use_tree = False
    if plan["tree"]:
        use_tree = st.checkbox("Build the tree from the assembly drawings", value=True, key=f"{k}_tree",
                               help="Assemblies at the top with the quantity the notes ask for, what each is made of below it with the quantity in ONE of it. The totals of the parts are calculated.")
        st.markdown("**How many of each**")
        where = {"sheet": "the drawing says", "cover": "from the list on the cover", "worked out": "worked out", "not known": "not on the drawings", "yours": "your figure"}
        now = {t["number"]: t["how"] for t in plan["tops"]}
        with st.container(horizontal=True, key=f"{k}_counts"):
            for t in base_tops:
                st.number_input(f"{t['number']} ({where[now[t['number']]]})", min_value=1, max_value=items.MAX_QTY, value=t["qty"], step=1,
                                key=f"{k}_n_{t['number']}_{t['qty']}", width=220)
        for line_ in plan["worked"]:
            if line_.split(":")[0] not in mine:
                st.info(line_)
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
    todo = sum(r["status"] in ("will be set", "will be added") for r in prev) + sum(r["status"] == "will be added" or r["status"].startswith("quantity changes") for r in tpv)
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


def _generate_table(k: str, scope_id: int, p: dict) -> None:
    """The tasks to be made, one per row, with the fields a person can still change. The rows are kept as they were first filled while the plan stays the
    same, so what was typed is not lost when the dialog draws itself again."""
    ss = st.session_state
    shape = repr([(t["step"], t["outputs"], t["inputs"], t["department_id"]) for t in p["tasks"]])
    if ss.get(f"{k}_shape") != shape:
        stations, people = generate.station_choices(p["tasks"]), generate.operator_choices()
        num = {int(r.id): r.part_number for r in items.items_df([scope_id]).itertuples()}

        def line(d: dict) -> str:
            return ", ".join(f"{num.get(i, '?')} × {q}" for i, q in d.items())
        ss[f"{k}_base"] = [{"#": t["key"] + 1, "Task": t["name"], "Department": t["department"] or "none", "Station": stations.get(t["station_id"], ANY_STATION),
                            "Operators": [people[t["employee_id"]]] if t["employee_id"] in people else [], "Hours": None, "Start": None, "Due": None,
                            "Instructions": generate.default_description(t), "Makes": line(t["outputs"]), "Uses": line(t["inputs"]),
                            "Waits for": ", ".join([f"#{w + 1}" for w in t["waits"]] + [util.task_code(a) for a in t["after"]]), "Step": t["step"]}
                           for t in p["tasks"]]
        ss[f"{k}_choices"] = (stations, people)
        ss[f"{k}_shape"] = shape
        ss[f"{k}_ver"] = ss.get(f"{k}_ver", 0) + 1                # a new plan is a new table: nothing typed for the old one is carried over
    stations, people = ss[f"{k}_choices"]
    rows = ss[f"{k}_base"]
    table = pd.DataFrame(rows).astype({"Hours": float})
    st.data_editor(table, key=f"{k}_ed{ss[f'{k}_ver']}", hide_index=True, width="stretch", num_rows="fixed", height=min(38 + 35 * len(rows), 460),
                   disabled=["#", "Department", "Makes", "Uses", "Waits for", "Step"],
                   column_config={"#": st.column_config.NumberColumn(width="small", pinned=True),
                                  "Task": st.column_config.TextColumn(required=True, pinned=True, width="medium", max_chars=200),
                                  "Station": st.column_config.SelectboxColumn(options=[ANY_STATION, *stations.values()], required=True, help="A station of the task's department."),
                                  "Operators": st.column_config.MultiselectColumn(options=list(people.values()), width="medium", help="Leave empty to put the task in the department queue."),
                                  "Hours": st.column_config.NumberColumn(min_value=0.0, step=0.5, help="Time allocated."),
                                  "Start": st.column_config.DateColumn(format="MMM D, YYYY"), "Due": st.column_config.DateColumn(format="MMM D, YYYY"),
                                  "Instructions": st.column_config.TextColumn(width="large")})


@st.dialog("Generate tasks", width="large", on_dismiss=live.release)
def generate_dialog(scope_id: int, scope_name: str) -> None:
    """The tasks the scope's list asks for, as a preview; Create makes them (nothing is made before)."""
    ss = st.session_state
    k = f"gen{scope_id}"
    st.caption(f"Scope {scope_name}. One task per step and material: the parts that go through the same steps and are cut from the same material share a task. "
               "Each task makes its parts, uses what the recipes ask for and waits for the task before it. A task is put at the station that does its step and given to a person of its "
               "department: the only one, or of several a free one, or the one with the least work. Change anything in the table before you press Create: "
               "the name, station, operators, hours, dates and instructions.")
    if ss.get(f"{k}_done") is not None:
        st.success(f"{ss[f'{k}_done']} task{'s' if ss[f'{k}_done'] != 1 else ''} created. They are in the list of tasks of this job, each at its station and with an operator where its department has people.")
        if st.button("Close", key=f"{k}_close", width="stretch", type="primary"):
            forget_generate(scope_id)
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
    go = dict(key=f"{k}_go", type="primary", width="stretch", icon=":material/auto_awesome:", on_click=_do_generate, args=(scope_id,))
    if p["tasks"]:
        live.hold(3600)                                       # filling in the table takes a while: a refresh would close the window and lose it
        # in a form nothing is sent while the table is being filled (no redraw after each cell); Create sends it all at once
        with st.form(f"{k}_form", border=False, enter_to_submit=False):
            _generate_table(k, scope_id, p)
            st.form_submit_button(f"Create {len(p['tasks'])} task{'s' if len(p['tasks']) != 1 else ''}", disabled=bool(p["blocked"]), **go)
    if not p["tasks"] and (generate.tasks_without_station(scope_id) or generate.tasks_without_operator(scope_id)):
        n_st, n_op = generate.tasks_without_station(scope_id), generate.tasks_without_operator(scope_id)
        st.button(f"Choose the station of {n_st} and the operator of {n_op} open task{'s' if max(n_st, n_op) != 1 else ''} that have none", key=f"{k}_stations", width="stretch",
                  on_click=_do_stations, args=(scope_id,), help="Gives each open task of this scope that has a step but no station the station that does the step, and each one with nobody "
                  "assigned a person of its department: the only one, or of several a free one, or the one with the least work.")
    if not p["tasks"]:
        st.button("Nothing to create", disabled=True, **go)
    if st.button("Close", key=f"{k}_close2", width="stretch"):
        forget_generate(scope_id)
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
