"""Who may do what, checked in the logic layer as well as on the pages.

The pages already hide a button from a role that may not press it. This is the second lock: the function that does the work refuses too, so one slip in a
page (a wrong `if`, a new button) cannot let the wrong role delete a job, change the setups or void a label.

Who is acting:
  - the person named by `by` (an employee id), looked up in the database now, so a role that was changed a minute ago counts; or else
  - the person signed in to this browser session; or else
  - nobody (a test, a migration, a script): the call is the application's own and is allowed.
A person who is switched off, or who does not exist, is refused whatever the action."""
from __future__ import annotations

import functools
import inspect
import logging

from merp import db

log = logging.getLogger(__name__)

ADMIN = frozenset({"admin"})
OFFICE = frozenset({"admin", "supervisor"})

# action -> the roles that may do it (the keys read like the audit log's actions)
ACTIONS: dict[str, frozenset] = {
    # jobs and tasks
    "job.delete": ADMIN, "job.cancel": ADMIN, "job.reopen": ADMIN, "task.reopen": ADMIN,
    "task.delete": OFFICE, "scope.delete": OFFICE,
    "drawing.change": OFFICE,             # (anybody signed in may open a drawing)
    # labels and parts
    "label.void": ADMIN, "item.erase_history": ADMIN, "item.delete": OFFICE,
    # setups: steps, roles, departments of steps and people, stations, cutting rules, materials
    "setup.steps": ADMIN, "setup.people": ADMIN, "setup.stations": ADMIN, "setup.rules": ADMIN, "setup.materials": ADMIN,
    # accounts and the backup
    "account.password": ADMIN, "account.manage": ADMIN, "backup.download": ADMIN,
}


def actor(by: int | None = None) -> dict | None:
    """{id, role, active} of the person acting, or None when nobody is (the application's own call)."""
    if by is None:
        try:
            from streamlit.runtime.scriptrunner import get_script_run_ctx
            if get_script_run_ctx() is None:
                return None
            import streamlit as st
            user = st.session_state.get("user")
        except Exception:                                       # (no Streamlit session at all)
            return None
        if not user:
            return None
        by = user.get("id")
        if by is None:
            return None
    row = db.df_fresh("SELECT id, role, active FROM employees WHERE id = :i", i=int(by))
    if row.empty:
        return {"id": int(by), "role": None, "active": False}
    r = row.iloc[0]
    return {"id": int(r["id"]), "role": r["role"], "active": bool(r["active"])}


def allowed(action: str, by: int | None = None) -> bool:
    who = actor(by)
    if who is None:
        return True
    return bool(who["active"]) and who["role"] in ACTIONS[action]


def require(action: str, by: int | None = None) -> None:
    """PermissionError (with a sentence for the screen) unless the person acting may do `action`. Unknown actions are a bug, so they raise KeyError."""
    roles = ACTIONS[action]
    who = actor(by)
    if who is None:
        return
    if who["active"] and who["role"] in roles:
        return
    log.warning("refused %s for employee %s (role %s, active %s)", action, who["id"], who["role"], who["active"])
    raise PermissionError("Only an administrator can do this." if roles == ADMIN else "Only the office (an administrator or a supervisor) can do this.")


def guard(action: str, by_param: str = "by"):
    """Decorator: the function runs only if the person acting may do `action`. The person is the function's `by_param` argument when it has one and it is
    given, else the signed-in person (see actor)."""
    def deco(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            by = sig.bind_partial(*args, **kwargs).arguments.get(by_param) if by_param in sig.parameters else None
            require(action, by)
            return fn(*args, **kwargs)
        return wrapper
    return deco


def require_self_or(action: str, employee_id: int) -> None:
    """For things a person may do to their own account and an administrator to anybody's (a password): refused for anyone else."""
    who = actor()
    if who is None or (who["active"] and who["id"] == int(employee_id)):
        return
    require(action)
