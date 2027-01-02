"""Find: one box for a scanned label or a typed number or name. It only shows what it finds; the office can open the page where it is changed."""
import streamlit as st

from merp import auth, catalog, items, lots, search, shop_plan, steps, util
from merp.queries import drawings as drawing_q, jobs as jobs_q, search as search_q
from screens import drawings_ui, ui

user = auth.current_user()
is_office = user["role"] in ("admin", "supervisor")
ss = st.session_state
ICONS = {"job": ":material/assignment:", "part": ":material/category:", "task": ":material/construction:", "label": ":material/qr_code_2:",
         "material": ":material/inventory_2:"}


def _search() -> None:
    """The box is emptied at once, so the next scan does not add to the last one."""
    text = " ".join((ss.get("find_box") or "").split())
    if text:
        ss["find_text"], ss["find_pick"], ss["find_box"] = text, None, ""


def _pick(kind: str, ident: int) -> None:
    ss["find_pick"] = (kind, ident)


st.title("Find")
st.text_input("Scan a label, or type a number or a name", key="find_box", on_change=_search, icon=":material/qr_code_scanner:", max_chars=80,
              placeholder="SK000012, TK000022, P001, job number, customer, material")
# On a computer the box has the cursor when the page opens, so a scanner can be used at once. Not on a phone: it would open the keyboard over the page.
# (No less-than sign in the script: Streamlit's HTML handling cuts a script at it.)
st.html("<script>(function(){if(!window.matchMedia('(pointer:fine)').matches)return;var n=0;var t=setInterval(function(){n++;"
        "var b=document.querySelector('.st-key-find_box input');if(b){clearInterval(t);b.focus();}else if(n>20){clearInterval(t);}},100);})();</script>",
        unsafe_allow_javascript=True)


def facts(rows: list[tuple[str, object]]) -> None:
    """A two-column list of what is known; empty values are left out."""
    body = "".join(f"<tr><th>{ui.e(k)}</th><td>{ui.e(v)}</td></tr>" for k, v in rows if util.nn(v) not in (None, ""))
    st.html(f'<table class="facts"><tbody>{body}</tbody></table>')


def one(frame) -> dict | None:
    return None if frame.empty else {k: (v if isinstance(v, (list, tuple)) else util.nn(v)) for k, v in frame.iloc[0].to_dict().items()}


def gone() -> None:
    ui.empty_state("It is no longer there", "It was deleted since it was found. Search again.")


def scope_text(number, title) -> str:
    return " ".join(str(x) for x in (number, title) if x)


def open_page(label: str, key: str, page: str, item_key: str | None = None, ident: int | None = None, **state) -> None:
    """A button for the office: go to the page where this is worked on."""
    if st.button(label, key=key, icon=":material/open_in_new:"):
        if item_key:
            ui.open_item(item_key, ident)
        ss.update(state)
        st.switch_page(page)


def drawings_of(scope_id, number, title) -> None:
    """The button that opens a scope's drawings, when it has any."""
    if util.nn(scope_id) is None:
        return
    counts = drawing_q.drawing_counts([int(scope_id)])
    if not counts.empty:
        drawings_ui.button(int(scope_id), scope_text(number, title), int(counts.iloc[0]["n"]), key=f"find-files-{int(scope_id)}")


def show_job(job_id: int) -> None:
    j = one(search_q.job_facts(job_id))
    if j is None:
        return gone()
    st.subheader(f"Job {j['job_number']}")
    st.html(ui.chip(j["status"]))
    facts([("Project", j["project"]), ("Customer", j["customer"]), ("Priority", ui.PRIORITY_LABEL.get(j["priority"])),
           ("Due", j["due_date"].strftime("%b %d, %Y") if j["due_date"] else None), ("Description", j["description"])])
    for sc in drawing_q.scopes_of_job_with_drawings(job_id).itertuples():
        drawings_ui.button(int(sc.id), scope_text(sc.number, util.nn(sc.title)), int(sc.n), key=f"find-files-{int(sc.id)}",
                           label=f"Drawings of scope {sc.number}")
    tasks = jobs_q.tasks_of_job(job_id)
    st.markdown(f"**Tasks: {int((tasks['status'] == 'completed').sum())} of {len(tasks)} done**" if len(tasks) else "**No tasks yet**")
    for t in tasks.sort_values("sequence").head(40).itertuples():
        st.html(f'<div class="fd-row">{ui.chip(t.status)} <b>TK{int(t.id):06d}</b> {ui.e(t.name)} <span class="il-sub">{ui.e(t.department)}</span></div>')
    if len(tasks) > 40:
        st.caption(f"And {len(tasks) - 40} more.")
    if is_office:
        open_page("Open the job", f"find_open_job_{job_id}", "views/jobs.py", "job", job_id)


def show_part(item_id: int) -> None:
    p = one(search_q.part_facts(item_id))
    if p is None:
        return gone()
    kind = p["level"].replace("subassembly", "sub-assembly").capitalize()
    st.subheader(p["code"])
    facts([("What", kind), ("Description", p["description"]), ("Material", " ".join(x for x in (p["material"], p["thickness"]) if x)),
           ("Job", " · ".join(x for x in (p["job_number"], p["project"]) if x)), ("Scope", scope_text(p["scope_number"], p["scope_title"]))])
    drawings_of(p["scope_id"], p["scope_number"], p["scope_title"])
    route = steps.routes([item_id]).get(item_id, [])
    counted = items.step_progress([item_id]).get(item_id, {})
    ui.tile_row([
        ("Needed", p["qty_needed"], "in scope", "var(--line)", "var(--muted)"),
        ("Made", p["made"], f"{p['scrap']} scrap" if p["scrap"] else "finished", "var(--bronze)", "var(--muted)"),
        ("On the way", items.between_steps(route, counted), " · ".join(f"{k} {counted[k]}" for k in route if counted.get(k)) or "in steps",
         "var(--purple)", "var(--muted)"),
        ("Available", p["made"] - p["used"], f"{p['used']} used", "var(--steel)", "var(--muted)"),
    ])
    if route:
        st.caption("Steps: " + " → ".join(route))
    made_by = items.made_by(item_id)
    st.markdown("**Made and used by**" if len(made_by) else "**No task makes or uses it yet**")
    for t in made_by.itertuples():
        st.html(f'<div class="fd-row">{ui.chip(t.status)} <b>TK{int(t.task_id):06d}</b> {ui.e(t.task)} '
                f'<span class="il-sub">{"makes" if t.role == "output" else "uses"} {int(t.qty)} · {ui.e(t.department)}</span></div>')
    if is_office:
        open_page("Open the job", f"find_open_part_{item_id}", "views/jobs.py", "job", p["job_id"])


def show_task(task_id: int) -> None:
    t = one(search_q.task_facts(task_id))
    if t is None:
        return gone()
    st.subheader(f"TK{task_id:06d} · {t['name']}")
    st.html(ui.chip(t["status"]))
    station = shop_plan.stations(t["department_id"]).get(t["station_id"]) if t["station_id"] else None
    facts([("Job", " · ".join(x for x in (t["job_number"], t["project"]) if x)), ("Scope", scope_text(t["scope_number"], t["scope_title"])),
           ("Department", t["department"]), ("Station", station), ("Step", steps.names().get(t["step"], t["step"]) if t["step"] else None),
           ("Who", t["people"] or "Nobody yet"), ("Due", t["due_date"].strftime("%b %d, %Y") if t["due_date"] else None), ("Instructions", t["description"])])
    drawings_of(t["scope_id"], t["scope_number"], t["scope_title"])
    io = items.task_items_df([task_id])
    for role, title in (("output", "Makes"), ("input", "Uses")):
        rows = io[io["role"] == role]
        if len(rows):
            st.markdown(f"**{title}**")
            for r in rows.itertuples():
                st.html(f'<div class="fd-row"><b>{ui.e(r.code)}</b> × {int(r.qty)} <span class="il-sub">{ui.e(util.nn(r.description) or "")}</span></div>')
    if is_office:
        open_page("Open the job", f"find_open_task_{task_id}", "views/jobs.py", "job", t["job_id"], _focus_task=task_id)
    else:
        ids = [int(x) for x in t["assignee_ids"]]
        mine = user["id"] in ids or (not ids and int(t["department_id"]) in user["department_ids"])
        if mine and t["status"] != "completed":
            open_page("Go to My work", f"find_open_task_{task_id}", "views/my_tasks.py")


def show_label(ident: int) -> None:
    if ident < 0:
        return show_lot(-ident)
    s = one(search_q.skid_facts(ident))
    if s is None:
        return gone()
    st.subheader(s["code"])
    if s["voided_at"] is not None:
        st.error("This label was voided" + (f": {s['void_reason']}" if s["void_reason"] else "") + ". Do not use it.")
    facts([("What", "Skid label"), ("Job", " · ".join(x for x in (s["job_number"], s["project"]) if x)),
           ("Task", f"TK{int(s['task_id']):06d} · {s['task']}" if s["task_id"] else None), ("Step", s["step"]),
           ("Made", f"{util.local(s['created_at']):%b %d, %Y %H:%M}" + (f" by {s['made_by']}" if s["made_by"] else ""))])
    st.markdown("**Part numbers**")
    st.html(f'<div class="fd-parts">{ui.e(s["part_numbers"])}</div>')
    if is_office:
        open_page("Open the label", f"find_open_label_{ident}", "views/materials.py", "mlabel", ident, mat_kind="labels")


def show_lot(lot_id: int) -> None:
    lot = lots.lot_info(lot_id=lot_id)
    if lot is None:
        return gone()
    st.subheader(lot["code"])
    facts([("What", "Material label"), ("Material", lot["material"]), ("Size", catalog.dims(lot)),
           ("Received", f"{float(lot['qty_received']):g} {lot['unit']} on {util.local(lot['received_at']):%b %d, %Y}"),
           ("Left", f"{float(lot['qty_left']):g} {lot['unit']}"), ("Supplier", lot["supplier"]), ("Delivery note or PO", lot["reference"]), ("Note", lot["note"])])
    if is_office:
        open_page("Open the material", f"find_open_lot_{lot_id}", "views/materials.py", "mat", lot["material_id"])


def show_material(mat_id: int) -> None:
    m = one(search_q.material_facts(mat_id))
    if m is None:
        return gone()
    st.subheader(m["name"])
    stock, low = float(m["stock_qty"]), float(m["reorder_level"])
    facts([("Kind", catalog.describe(m["type_name"], m["category_name"], m["substrate_name"])), ("Size", catalog.dims(m)), ("Short code", m["sku"]),
           ("In stock", f"{stock:g} {m['unit']}"), ("Reorder at", f"{low:g} {m['unit']}"), ("In use", None if m["active"] else "No")])
    have = lots.lots_for_material(mat_id)
    have = have[have["qty_left"].astype(float) != 0]
    if len(have):
        st.markdown("**Lots with something left**")
        for r in have.head(20).itertuples():
            st.html(f'<div class="fd-row"><b>{ui.e(r.code)}</b> {float(r.qty_left):g} {ui.e(m["unit"])} '
                    f'<span class="il-sub">{ui.e(util.nn(r.supplier) or "")}</span></div>')
    if is_office:
        open_page("Open the material", f"find_open_mat_{mat_id}", "views/materials.py", "mat", mat_id)


SHOW = {"job": show_job, "part": show_part, "task": show_task, "label": show_label, "material": show_material}


def result_list(hits: list[dict]) -> None:
    for h in hits:
        title = h["title"].replace("[", "(").replace("]", ")")
        st.button(f"**{title}**  ·  {h['sub']}", key=f"find_hit_{h['kind']}_{h['id']}", icon=ICONS[h["kind"]], on_click=_pick, args=(h["kind"], h["id"]),
                  width="stretch")


term = ss.get("find_text")
if not term:
    st.caption("A scanned label or an exact number opens straight away. Part of a number or a name gives a short list to choose from.")
else:
    hits, more = search.find(term)
    first = search.only(hits)
    pick = ss.get("find_pick") or (first and (first["kind"], first["id"]))
    if not hits and not pick:
        ui.empty_state(f"Nothing found for “{term}”", "Check the number, or type part of a name, a job number or a part number.")
    elif pick:
        SHOW[pick[0]](pick[1])
        others = [h for h in hits if (h["kind"], h["id"]) != pick]
        if others:
            with st.expander(f"Other matches for “{term}” ({len(others)})"):
                result_list(others)
    else:
        st.caption(f"{len(hits)} matches for “{term}”. Tap the one you want." + (" There are more: type more of it." if more else ""))
        result_list(hits)
