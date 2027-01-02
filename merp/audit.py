"""The audit log: who did what, and when. Read on the Audit log page (administrators)."""
import json

import streamlit as st
from sqlalchemy import text

from . import db

ACTION_LABEL = {
    "auth.login": "Signed in", "auth.lockout": "Account locked (wrong passwords)", "auth.password_changed": "Chose a new password",
    "auth.setup_admin": "First administrator created",
    "account.add": "Account added", "account.edit": "Account changed", "account.switch_off": "Account switched off",
    "account.activate": "Account activated", "account.unlock": "Account unlocked", "account.password_reset": "Password set by an administrator",
    "account.delete": "Account deleted",
    "employee.add": "Employee added", "employee.edit": "Employee changed", "employee.import": "Employees imported",
    "department.add": "Department added", "department.edit": "Department changed",
    "material.add": "Material added", "lot.receive": "Material received (lot)", "lot.label": "Existing stock given a lot label", "material.edit": "Material changed",
    "material_list.add": "Level, category or substrate added", "material_list.edit": "Level, category or substrate renamed",
    "material_list.delete": "Level, category or substrate deleted", "stock.adjust": "Stock adjusted",
    "drawing.add": "Drawings added", "drawing.delete": "Drawing deleted",
    "item.add": "Parts or assemblies added", "item.tree": "Assembly tree changed", "item.edit": "Part or assembly changed", "item.delete": "Part or assembly deleted",
    "task.reopen": "Finished task reopened", "task.delete": "Task deleted", "skid.void": "Skid label voided",
    "job.cancel": "Job cancelled", "job.reopen": "Job reopened", "job.delete": "Job deleted",
    "shop_layout.save": "Shop plan saved", "shop_layout.reset": "Shop plan reset to the original drawing",
    "station.add": "Station added to a department", "station.remove": "Station taken off a department", "station.steps": "Steps of a station changed",
    "step.letter": "Letter of a step changed", "step_rule.set": "Cutting step of a material set", "employee.departments": "Departments of an employee changed", "station.employees": "People of a step at a station changed",
}


def record(action: str, entity: str = "", entity_id=None, detail: dict | None = None, *, conn=None, actor: dict | None = None) -> None:
    """Write one line. The actor is the signed-in person unless given; pass conn to write inside a transaction that is already open."""
    if actor is None:
        try:
            actor = st.session_state.get("user") or {}
        except Exception:
            actor = {}
    params = dict(a=actor.get("id"), n=actor.get("full_name") or actor.get("username") or "", act=action, ent=entity,
                  eid=None if entity_id is None else str(entity_id), d=None if detail is None else json.dumps(detail, default=str))
    sql = ("INSERT INTO audit_log (actor_id, actor_name, action, entity, entity_id, detail) "
           "VALUES (:a, :n, :act, :ent, :eid, CAST(:d AS jsonb))")
    if conn is not None:
        conn.execute(text(sql), params)
    else:
        db.run(sql, **params)
