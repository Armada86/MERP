"""The second lock: the logic layer refuses the wrong role even when a page would let the call through."""
import pytest
from streamlit.testing.v1 import AppTest

from merp import auth, db, items, permissions, services, skid, steps
from tests import factories as f


pytestmark = pytest.mark.usefixtures("clean")


def _people():
    return {"admin": f.employee("ada", "admin"), "supervisor": f.employee("sam", "supervisor"), "operator": f.employee("omar", "operator")}


def _as_session(user_id: int, module: str, name: str, *args):
    """Call a logic function the way a page does: inside a Streamlit session where `user_id` is signed in, without passing who is acting.
    Returns 'ok' or 'refused: <sentence>'."""
    def script():
        import importlib
        import streamlit as st
        call = st.session_state["_call"]
        try:
            getattr(importlib.import_module(call[0]), call[1])(*call[2])
            st.session_state["_result"] = "ok"
        except PermissionError as e:
            st.session_state["_result"] = f"refused: {e}"
    row = db.df_fresh("SELECT id, full_name, username, role FROM employees WHERE id = :i", i=user_id).iloc[0]
    at = AppTest.from_function(script, default_timeout=60)
    at.session_state["user"] = {"id": int(row["id"]), "full_name": row["full_name"], "username": row["username"], "role": row["role"],
                                "department_id": None, "department_ids": [], "must_change": False}
    at.session_state["_call"] = (module, name, args)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at.session_state["_result"]


def test_only_an_admin_may_delete_a_job_whoever_is_named_as_acting():
    p = _people()
    j = f.job()
    for role in ("operator", "supervisor"):
        with pytest.raises(PermissionError, match="administrator"):
            services.delete_job(j, by=p[role])
    assert db.scalar("SELECT COUNT(*) FROM jobs WHERE id = :j", j=j) == 1                          # (refused: nothing was deleted)
    services.delete_job(j, by=p["admin"])
    assert db.scalar("SELECT COUNT(*) FROM jobs WHERE id = :j", j=j) == 0


def test_office_may_delete_a_task_and_a_scope_but_an_operator_may_not():
    p = _people()
    dept = f.department("Laser")
    j = f.job()
    sc = f.scope(j)
    t = f.task(j, dept, "Cut", scope=sc)
    with pytest.raises(PermissionError, match="office"):
        services.delete_task(t, by=p["operator"])
    assert _as_session(p["operator"], "merp.services", "delete_scope", sc).startswith("refused: Only the office")
    assert db.scalar("SELECT COUNT(*) FROM scopes WHERE id = :s", s=sc) == 1
    services.delete_task(t, by=p["supervisor"])
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE id = :t", t=t) == 0
    assert _as_session(p["supervisor"], "merp.services", "delete_scope", sc) == "ok"
    assert db.scalar("SELECT COUNT(*) FROM scopes WHERE id = :s", s=sc) == 0


def test_a_person_who_is_switched_off_or_unknown_is_refused_and_a_demoted_admin_is_refused_at_once():
    admin = f.employee("ada", "admin")
    ghost = f.employee("gone", "admin", active=False)
    j = f.job()
    with pytest.raises(PermissionError):
        services.delete_job(j, by=ghost)
    with pytest.raises(PermissionError):
        services.delete_job(j, by=99999)
    db.run("UPDATE employees SET role = 'supervisor' WHERE id = :i", i=admin)                       # the role is read now, not when they signed in
    with pytest.raises(PermissionError):
        services.delete_job(j, by=admin)
    assert db.scalar("SELECT COUNT(*) FROM jobs") == 1


def test_a_signed_in_session_is_checked_even_when_the_call_names_nobody():
    p = _people()
    j = f.job()
    assert _as_session(p["operator"], "merp.services", "cancel_job", j).startswith("refused: Only an administrator")
    assert _as_session(p["supervisor"], "merp.services", "reopen_job", j).startswith("refused: Only an administrator")
    assert _as_session(p["supervisor"], "merp.steps", "save_step", "Z", "Zinc").startswith("refused: Only an administrator")
    assert _as_session(p["operator"], "merp.generate", "add_rule", "A36 steel", '1/8"', "L").startswith("refused")
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) != "cancelled"
    assert db.scalar("SELECT COUNT(*) FROM process_steps WHERE letter = 'Z'") == 0
    assert _as_session(p["admin"], "merp.services", "cancel_job", j) == "ok"
    assert db.scalar("SELECT status FROM jobs WHERE id = :j", j=j) == "cancelled"
    assert _as_session(p["admin"], "merp.steps", "save_step", "Z", "Zinc") == "ok"
    assert db.scalar("SELECT COUNT(*) FROM process_steps WHERE letter = 'Z'") == 1


def test_setup_writes_are_for_an_admin_and_an_unsigned_internal_call_still_works():
    p = _people()
    d = f.department("Shop")
    for who in ("supervisor", "operator"):
        assert _as_session(p[who], "merp.steps", "set_department", "L", d).startswith("refused")
        assert _as_session(p[who], "merp.steps", "set_role", "C", "roll").startswith("refused")
        assert _as_session(p[who], "merp.steps", "set_employee_departments", p["operator"], [d]).startswith("refused")
        assert _as_session(p[who], "merp.steps", "add_station", d, "s1").startswith("refused")
        assert _as_session(p[who], "merp.generate", "delete_rule", 1).startswith("refused")
        assert _as_session(p[who], "merp.services", "create_material", "Steel", "kg", 1, 0, None, None, None, None, None, None).startswith("refused")
    assert db.scalar("SELECT department_id FROM process_steps WHERE letter = 'L'") is None
    steps.set_department("L", d)                                                                    # (no session: the application's own call)
    assert db.scalar("SELECT department_id FROM process_steps WHERE letter = 'L'") == d
    assert _as_session(p["admin"], "merp.steps", "set_department", "J", d) == "ok"


def test_a_password_is_for_oneself_or_an_administrator():
    p = _people()
    assert _as_session(p["operator"], "merp.auth", "set_password", p["supervisor"], "another long one").startswith("refused: Only an administrator")
    assert _as_session(p["operator"], "merp.auth", "set_password", p["operator"], "my own new password") == "ok"
    assert auth.verify_password("my own new password", db.scalar("SELECT password_hash FROM employees WHERE id = :i", i=p["operator"]))
    assert _as_session(p["admin"], "merp.auth", "set_password", p["supervisor"], "set by the admin") == "ok"
    auth.set_password(p["supervisor"], "no session at all")                                         # internal call
    assert auth.verify_password("no session at all", db.scalar("SELECT password_hash FROM employees WHERE id = :i", i=p["supervisor"]))


def test_only_an_admin_may_void_a_label_and_erasing_item_history_stays_admin_only():
    p = _people()
    dept = f.department("Laser")
    j = f.job()
    sc = f.scope(j)
    t = f.task(j, dept, "Cut", scope=sc)
    sid = services.save_skid(t, j, "P001 x1", p["admin"])["id"]
    with pytest.raises(PermissionError, match="administrator"):
        skid.void(sid, p["supervisor"], parts="keep")
    assert db.scalar("SELECT voided_at IS NULL FROM skids WHERE id = :s", s=sid)
    assert skid.void(sid, p["admin"], parts="keep")
    it = f.item(sc, "P009")
    with pytest.raises(PermissionError, match="office"):
        items.delete_items([it], by=p["operator"])
    with pytest.raises(ValueError, match="administrator"):
        items.delete_items([it], erase_history=True, by=p["supervisor"])
    assert items.delete_items([it], by=p["supervisor"]) == ["P009"]


def test_an_unknown_action_is_a_bug_not_a_silent_allow():
    with pytest.raises(KeyError):
        permissions.require("nobody.knows.this", f.employee("ada", "admin"))
    assert not permissions.allowed("job.delete", f.employee("op", "operator"))
    assert permissions.allowed("task.delete", f.employee("sam", "supervisor"))
    assert permissions.allowed("job.delete")                                                         # nobody acting: the application's own call


def test_every_guarded_function_is_wrapped_with_its_action():
    wrapped = {"services": ["delete_job", "cancel_job", "reopen_job", "reopen_task", "delete_task", "delete_scope", "create_material"], "skid": ["void"],
               "steps": ["set_role", "set_department", "save_step", "set_employee_departments", "add_station", "remove_station", "set_station_steps"],
               "generate": ["add_rule", "set_material_rule", "delete_rule", "rename_material"]}
    import merp
    for mod, names in wrapped.items():
        for n in names:
            assert hasattr(getattr(getattr(merp, mod), n), "__wrapped__"), f"{mod}.{n} is not guarded"


def test_deleting_a_job_asks_for_its_number_first_and_a_wrong_number_deletes_nothing():
    from tests.test_pages import signed_in
    admin = f.employee("ada", "admin")
    j = f.job("J-77")
    at = signed_in("views/jobs.py", admin)
    at.session_state["job_forced"] = j
    at.run()
    at.button(key=f"danger-delete-{j}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    box = at.text_input(key="typed-confirm-Delete this job?")
    assert box.label == "Type J-77 to confirm"
    yes = lambda: next(b for b in at.button if b.label == "Yes, delete the job")        # noqa: E731
    assert yes().disabled
    box.set_value("J-78").run()
    assert yes().disabled and db.scalar("SELECT COUNT(*) FROM jobs WHERE id = :j", j=j) == 1
    at.text_input(key="typed-confirm-Delete this job?").set_value("  j-77 ").run()           # capitals and spaces at the ends do not matter
    assert not yes().disabled
    yes().click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT COUNT(*) FROM jobs WHERE id = :j", j=j) == 0
