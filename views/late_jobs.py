import streamlit as st

from merp import auth, boards, util
from screens import ui

auth.current_user()
st.title("Late jobs")
st.caption("What is late, what is likely to be late soon, and what is blocked. Tap a job to open it.")

view = boards.late_view()
late, risk, blocked, by_dept = view["late"], view["at_risk"], view["blocked"], view["by_dept"]
late_tasks = int(by_dept["tasks"].sum()) if not by_dept.empty else 0
ui.tile_row([
    ("Late jobs", len(late), "Check" if len(late) else "None", "var(--oxide)" if len(late) else "var(--line)", "var(--oxide)" if len(late) else "var(--muted)"),
    ("At risk", len(risk), f"due within {boards.AT_RISK_DAYS} days" if len(risk) else "None", "var(--bronze)" if len(risk) else "var(--line)", "var(--muted)"),
    ("Late tasks", late_tasks, "in open jobs", "var(--oxide)" if late_tasks else "var(--line)", "var(--muted)"),
    ("Blocked", len(blocked), "reported as a problem" if len(blocked) else "None", "var(--purple)" if len(blocked) else "var(--line)", "var(--muted)"),
])


def go_job(job_id: int) -> None:
    ui.open_item("job", int(job_id))
    st.switch_page("views/jobs.py")


def days(n: int) -> str:
    return f'<span class="late">{n} day{"" if n == 1 else "s"} late</span>'


def due(r) -> str:
    return "No due date" if r["due_date"] is None or r["due_date"] != r["due_date"] else f'{r["due_date"]:%b %d, %Y}'


def done(r) -> str:
    return ui.temper_bar(round(r["done"] * 100), 100) + f'<div class="il-sub">{round(r["done"] * 100)}% of the estimated hours</div>'


if not by_dept.empty:
    st.html('<p class="sec">Late tasks by department</p>')
    ui.tile_row([(r.department, int(r.tasks), f"in {int(r.jobs)} job{'' if int(r.jobs) == 1 else 's'}", "var(--oxide)", "var(--muted)")
                 for r in by_dept.head(6).itertuples()])
    if len(by_dept) > 6:
        st.caption(f"and {len(by_dept) - 6} more departments.")

st.html(f'<p class="sec">Late jobs ({len(late)})</p><p class="section-note">Past the job\'s due date, or an open task is past its own. The most days late first.</p>')
late_cols = [ui.Col("Job", "job_number", width="0.9fr"), ui.Col("Project", "project", width="1.2fr"),
             ui.Col("How late", kind="html", fmt=lambda r: days(int(r["days_late"])), width="0.9fr"),
             ui.Col("Due", kind="html", fmt=due, width="0.9fr", mobile=False),
             ui.Col("Late tasks", "late_tasks", kind="num", fmt="{:g}", width="0.7fr"),
             ui.Col("Held up in", "held_up", width="1.6fr"),
             ui.Col("Done", kind="html", fmt=done, width="1.2fr", wide=True)]
hit = ui.item_list("lj_late", late, late["id"], late_cols, ("Nothing is late", "No open job is past its due date, and no open task is past its own."),
                   priority=late["priority"])
if hit is not None:
    go_job(hit)

st.html(f'<p class="sec">At risk ({len(risk)})</p><p class="section-note">Not late yet, but due within {boards.AT_RISK_DAYS} days with less than half '
        'of the estimated hours done.</p>')
risk_cols = [ui.Col("Job", "job_number", width="0.9fr"), ui.Col("Project", "project", width="1.2fr"),
             ui.Col("Due", kind="html", fmt=due, width="0.9fr"),
             ui.Col("Why", "reason", width="2.4fr", wide=True),
             ui.Col("Done", kind="html", fmt=done, width="1.2fr", wide=True)]
hit = ui.item_list("lj_risk", risk, risk["id"], risk_cols, ("Nothing is at risk", "No open job is close to its due date with little done."),
                   priority=risk["priority"])
if hit is not None:
    go_job(hit)

st.html(f'<p class="sec">Blocked tasks ({len(blocked)})</p><p class="section-note">Someone reported a problem. Open the job to see the task and restart it.</p>')
blocked_cols = [ui.Col("Job", "job_number", width="0.9fr"), ui.Col("Task", "task", width="1.6fr"), ui.Col("Department", "department", width="1fr"),
                ui.Col("Station", "station", width="1fr", mobile=False),
                ui.Col("Due", kind="html", width="0.9fr",
                       fmt=lambda r: "" if r["due_date"] is None or r["due_date"] != r["due_date"] else
                       f'<span class="{"late" if r["due_date"] < util.today() else ""}">{r["due_date"]:%b %d}</span>')]
hit = ui.item_list("lj_blocked", blocked, blocked["job_id"], blocked_cols, ("No blocked tasks", "A task someone reports as a problem appears here."), search=False)
if hit is not None:
    go_job(hit)
