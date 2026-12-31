import pandas as pd
import streamlit as st

from merp import auth, boards, items, shop_plan, steps, util
from screens import ui

user = auth.current_user()
is_office = user["role"] in ("admin", "supervisor")
st.title("Station board")
st.caption("One station's queue in the order to work it. To start or finish a task, open it.")

stations = shop_plan.all_stations()
if not stations:
    ui.empty_state("No stations yet", "A station is a shape of the shop plan that belongs to a department. Set them up in Setups > Assignment.")
    st.stop()
ss = st.session_state
if ss.get("sb_station") not in stations:          # first visit (or the station was taken out of the plan): an operator starts at a station of their department
    links = shop_plan.station_departments()
    mine = [sid for sid in stations if set(links.get(sid, [])) & set(user["department_ids"])]
    ss["sb_station"] = (mine or list(stations))[0]
st.selectbox("Station", list(stations), format_func=stations.get, key="sb_station")
station = ss["sb_station"]

lists = boards.station_tasks(station)
summary = boards.station_summary(lists)
step_names = steps.names()
ui.tile_row([
    ("Working now", summary["working"], "Started or paused", "var(--bronze)", "var(--muted)"),
    ("Next up", summary["next_up"], f"about {summary['next_hours']:g} h estimated" if summary["next_hours"] else "Ready to start", "var(--steel)", "var(--muted)"),
    ("Waiting", summary["waiting"], "For an earlier task, or blocked", "var(--purple)", "var(--muted)"),
    ("Late", summary["late"], "Check" if summary["late"] else "None", "var(--oxide)" if summary["late"] else "var(--line)",
     "var(--oxide)" if summary["late"] else "var(--muted)"),
])

STEP = 10                      # cards drawn at a time in a long list
shown = {k: min(len(lists[k]), ss.get(f"sb_limit_{k}", {"working": 20, "next_up": STEP, "waiting": STEP, "unplaced": STEP}[k])) for k in lists}
visible = pd.concat([lists[k].head(shown[k]) for k in lists])
io = items.task_items_df(visible["id"].tolist()) if not visible.empty else pd.DataFrame(columns=["task_id", "role", "qty", "part_number", "code"])


def _more(key: str, n: int) -> None:
    ss[f"sb_limit_{key}"] = n


def go(t) -> None:
    """Open the task where it is worked: an operator in My work, the office on the job."""
    if is_office:
        ui.open_item("job", int(t.job_id))
        st.switch_page("views/jobs.py")
    st.switch_page("views/my_tasks.py")


def can_open(t) -> bool:
    """An operator sees a task in My work when it is theirs, or nobody's yet and in their department."""
    if is_office:
        return True
    ids = [int(x) for x in t.assignee_ids]
    return user["id"] in ids or (not ids and int(t.department_id) in user["department_ids"])


def card(t, kind: str) -> None:
    due_val = util.nn(t.due_date)
    late = due_val is not None and due_val < util.today()
    due = "No due date" if due_val is None else f'<span class="{"late" if late else ""}">{"Late: was due" if late else "Due"} {due_val:%b %d}</span>'
    urgent = '<span class="t-urgent">URGENT</span>' if t.priority == "urgent" else ""
    prio = "" if t.priority in ("normal", "urgent") else f" · {ui.PRIORITY_LABEL[t.priority]} priority"
    waiting = list(t.waiting_on)
    makes = items.io_text(io, int(t.id), "output", full=True)
    hours = util.nn(t.estimated_hours)
    css = t.status if kind == "working" else ("blocked" if t.status == "blocked" else "pending" if kind == "next_up" else "queue")
    with st.container(key=f"ticket-{css}-sb{t.id}"):
        st.markdown(
            f'<div class="t-head"><div class="t-job">{ui.e(t.job_number)}<span>{ui.e(util.nn(t.project) or "")}</span></div>'
            f'<div>{urgent} {ui.chip(t.status) if kind in ("working", "waiting") else ""}</div></div>'
            f'<div class="t-name">{ui.step_badge(util.nn(t.step), step_names.get(util.nn(t.step)))}{ui.e(t.task)} <span class="serial">{util.task_code(t.id)}</span></div>'
            f'<div class="t-meta">{ui.e(t.department)} · {due}{prio}'
            + (f' · Estimated {float(hours):g} h' if hours and kind != "working" else "")
            + (f' · {ui.e(t.people)}' if t.people else ' · Nobody assigned') + '</div>'
            + (f'<p class="t-wait"><b>Waiting for:</b> {ui.e(", ".join(waiting))}</p>' if waiting else "")
            + (f'<div class="t-meta"><b>Makes:</b> {ui.e(makes)}</div>' if makes else ""),
            unsafe_allow_html=True)
        if kind == "working":
            ui.timer(t.elapsed_seconds, t.estimated_hours, t.status, bool(t.running))
        if can_open(t) and st.button("Open", key=f"sb_open_{kind}_{t.id}", icon=":material/open_in_new:"):
            go(t)


def lane(kind: str, title: str, note: str, empty: tuple[str, str] | None) -> None:
    df = lists[kind]
    if df.empty and empty is None:
        return
    st.html(f'<p class="sec">{title} ({len(df)})</p>' + (f'<p class="section-note">{note}</p>' if note else ""))
    if df.empty:
        ui.empty_state(*empty)
        return
    for t in df.head(shown[kind]).itertuples():
        card(t, kind)
    if len(df) > shown[kind]:
        st.html(f'<div class="il-more">Showing {shown[kind]} of {len(df)}, in the order to work them.</div>')
        st.button(f"Show {min(STEP, len(df) - shown[kind])} more", key=f"sb_more_{kind}", on_click=_more, args=(kind, shown[kind] + STEP))


lane("working", "Working now", "", ("Nothing is running here", "Tasks appear here while someone has them started or paused."))
lane("next_up", "Next up", "Ready to start, most urgent first.", ("Nothing is waiting to start", "No task at this station is ready to start."))
lane("waiting", "Waiting", "These wait for an earlier task, or someone reported a problem.", None)
lane("unplaced", "No station chosen yet",
     "Tasks of this station's department that were not given a station. Any station of the department can take them: choose one in Edit task.", None)
