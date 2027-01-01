import pandas as pd
import streamlit as st

from merp import services, util
from screens import shop_layout_ui, ui
from merp.queries import overview as overview_q

st.title("Overview")
st.caption("What needs attention and where every open job stands.")

jobs = overview_q.jobs_summary()
tasks = overview_q.task_states()
overdue = overview_q.overdue_tasks()
unassigned = overview_q.unassigned_tasks()
low = overview_q.low_stock()

has_tasks = jobs["tasks"] > 0
count = lambda s: int(((jobs["status"] == s) & has_tasks).sum())   # a job with no tasks yet is not "not started"
open_jobs = int(jobs["status"].isin(["pending", "in_progress"]).sum())
ui.tile_row([
    ("Not started", count("pending"), f"of {open_jobs} open", "var(--steel)", "var(--muted)", "jobs"),
    ("In progress", count("in_progress"), f"of {open_jobs} open", "var(--bronze)", "var(--muted)", "#ov-floor"),
    ("Late tasks", len(overdue), "Check" if len(overdue) else "None", "var(--oxide)" if len(overdue) else "var(--line)",
     "var(--oxide)" if len(overdue) else "var(--muted)", "#ov-attention" if (len(overdue) or len(unassigned) or len(low)) else None),
    ("Low stock", len(low), "Reorder" if len(low) else "OK", "var(--purple)" if len(low) else "var(--line)",
     "var(--purple)" if len(low) else "var(--muted)", "materials"),
])


# ------------------------------------------------------------------ the shop floor plan
st.html('<p class="sec">Shop floor</p>')
shop_layout_ui.overview_plan()


def go_job(job_id: int) -> None:
    ui.open_item("job", int(job_id))
    st.switch_page("views/jobs.py")


# ------------------------------------------------------------------ needs attention
if len(overdue) or len(unassigned) or len(low):
    st.html('<p class="sec" id="ov-attention">Needs attention</p>')
    task_cols = [ui.Col("Job", "job_number", width="0.8fr"), ui.Col("Task", "task", width="1.6fr"),
                 ui.Col("Department", "department", width="1fr"),
                 ui.Col("Due", "due_date", kind="html", width="0.9fr",
                        fmt=lambda r: "" if pd.isna(r["due_date"]) else
                        f'<span class="{"late" if r["due_date"] < util.today() else ""}">{r["due_date"]:%b %d}</span>')]
    for title, df, key, why in [
            ("Late tasks", overdue, "ov_late", "Past their due date and not finished."),
            ("Not assigned to anyone", unassigned, "ov_free", "Nobody is on these yet. Open the job to assign someone.")]:
        if df.empty:
            continue
        st.html(f'<p class="section-note"><b>{title} ({len(df)})</b> · {why}</p>')
        hit = ui.item_list(key, df.head(5), df["job_id"].head(5), task_cols, ("", ""), search=False)
        if len(df) > 5:
            st.caption(f"and {len(df) - 5} more. Open Jobs & tasks to see them all.")
        if hit is not None:
            go_job(hit)
    if not low.empty:
        st.html(f'<p class="section-note"><b>Low stock ({len(low)})</b> · At or below the reorder level.</p>')
        hit = ui.item_list("ov_low", low.head(5), low["id"].head(5), [
            ui.Col("Material", "name", width="2fr"),
            ui.Col("In stock", kind="html", width="1fr",
                   fmt=lambda r: f'{float(r["stock_qty"]):g} {ui.e(r["unit"])}'),
            ui.Col("Reorder at", kind="html", width="1fr", fmt=lambda r: f'{float(r["reorder_level"]):g} {ui.e(r["unit"])}')],
            ("", ""), search=False)
        if hit is not None:
            ui.open_item("mat", int(hit))
            st.switch_page("views/materials.py")

# ------------------------------------------------------------------ floor
st.html('<p class="sec" id="ov-floor">In progress</p>')
floor = services.task_rows("t.status IN ('in_progress', 'paused')")
if floor.empty:
    ui.empty_state("Nothing is running", "Tasks appear here while an operator has them started or paused.")
else:
    ui.task_list(floor)

# ------------------------------------------------------------------ open jobs
st.html('<p class="sec">Open jobs</p>')
active = jobs[jobs["status"].isin(["pending", "in_progress"])]


job_cols = ui.job_columns()
hit = ui.item_list("ov_jobs", active, active["id"], job_cols,
                   ("No open jobs", "Add a job on the Jobs & tasks page to see it here."), priority=active["priority"])
if hit is not None:
    go_job(hit)

# ------------------------------------------------------------------ departments
st.html('<p class="sec">Open tasks by department</p>')
open_tasks = tasks[tasks["status"] != "completed"].assign(
    state=lambda d: [ui.plan_state(st, bool(late)) for st, late in zip(d["status"], d["late"])])
if open_tasks.empty:
    ui.empty_state("No open tasks", "Tasks you add to jobs show up here by department.")
else:
    counts = open_tasks.groupby(["department", "state"]).size()
    rows = []
    rank = {k: n for n, (k, _, _) in enumerate(ui.PLAN_STATES)}

    def seriousness(dept):
        """Departments in the order of the legend: the one with the most serious state first; then the one with more tasks in that state, then more tasks, then name."""
        mine = {k: int(n) for (d, k), n in counts.items() if d == dept}
        top = min(mine, key=rank.get)
        return (rank[top], -mine[top], -sum(mine.values()), dept)

    for dept in sorted(open_tasks["department"].unique(), key=seriousness):
        segs = "".join(
            f'<b class="k-{k}" style="flex:{int(counts[(dept, k)])} 0 0;background:{c}" title="{ui.e(label)}: {int(counts[(dept, k)])}">{int(counts[(dept, k)])}</b>'
            for k, label, c in ui.PLAN_STATES if (dept, k) in counts.index)
        rows.append(f'<div class="dept-row"><div>{ui.e(dept)}</div><div class="stack">{segs}</div></div>')   # always the full width, shared by the tasks
    st.html("".join(rows) + '<div class="legend">' + "".join(
        f'<span class="keyl"><i style="background:{c}"></i>{ui.e(label)}</span>' for _, label, c in ui.PLAN_STATES) + "</div>")
