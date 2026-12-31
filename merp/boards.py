"""The Station board (one station's queue, in the order to work it) and the Late jobs view (what is late, what is likely to be, what is blocked).
Both only read: the rules are here so they can be tested, the pages (views/station_board.py, views/late_jobs.py) only draw them."""
from __future__ import annotations

import pandas as pd

from merp import db, shop_layout_ui, util

AT_RISK_DAYS = 7           # a job due within this many days counts as at risk when less than AT_RISK_DONE of its estimated hours are done
AT_RISK_DONE = 0.5
_PRIORITY = "CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END"
_WAITING_ON = """COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites q JOIN tasks pt ON pt.id = q.prerequisite_id
                           WHERE q.task_id = t.id AND pt.status <> 'completed'), '{}')"""
_PEOPLE = """COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name) FROM task_assignments a JOIN employees e ON e.id = a.employee_id
                      WHERE a.task_id = t.id), '')"""


# ------------------------------------------------------------------------------------------------------------------- station board
def station_tasks(station_id: str) -> dict[str, pd.DataFrame]:
    """The open tasks of one station, in four lists, each in the order to work them (priority, then due date, then job, then the task's place in the job):
    working (started or paused), next_up (not started and nothing to wait for), waiting (waits for an earlier task, or was reported blocked) and
    unplaced (tasks of the station's department or departments that have no station chosen yet, so any station of the department could take them).
    A task with a station belongs to that station only; one whose station was taken out of its department counts as having none (like the plan on the Overview)."""
    links = shop_layout_ui.station_departments()
    depts = links.get(station_id, [])
    empty = {k: pd.DataFrame() for k in ("working", "next_up", "waiting", "unplaced")}
    if not depts:
        return empty
    d = db.df(f"""
        SELECT t.id, t.job_id, t.sequence, t.name AS task, t.status, t.step, t.station_id, t.department_id, d.name AS department, t.due_date, t.estimated_hours,
               (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
               (t.run_started_at IS NOT NULL) AS running, j.job_number, p.name AS project, j.priority,
               {_WAITING_ON} AS waiting_on, {_PEOPLE} AS people,
               COALESCE((SELECT array_agg(a.employee_id) FROM task_assignments a WHERE a.task_id = t.id), '{{}}') AS assignee_ids
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id LEFT JOIN projects p ON p.id = j.project_id
        WHERE t.status <> 'completed' AND j.status <> 'cancelled' AND t.department_id = ANY(:depts)
        ORDER BY CASE t.status WHEN 'in_progress' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END, {_PRIORITY}, t.due_date NULLS LAST, j.id, t.sequence""",
        depts=[int(x) for x in depts])
    if d.empty:
        return empty
    known = {dep: {sid for sid, ds in links.items() if dep in ds} for dep in depts}
    here = d["station_id"] == station_id
    none_chosen = pd.Series([pd.isna(r.station_id) or r.station_id not in known[int(r.department_id)] for r in d.itertuples()], index=d.index)
    mine, loose = d[here], d[none_chosen & ~here]
    waits = mine["waiting_on"].map(len) > 0
    started = mine["status"].isin(["in_progress", "paused"])
    return {"working": mine[started], "next_up": mine[~started & ~waits & (mine["status"] == "pending")],
            "waiting": mine[~started & (waits | (mine["status"] == "blocked"))], "unplaced": loose}


def station_summary(lists: dict[str, pd.DataFrame]) -> dict:
    """The numbers on the tiles of the Station board: tasks working, next up (with their estimated hours), waiting, and late among all of the station's tasks."""
    mine = pd.concat([lists["working"], lists["next_up"], lists["waiting"]]) if any(len(v) for k, v in lists.items() if k != "unplaced") else pd.DataFrame()
    today = util.today()
    late = 0 if mine.empty else int(sum(1 for x in mine["due_date"] if pd.notna(x) and x < today))
    hours = 0.0 if lists["next_up"].empty else float(pd.to_numeric(lists["next_up"]["estimated_hours"], errors="coerce").fillna(0).sum())
    return {"working": len(lists["working"]), "next_up": len(lists["next_up"]), "waiting": len(lists["waiting"]), "late": late,
            "unplaced": len(lists["unplaced"]), "next_hours": hours}


# ------------------------------------------------------------------------------------------------------------------- late jobs
def late_view() -> dict[str, pd.DataFrame]:
    """What the Late jobs page shows, as three tables: late (jobs past their due date, or with an open task past its due date), at_risk (jobs that are not late
    yet but are due within AT_RISK_DAYS with less than AT_RISK_DONE of their estimated hours done) and blocked (tasks someone reported as blocked), plus
    by_dept (open late tasks per department). A job in the late table is not repeated in at_risk. (A task waits only for tasks of its own job, so a job
    with a task that waits for a late one is already late: there is no separate "waits for a late task" rule.)
    The columns of late and at_risk: id, job_number, project, customer, priority, due_date, late_tasks, days_late, held_up (where the late tasks are),
    done (0 to 1) and, for at_risk, reason."""
    today = util.today()
    jobs = db.df("""
        SELECT j.id, j.job_number, p.name AS project, c.name AS customer, j.priority, j.due_date, COUNT(t.id) AS tasks,
               COUNT(t.id) FILTER (WHERE t.status = 'completed') AS done_tasks,
               COUNT(t.id) FILTER (WHERE t.status <> 'completed' AND t.due_date < :today) AS late_tasks,
               MIN(t.due_date) FILTER (WHERE t.status <> 'completed' AND t.due_date < :today) AS oldest_late,
               COALESCE(SUM(t.estimated_hours), 0)::float8 AS hours_total,
               COALESCE(SUM(CASE WHEN t.status = 'completed' THEN t.estimated_hours
                                 ELSE LEAST(COALESCE(t.estimated_hours, 0), (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0)) / 3600.0) END), 0)::float8 AS hours_done
        FROM jobs j LEFT JOIN tasks t ON t.job_id = j.id LEFT JOIN projects p ON p.id = j.project_id LEFT JOIN customers c ON c.id = p.customer_id
        WHERE j.status IN ('pending', 'in_progress')
        GROUP BY j.id, p.name, c.name""", today=today)
    tasks = db.df(f"""
        SELECT t.id, t.job_id, t.sequence, t.name AS task, t.status, t.station_id, t.due_date, d.name AS department, j.job_number, p.name AS project,
               COALESCE(t.due_date < :today, false) AS late, {_WAITING_ON} AS waiting_on, {_PEOPLE} AS people
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id LEFT JOIN projects p ON p.id = j.project_id
        WHERE t.status <> 'completed' AND j.status IN ('pending', 'in_progress')
          AND (t.due_date < :today OR t.status = 'blocked')
        ORDER BY t.due_date NULLS LAST, j.id, t.sequence""", today=today)
    names = shop_layout_ui.all_stations()
    jobs["done"] = [(r.hours_done / r.hours_total) if r.hours_total > 0 else ((r.done_tasks / r.tasks) if r.tasks else 0.0) for r in jobs.itertuples()]
    tasks["late"] = tasks["late"].astype(bool)          # an empty result has an untyped column, which pandas would read as a list of column names
    by_job_late = {j: g for j, g in tasks[tasks["late"]].groupby("job_id")}

    def held_up(job_id) -> str:
        g = by_job_late.get(job_id)
        if g is None:
            return ""
        counts: dict[str, int] = {}
        for r in g.itertuples():
            label = r.department + (f" · {names[r.station_id]}" if pd.notna(r.station_id) and r.station_id in names else "")
            counts[label] = counts.get(label, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return ", ".join(f"{k} ({n})" for k, n in top[:3]) + (f" and {len(top) - 3} more" if len(top) > 3 else "")

    rows = []
    for r in jobs.itertuples():
        late_by = [(today - x).days for x in (r.due_date if pd.notna(r.due_date) else None, r.oldest_late if pd.notna(r.oldest_late) else None)
                   if x is not None and x < today]
        row = {"id": int(r.id), "job_number": r.job_number, "project": r.project or "", "customer": r.customer or "", "priority": r.priority,
               "due_date": r.due_date, "late_tasks": int(r.late_tasks), "days_late": max(late_by) if late_by else 0, "held_up": held_up(r.id), "done": float(r.done)}
        if late_by:
            rows.append(row | {"reason": ""})
            continue
        if pd.notna(r.due_date) and (r.due_date - today).days <= AT_RISK_DAYS and r.done < AT_RISK_DONE:
            left = (r.due_date - today).days
            rows.append(row | {"reason": f"Due {'today' if left == 0 else 'tomorrow' if left == 1 else f'in {left} days'} and only {round(r.done * 100)}% of the hours are done"})
    cols = ["id", "job_number", "project", "customer", "priority", "due_date", "late_tasks", "days_late", "held_up", "done", "reason"]
    out = pd.DataFrame(rows, columns=cols)
    is_late = out["days_late"] > 0
    prio = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
    late = out[is_late].assign(_p=lambda d: d["priority"].map(prio)).sort_values(["days_late", "_p", "job_number"], ascending=[False, True, True]).drop(columns="_p")
    risk = out[~is_late].assign(_p=lambda d: d["priority"].map(prio)).sort_values(["_p", "due_date", "job_number"], na_position="last").drop(columns="_p")
    late_tasks = tasks[tasks["late"]]
    by_dept = (late_tasks.groupby("department").agg(tasks=("id", "count"), jobs=("job_id", "nunique")).reset_index()
               .sort_values(["tasks", "department"], ascending=[False, True]) if not late_tasks.empty else pd.DataFrame(columns=["department", "tasks", "jobs"]))
    blocked = tasks[tasks["status"] == "blocked"].assign(station=lambda d: [names.get(x, "") if pd.notna(x) else "" for x in d["station_id"]])
    return {"late": late.reset_index(drop=True), "at_risk": risk.reset_index(drop=True), "blocked": blocked.reset_index(drop=True), "by_dept": by_dept.reset_index(drop=True)}
