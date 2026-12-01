import streamlit as st

from merp import auth, db, services, util

user = auth.current_user()
st.title("🛠️ My Tasks")

PRIO_ICON = {"urgent": "🔥", "high": "⬆️", "normal": "", "low": "⬇️"}
STATUS_ICON = {"pending": "⚪", "in_progress": "🟡", "blocked": "🔴"}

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


def card(t, queue: bool):
    due = f" · due {t.due_date}" if util.nn(t.due_date) is not None else ""
    with st.container(border=True):
        st.markdown(f"**{STATUS_ICON[t.status]} {t.job_number} – {t.job}** {PRIO_ICON[t.priority]}  \n"
                    f"#{t.sequence} {t.name} · _{t.department}_{due}")
        if t.description:
            st.write(t.description)
        if t.team:
            st.caption(f"Team: {t.team}")
        tm = db.df("""SELECT tm.id, m.name, m.unit, tm.qty_required, m.stock_qty
                      FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
                      WHERE tm.task_id = :t ORDER BY m.name""", t=t.id)
        if not tm.empty:
            st.dataframe(tm.drop(columns="id").rename(columns={"stock_qty": "in stock"}),
                         hide_index=True, width="stretch")

        cols = st.columns(4)
        if queue:
            if cols[0].button("✋ Claim", key=f"claim_{t.id}", type="primary"):
                services.claim_task(t.id, user["id"])
                st.rerun()
            return
        if t.status in ("pending", "blocked") and cols[0].button("▶ Start", key=f"start_{t.id}"):
            services.set_task_status(t.id, "in_progress")
            st.rerun()
        if t.status != "blocked" and cols[1].button("⛔ Blocked", key=f"block_{t.id}"):
            services.set_task_status(t.id, "blocked")
            st.rerun()
        with cols[2].popover("✅ Complete"):
            st.caption("Confirm material actually used (deducted from stock).")
            usage = {int(r.id): st.number_input(f"{r.name} ({r.unit})", min_value=0.0,
                                                  value=float(r.qty_required), step=1.0, format="%.3f",
                                                  key=f"used_{t.id}_{r.id}")
                     for r in tm.itertuples()}
            if st.button("Confirm complete", key=f"done_{t.id}", type="primary"):
                services.complete_task(t.id, usage)
                st.rerun()


mine = tasks[tasks["mine"]]
queue = tasks[~tasks["mine"]]

st.subheader(f"Assigned to me ({len(mine)})")
if mine.empty:
    st.caption("Nothing assigned to you right now.")
for t in mine.itertuples():
    card(t, queue=False)

if user["department_id"] is not None:
    st.subheader(f"Department queue – unassigned ({len(queue)})")
    if queue.empty:
        st.caption("No unassigned tasks in your department.")
    for t in queue.itertuples():
        card(t, queue=True)
elif user["role"] == "operator":
    st.warning("You are not assigned to a department yet – ask an admin.")
