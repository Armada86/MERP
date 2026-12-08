"""In-app notifications for administrators and supervisors: a task reported as blocked, a task that became late, stock that ran low or below zero,
and somebody left on a task's clock for too long. Written where the event happens (services) or by sync() for what only time makes true;
read on the Notifications page; the menu shows how many a person has not read yet. Nobody is told by e-mail or phone."""
from datetime import date

import pandas as pd
import streamlit as st
from sqlalchemy import text

from . import db

OFFICE = ("admin", "supervisor")      # the roles that get notifications
LONG_RUN_HOURS = 12                   # somebody on a task's clock for longer than this probably forgot to stop it
SHOW_DAYS = 30


def notify(conn, kind: str, title: str, body: str | None = None, *, job_id=None, task_id=None, material_id=None, dedupe_key: str | None = None) -> None:
    """Write one notification inside the caller's transaction. With a dedupe_key the same event is written only once."""
    conn.execute(text("INSERT INTO notifications (kind, title, body, job_id, task_id, material_id, dedupe_key) "
                      "VALUES (:k, :t, :b, :j, :ta, :m, :d) ON CONFLICT (dedupe_key) DO NOTHING"),
                 {"k": kind, "t": title, "b": body, "j": job_id, "ta": task_id, "m": material_id, "d": dedupe_key})


_LATE = """SELECT t.id AS task_id, j.id AS job_id, t.name, j.job_number, d.name AS dept, t.due_date
           FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
           WHERE t.status <> 'completed' AND j.status <> 'cancelled' AND t.due_date < :today
             AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.dedupe_key = 'late:' || t.id || ':' || t.due_date)"""
_LONG = """SELECT e.id AS entry_id, t.id AS task_id, j.id AS job_id, t.name, j.job_number, COALESCE(p.full_name, 'Someone') AS who,
                  EXTRACT(EPOCH FROM now() - e.started_at) / 3600 AS hours
           FROM time_entries e JOIN tasks t ON t.id = e.task_id JOIN jobs j ON j.id = t.job_id LEFT JOIN employees p ON p.id = e.employee_id
           WHERE e.ended_at IS NULL AND e.started_at < now() - make_interval(hours => :h)
             AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.dedupe_key = 'long:' || e.id)"""


def sync(today: date) -> int:
    """Tell about tasks that are late (once each) and people left on the clock too long (once each). It reads first and writes only when there is
    something new: a write wakes every open page. Returns how many were written."""
    late = db.df_fresh(_LATE, today=today)
    long = db.df_fresh(_LONG, h=LONG_RUN_HOURS)
    if late.empty and long.empty:
        return 0
    with db.get_engine().begin() as conn:
        for r in late.itertuples():
            notify(conn, "late", f"Late: {r.name} ({r.job_number or 'job'})", f"Was due {r.due_date:%b %d} · {r.dept}",
                   job_id=int(r.job_id), task_id=int(r.task_id), dedupe_key=f"late:{r.task_id}:{r.due_date}")
        for r in long.itertuples():
            notify(conn, "long_run", f"{r.who} has been on {r.name} ({r.job_number or 'job'}) for {r.hours:.0f} hours",
                   "Still on the clock. They may have forgotten to stop it: open the job and pause the task if so.",
                   job_id=int(r.job_id), task_id=int(r.task_id), dedupe_key=f"long:{r.entry_id}")
    return len(late) + len(long)


@st.cache_data(ttl=60, show_spinner=False)
def sync_throttled(day: str) -> int:
    """sync(), at most once a minute per server (it runs on every page load of an administrator or supervisor)."""
    return sync(date.fromisoformat(day))


def unread_count(employee_id: int) -> int:
    return int(db.scalar("""SELECT COUNT(*) FROM notifications n
                            WHERE n.created_at > now() - make_interval(days => :d)
                              AND NOT EXISTS (SELECT 1 FROM notification_reads r WHERE r.notification_id = n.id AND r.employee_id = :e)""",
                         d=SHOW_DAYS, e=employee_id) or 0)


def recent(employee_id: int, limit: int = 200) -> pd.DataFrame:
    return db.df_fresh("""SELECT n.id, n.created_at, n.kind, n.title, n.body, n.job_id, n.material_id,
                                 EXISTS (SELECT 1 FROM notification_reads r WHERE r.notification_id = n.id AND r.employee_id = :e) AS is_read
                          FROM notifications n WHERE n.created_at > now() - make_interval(days => :d)
                          ORDER BY n.created_at DESC, n.id DESC LIMIT :n""", e=employee_id, d=SHOW_DAYS, n=limit)


def mark_read(notification_id: int, employee_id: int) -> None:
    db.run("INSERT INTO notification_reads (notification_id, employee_id) VALUES (:n, :e) ON CONFLICT DO NOTHING", n=notification_id, e=employee_id)


def mark_all_read(employee_id: int) -> None:
    db.run("""INSERT INTO notification_reads (notification_id, employee_id)
              SELECT n.id, :e FROM notifications n WHERE n.created_at > now() - make_interval(days => :d)
              ON CONFLICT DO NOTHING""", e=employee_id, d=SHOW_DAYS)
