from datetime import date

import streamlit as st

from merp import auth, db, services, ui, util

user = auth.current_user()
st.title("My tasks")

tasks = db.df("""
    SELECT t.id, j.job_number, j.title AS job, j.priority, t.sequence, t.name, t.description,
           d.name AS department, t.status, t.start_date, t.due_date, t.estimated_hours,
           EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid) AS mine,
           (SELECT string_agg(e.full_name, ', ') FROM task_assignments a
              JOIN employees e ON e.id = a.employee_id WHERE a.task_id = t.id) AS team
    FROM tasks t
    JOIN jobs j ON j.id = t.job_id
    JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled'
      AND (EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid)
           OR (t.department_id = :dept
               AND NOT EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id)))
    ORDER BY CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             t.due_date NULLS LAST, j.id, t.sequence""",
    uid=user["id"], dept=user["department_id"])

is_mine = tasks["mine"].astype(bool)  # an empty result has an untyped column
mine = tasks[is_mine]
queue = tasks[~is_mine]
active = int((mine["status"] == "in_progress").sum())
st.caption(f"{len(mine)} assigned to you" + (f", {active} in progress" if active else "") + ".")


def card(t, is_queue: bool):
    due_val = util.nn(t.due_date)
    late = due_val is not None and due_val < date.today()
    due = ("No due date" if due_val is None
           else f'<span class="{"late" if late else ""}">{"Late: was due" if late else "Due"} {due_val:%b %d}</span>')
    urgent = '<span class="t-urgent">URGENT</span>' if t.priority == "urgent" else ""
    prio = "" if t.priority in ("normal", "urgent") else f" · {ui.PRIORITY_LABEL[t.priority]} priority"
    team_txt, desc_txt = util.nn(t.team), util.nn(t.description)
    team = f" · With {ui.e(team_txt)}" if team_txt else ""
    kind = "queue" if is_queue else t.status
    tm = db.df("""SELECT tm.id, m.name, m.unit, tm.qty_required, m.stock_qty
                  FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
                  WHERE tm.task_id = :t ORDER BY m.name""", t=t.id)

    with st.container(key=f"ticket-{kind}-{t.id}"):
        mats = "".join(
            f'<li><span>{ui.e(r.name)}</span><span class="{"short" if r.stock_qty < r.qty_required else ""}">'
            f'{float(r.qty_required):g} {ui.e(r.unit)}'
            f'{" · only " + format(float(r.stock_qty), "g") + " in stock" if r.stock_qty < r.qty_required else ""}</span></li>'
            for r in tm.itertuples())
        st.markdown(
            f'<div class="t-head"><div class="t-job">{ui.e(t.job_number)}<span>{ui.e(t.job)}</span></div>'
            f'<div>{urgent} {"" if is_queue else ui.chip(t.status)}</div></div>'
            f'<div class="t-name">{ui.e(t.name)}</div>'
            f'<div class="t-meta">{ui.e(t.department)} · {due}{prio}{team}</div>'
            + (f'<p>{ui.e(desc_txt)}</p>' if desc_txt else "")
            + (f'<ul class="t-mats">{mats}</ul>' if mats else ""),
            unsafe_allow_html=True)

        if is_queue:
            if st.button("Claim this task", key=f"claim_{t.id}", type="primary", width="stretch"):
                services.claim_task(t.id, user["id"])
                st.rerun()
            return
        cols = iter(st.columns(3))
        if t.status in ("pending", "blocked") and next(cols).button(
                "Start", key=f"start_{t.id}", type="primary", icon=":material/play_arrow:", width="stretch"):
            services.set_task_status(t.id, "in_progress")
            st.rerun()
        with next(cols).popover("Finish task", icon=":material/check_circle:", width="stretch",
                                key=f"finish-{'primary' if t.status == 'in_progress' else 'plain'}-{t.id}"):
            st.caption("Confirm the material you actually used. It is taken out of stock.")
            usage = {int(r.id): st.number_input(f"{r.name} ({r.unit})", min_value=0.0,
                                                  value=float(r.qty_required), step=1.0, format="%.3f",
                                                  key=f"used_{t.id}_{r.id}")
                     for r in tm.itertuples()}
            if st.button("Mark as done", key=f"done_{t.id}", type="primary", width="stretch"):
                services.complete_task(t.id, usage)
                st.rerun()
        if t.status != "blocked" and next(cols).button(
                "Report a problem", key=f"block_{t.id}", icon=":material/block:", width="stretch"):
            services.set_task_status(t.id, "blocked")
            st.rerun()


if mine.empty:
    st.info("Nothing is assigned to you right now. Check the department queue below or ask your supervisor.")
for t in mine.itertuples():
    card(t, is_queue=False)

if user["department_id"] is not None:
    st.subheader(f"Department queue ({len(queue)})")
    st.caption("Unassigned tasks in your department. Claim one to add it to your list.")
    if queue.empty:
        st.caption("The queue is empty.")
    for t in queue.itertuples():
        card(t, is_queue=True)
elif user["role"] == "operator":
    st.warning("You are not in a department yet. Ask an administrator to set it so your queue shows tasks.")
