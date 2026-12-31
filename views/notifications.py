"""Notifications (administrators and supervisors): blocked tasks, late tasks, low or negative stock, people left on the clock too long.
The menu shows how many are not read yet. Written by merp/notifications.py."""
import streamlit as st

from merp import auth, notifications, util
from screens import ui

user = auth.current_user()
if user["role"] not in notifications.OFFICE:
    st.error("Notifications are for administrators and supervisors.")
    st.stop()

st.title("Notifications")
st.caption(f"What needs a look: tasks reported as blocked, tasks that became late, stock that ran low or below zero, and people left on a task's clock for "
           f"more than {notifications.LONG_RUN_HOURS} hours. The last {notifications.SHOW_DAYS} days.")

KINDS = {"blocked": ("Blocked", "chip-blocked"), "late": ("Late", "chip-blocked"), "low_stock": ("Low stock", "chip-paused"),
         "negative_stock": ("Below zero", "chip-blocked"), "long_run": ("Long run", "chip-in_progress")}
ss = st.session_state


def _open(note_id: int, job_id, material_id) -> None:
    """Mark it read and go to the job or material it is about (the page change happens after the list, see below)."""
    notifications.mark_read(note_id, user["id"])
    if job_id:
        ui.open_item("job", int(job_id))
        ss["_goto"] = "views/jobs.py"
    elif material_id:
        ui.open_item("mat", int(material_id))
        ss["_goto"] = "views/materials.py"


rows = notifications.recent(user["id"])
unread = int((~rows["is_read"]).sum())
a, b = st.columns([3, 1], vertical_alignment="center")
a.caption(f"{unread} not read yet, {len(rows)} in all.")
b.button("Mark all as read", key="notif_all", icon=":material/done_all:", width="stretch", disabled=not unread,
         on_click=notifications.mark_all_read, args=(user["id"],))

if rows.empty:
    ui.empty_state("Nothing to report", "A blocked or late task, or stock that runs low, shows up here.")
def _id(v):
    """A missing id comes out of the table as NaN, which counts as true: turn it into None."""
    return None if v is None or v != v else int(v)


for r in rows.itertuples():
    job_id, material_id = _id(r.job_id), _id(r.material_id)
    label, chip = KINDS.get(r.kind, (r.kind, "chip-pending"))
    when = util.local(r.created_at).strftime("%b %d, %H:%M")
    with st.container(border=True, key=f"notif-{'read' if r.is_read else 'unread'}-{r.id}"):
        st.html(f'<span class="chip {chip}">{ui.e(label)}</span> &nbsp; <span class="il-sub">{ui.e(when)}</span>'
                f'<div style="margin-top:.25rem;font-weight:{"500" if r.is_read else "700"}">{"" if r.is_read else "● "}{ui.e(r.title)}</div>'
                + (f'<div class="il-sub">{ui.e(r.body)}</div>' if r.body else ""))
        c1, c2, _ = st.columns([1, 1, 3])
        if job_id or material_id:
            c1.button("Open job" if job_id else "Open material", key=f"notif_open_{r.id}", icon=":material/open_in_new:", width="stretch",
                      on_click=_open, args=(int(r.id), job_id, material_id))
        if not r.is_read:
            c2.button("Mark as read", key=f"notif_read_{r.id}", width="stretch", on_click=notifications.mark_read, args=(int(r.id), user["id"]))

if goto := ss.pop("_goto", None):
    st.switch_page(goto)
