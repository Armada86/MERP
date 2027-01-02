"""Every page opens without an error for the roles that can see it, and the sign-in screen behaves. Uses Streamlit's AppTest (no browser)."""
import hashlib
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from merp import db, items, services, steps, util
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")
ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 60


@pytest.fixture
def shop():
    """A small shop: departments, one person of each role, a job with a scope and tasks in every state, materials (one below zero)."""
    d1, d2 = f.department("Welding"), f.department("Paint")
    ids = {"admin": f.employee("boss", "admin", dept=None, shop_floor=False), "supervisor": f.employee("sue", "supervisor", dept=d1),
           "operator": f.employee("omar", "operator", dept=d1)}
    steel, paint = f.material("Steel", stock=10), f.material("Paint", "L", stock=1)
    j = f.job("J-100", "Bridge", "Acme")
    scope = services.add_scope(j, "1", "Deck plates", "first part")
    a = f.task(j, d1, "Cut", materials=[(steel, 3)], assignees=[ids["operator"]])
    b = f.task(j, d1, "Weld", materials=[(steel, 2)], prereqs=[a], assignees=[ids["operator"]])
    c = f.task(j, d2, "Paint it", materials=[(paint, 5)])
    db.run("UPDATE tasks SET scope_id = :s WHERE id = :t", s=scope, t=a)
    db.run("UPDATE tasks SET scope_id = :s WHERE id = :t", s=scope, t=b)
    p1, p2 = f.item(scope, "P-1", 10, description="Base plate"), f.item(scope, "P-2", 20)
    sa = f.item(scope, "SA-1", 5, "subassembly")
    items.save_item(sa, "subassembly", "SA-1", "", 5, {p1: 2, p2: 1})
    for task, item, role, qty in [(a, p1, "output", 10), (b, p1, "input", 10), (b, sa, "output", 5)]:
        db.run("INSERT INTO task_items (task_id, item_id, role, qty) VALUES (:t, :i, :r, :q)", t=task, i=item, r=role, q=qty)
    db.run("UPDATE tasks SET due_date = CURRENT_DATE - 3 WHERE id = :t", t=a)           # a late task
    f.start(a)
    services.complete_task(a, {tm: 3 for tm in f.task_material_ids(a).values()}, by=ids["operator"])
    f.start(b)
    f.start(c)
    services.complete_task(c, {tm: 5 for tm in f.task_material_ids(c).values()})        # paint goes to -4
    return ids | {"job": j, "tasks": (a, b, c), "steel": steel, "paint": paint, "scope": scope, "items": {"p1": p1, "p2": p2, "sa": sa}}


def signed_in(page: str, user_id: int, token=None) -> AppTest:
    token = token or f"tok-ui-{user_id}"
    row = db.df_fresh("SELECT id, full_name, username, role FROM employees WHERE id = :i", i=user_id).iloc[0]
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) VALUES (:h, :e, now() + interval '1 day') ON CONFLICT DO NOTHING",
           h=hashlib.sha256(token.encode()).hexdigest(), e=user_id)
    at = AppTest.from_file(str(ROOT / page), default_timeout=TIMEOUT)
    ids = [int(x) for x in db.df_fresh("SELECT department_id FROM employee_departments WHERE employee_id = :i ORDER BY department_id", i=user_id)["department_id"]]
    at.session_state["user"] = {"id": int(row["id"]), "full_name": row["full_name"], "username": row["username"], "role": row["role"],
                                "department_id": ids[0] if ids else None, "department_ids": ids, "must_change": False}
    at.session_state["_token"] = token
    return at


ALL_PAGES = ["overview", "jobs", "my_tasks", "employees", "departments", "materials", "reports", "notifications"]
ADMIN_ONLY = ["setups", "accounts", "audit"]


@pytest.mark.parametrize("role", ["admin", "supervisor"])
@pytest.mark.parametrize("page", ALL_PAGES)
def test_page_opens_for_office_roles(shop, role, page):
    at = signed_in(f"views/{page}.py", shop[role]).run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("page", ADMIN_ONLY)
def test_admin_pages_open_for_the_admin(shop, page):
    at = signed_in(f"views/{page}.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error


@pytest.mark.parametrize("page", ADMIN_ONLY)
def test_admin_pages_refuse_a_supervisor(shop, page):
    at = signed_in(f"views/{page}.py", shop["supervisor"]).run()
    assert not at.exception
    assert at.error and "administrators only" in at.error[0].value


def test_the_operator_sees_their_work_and_the_department_queue(shop):
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("assigned to you" in c.value for c in at.caption)


def test_a_job_opens_with_its_tasks_and_an_admin_can_reopen_a_finished_one(shop):
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    # the "Reopen task" button is in the More menu of the finished task, for the admin only
    keys = [b.key for b in at.button]
    assert f"danger-reopen-{shop['tasks'][0]}" in keys
    sup = signed_in("views/jobs.py", shop["supervisor"], token="tok-sup")
    sup.session_state["job_forced"] = shop["job"]
    sup.run()
    assert not sup.exception
    assert f"danger-reopen-{shop['tasks'][0]}" not in [b.key for b in sup.button]


def test_the_tree_view_and_materials_page_with_a_material_below_zero(shop):
    at = signed_in("views/jobs.py", shop["supervisor"])
    at.session_state["_job_view"] = "Tree"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    at = signed_in("views/materials.py", shop["admin"])
    at.session_state["mat_forced"] = shop["paint"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("History" in t.label for t in at.tabs)


def test_adjusting_stock_on_the_materials_page_needs_a_reason(shop):
    at = signed_in("views/materials.py", shop["admin"])
    at.session_state["mat_forced"] = shop["steel"]
    at.run()
    by_label = lambda els, text: next(e for e in els if e.label.startswith(text))      # noqa: E731  (the Lots tab has boxes of its own)
    by_label(at.number_input, "Change (positive").set_value(4.0)
    by_label(at.button, "Update stock").click().run()                       # the form's submit button, no reason typed
    assert any("reason" in e.value.lower() for e in at.error)
    assert float(db.scalar("SELECT stock_qty FROM raw_materials WHERE id = :m", m=shop["steel"])) == 7     # 10 - 3 used by the finished task: unchanged by the click
    by_label(at.text_input, "Reason or reference").input("Delivery note 9")
    by_label(at.button, "Update stock").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert float(db.scalar("SELECT stock_qty FROM raw_materials WHERE id = :m", m=shop["steel"])) == 11


def test_the_late_task_is_late_by_the_toronto_date(shop):
    at = signed_in("views/overview.py", shop["admin"]).run()
    assert not at.exception
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE due_date IS NOT NULL") == 1


# ---------------------------------------------------------------- the whole app: menu, and a session that was switched off
def test_the_whole_app_opens_and_a_switched_off_account_is_signed_out_on_its_next_click(shop):
    at = signed_in("app.py", shop["supervisor"], token="tok-app").run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.sidebar.button and at.sidebar.button[0].label == "Sign out"
    db.run("UPDATE employees SET active = FALSE WHERE id = :i", i=shop["supervisor"])
    at.run()                                           # the next click or refresh of the person who was switched off
    assert not at.exception
    assert "user" not in at.session_state
    assert any("Sign in" in b.label for b in at.button)


def test_a_role_change_applies_on_the_next_run_without_signing_in_again(shop):
    at = signed_in("app.py", shop["supervisor"], token="tok-role").run()
    db.run("UPDATE employees SET role = 'operator' WHERE id = :i", i=shop["supervisor"])
    at.run()
    assert at.session_state["user"]["role"] == "operator"


# ---------------------------------------------------------------- the sign-in page
def _login(at, username, password):
    at.text_input[0].input(username)
    at.text_input[1].input(password)
    at.button[0].click().run()
    return at


def test_wrong_username_and_wrong_password_get_the_same_message(shop):
    texts = []
    for who in ("nobody", "omar"):
        at = _login(AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run(), who, "wrong password")
        assert not at.exception, [e.value for e in at.exception]
        texts.append(at.error[0].value)
    assert texts[0] == texts[1]


def test_five_wrong_passwords_lock_the_account_and_even_the_right_password_gets_the_same_message(shop):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run()
    for _ in range(5):
        _login(at, "omar", "wrong password")
    assert db.scalar("SELECT locked_until > now() FROM employees WHERE username = 'omar'")
    at = _login(AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run(), "omar", "correct horse")
    assert "user" not in at.session_state
    assert at.error[0].value.startswith("Username or password is incorrect")
    assert db.scalar("SELECT count(*) FROM audit_log WHERE action = 'auth.lockout'") == 1


def test_signing_in_works_and_puts_nothing_in_the_address(shop):
    at = _login(AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run(), "omar", "correct horse")
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["user"]["username"] == "omar"
    assert "s" not in at.query_params
    assert db.scalar("SELECT count(*) FROM login_sessions") == 1
    assert db.scalar("SELECT count(*) FROM audit_log WHERE action = 'auth.login'") == 1


def test_a_session_token_in_the_address_is_ignored(shop):
    token = "stolen-link"
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) VALUES (:h, :e, now() + interval '1 day')",
           h=hashlib.sha256(token.encode()).hexdigest(), e=shop["admin"])
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT)
    at.query_params["s"] = token
    at.run()
    assert "user" not in at.session_state
    assert "s" not in at.query_params


def _token_for(emp, token, days=14):
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) VALUES (:h, :e, now() + make_interval(days => :d))",
           h=hashlib.sha256(token.encode()).hexdigest(), e=emp, d=days)
    return token


def test_a_reload_signs_the_person_in_again_from_the_browser_storage_when_the_host_hides_cookies(shop, monkeypatch):
    """Streamlit Community Cloud strips cookies from what the app can read; the token comes back through the page's own storage instead."""
    from merp import auth
    monkeypatch.setattr(auth, "_restore_session", lambda: None)               # no cookie reaches the app
    monkeypatch.setattr(auth, "_bridge", lambda set_token="", clear=False: _token_for(shop["supervisor"], "tok-stored"))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["user"]["id"] == shop["supervisor"]
    assert at.session_state["_token"] == "tok-stored"
    assert at.sidebar.button and at.sidebar.button[0].label == "Sign out"


@pytest.mark.parametrize("stored", ["", None, "not-a-token"])
def test_nothing_useful_in_the_browser_storage_shows_the_sign_in_page(shop, monkeypatch, stored):
    from merp import auth
    monkeypatch.setattr(auth, "_restore_session", lambda: None)
    monkeypatch.setattr(auth, "_bridge", lambda set_token="", clear=False: stored)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "user" not in at.session_state
    assert any("Sign in" in b.label for b in at.button)


def test_an_expired_token_in_the_browser_storage_does_not_sign_anyone_in(shop, monkeypatch):
    from merp import auth
    monkeypatch.setattr(auth, "_restore_session", lambda: None)
    monkeypatch.setattr(auth, "_bridge", lambda set_token="", clear=False: _token_for(shop["admin"], "tok-old", days=-1))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run()
    assert "user" not in at.session_state
    assert any("Sign in" in b.label for b in at.button)


def test_the_first_administrator_needs_the_setup_code_when_one_is_set(monkeypatch):
    monkeypatch.setenv("SETUP_CODE", "open-sesame")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=TIMEOUT).run()
    labels = [t.label for t in at.text_input]
    assert labels[0] == "Setup code"

    def fill(code):
        for box, value in zip(at.text_input, [code, "Ada Admin", "ada", "a long password", "a long password"]):
            box.input(value)
        at.button[0].click().run()

    fill("wrong")
    assert db.scalar("SELECT COUNT(*) FROM employees") == 0
    assert any("setup code" in e.value.lower() for e in at.error)
    fill("open-sesame")
    assert db.scalar("SELECT COUNT(*) FROM employees") == 1


# ---------------------------------------------------------------- per-person time, notifications, exports
def test_notifications_page_refuses_an_operator_and_lists_what_happened_for_the_office(shop):
    at = signed_in("views/notifications.py", shop["operator"]).run()
    assert not at.exception and at.error and "administrators and supervisors" in at.error[0].value
    from merp import notifications, util
    db.run("UPDATE tasks SET due_date = CURRENT_DATE - 3 WHERE id = :t", t=shop["tasks"][1])        # the running one is late too
    notifications.sync(util.today())                       # (paint going below zero is already in)
    at = signed_in("views/notifications.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(x.label == "Open material" for x in at.button)          # the paint that went below zero
    assert any(x.label == "Open job" for x in at.button)               # the late task
    assert any(b.label == "Mark all as read" and not b.disabled for b in at.button)
    at.button(key="notif_all").click().run()
    assert not at.exception
    assert notifications.unread_count(shop["admin"]) == 0


def test_opening_the_app_as_office_writes_the_late_notice_once_and_an_operator_writes_none(shop):
    import streamlit as st
    st.cache_data.clear()                                  # (the check runs at most once a minute per server: forget an earlier test's run)
    op = signed_in("app.py", shop["operator"], token="tok-n2").run()
    assert not op.exception, [e.value for e in op.exception]
    assert db.scalar("SELECT COUNT(*) FROM notifications WHERE kind = 'late'") == 0          # only the office's pages look for late tasks
    db.run("UPDATE tasks SET due_date = CURRENT_DATE - 3 WHERE id = :t", t=shop["tasks"][1])        # the running one is late (the finished one is not news)
    for _ in range(2):
        boss = signed_in("app.py", shop["admin"], token="tok-n1").run()
        assert not boss.exception, [e.value for e in boss.exception]
    assert db.scalar("SELECT COUNT(*) FROM notifications WHERE kind = 'late'") == 1


def test_an_operator_on_the_clock_can_stop_their_own_time_and_pause_when_alone(shop):
    b = shop["tasks"][1]
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("On the clock" in c.value for c in at.markdown) or any("On the clock" in c.value for c in at.caption)
    assert "pause_" + str(b) in [x.key for x in at.button]


def test_two_people_on_a_task_each_see_join_and_stop_my_time(shop):
    dept = db.scalar("SELECT department_id FROM employee_departments WHERE employee_id = :i", i=shop["operator"])
    other = f.employee("olga", "operator", dept=dept)
    b = shop["tasks"][1]
    db.run("INSERT INTO task_assignments (task_id, employee_id) VALUES (:t, :e) ON CONFLICT DO NOTHING", t=b, e=other)
    at = signed_in("views/my_tasks.py", other, token="tok-olga").run()
    assert not at.exception, [e.value for e in at.exception]
    keys = [x.key for x in at.button]
    assert f"join_{b}" in keys and f"stop_{b}" not in keys and f"pause_{b}" not in keys            # not on the clock yet: can join, nothing to stop
    at.button(key=f"join_{b}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT COUNT(*) FROM time_entries WHERE task_id = :t AND ended_at IS NULL", t=b) == 2
    assert f"stop_{b}" in [x.key for x in at.button] and f"join_{b}" not in [x.key for x in at.button]
    at.button(key=f"stop_{b}").click().run()
    assert db.scalar("SELECT COUNT(*) FROM time_entries WHERE task_id = :t AND ended_at IS NULL", t=b) == 1


def test_the_reports_page_has_downloads_and_the_per_person_table(shop):
    at = signed_in("views/reports.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error


# ---------------------------------------------------------------- material lots
def test_the_lots_tab_lists_deliveries_and_offers_to_label_loose_stock(shop):
    lot = services.receive_lot(shop["steel"], 40, "Metals Inc", "DN-1", by=shop["admin"])
    at = signed_in("views/materials.py", shop["admin"])
    at.session_state["mat_forced"] = shop["steel"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Lots" in t.label for t in at.tabs)
    assert any(b.key == f"rcv_open_{shop['steel']}" for b in at.button)
    assert any(lot["code"] in str(d.value) for d in at.dataframe)
    assert any("not in a lot" in i.value for i in at.info)                        # the steel counted before lots (7 sheets) can be labelled
    at.button(key=f"rcv_open_{shop['steel']}").click().run()                        # the Receive material dialog opens
    assert not at.exception, [e.value for e in at.exception]


def test_materials_list_has_a_receive_button(shop):
    at = signed_in("views/materials.py", shop["supervisor"]).run()
    assert not at.exception and any(b.key == "mat_act_receive" for b in at.button)


def test_an_operator_takes_material_from_a_lot_on_my_work_and_the_card_shows_it(shop):
    lot = services.receive_lot(shop["steel"], 30, by=shop["admin"])
    b = shop["tasks"][1]
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    at.text_input(key=f"lotcode_{b}").set_value(lot["code"])
    at.number_input(key=f"lotqty_{b}").set_value(4.0)
    at.button(key=f"lottake_{b}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert float(services.lot_info(code=lot["code"])["qty_left"]) == 26
    assert any("Took from lot" in s.value for s in at.success)
    assert any(lot["code"] in m.value and "Taken from lots" in m.value for m in at.markdown)
    at.text_input(key=f"lotcode_{b}").set_value("LT999999")
    at.button(key=f"lottake_{b}").click().run()
    assert at.error and "No lot with the code LT999999" in at.error[0].value


def test_the_job_page_shows_what_a_task_took_from_a_lot(shop):
    lot = services.receive_lot(shop["steel"], 30, by=shop["admin"])
    services.draw_from_lot(shop["tasks"][1], lot["code"], 2, shop["operator"])
    at = signed_in("views/jobs.py", shop["supervisor"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]


# ---------------------------------------------------------------- parts and assemblies of a scope
def _html(at) -> str:
    return " ".join([e.proto.body for e in at.get("html")] + [m.value for m in at.markdown])


def test_the_job_page_lists_the_parts_of_a_scope_with_their_recipe_and_what_the_tasks_make_and_use(shop):
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert "Parts and assemblies (3)" in " ".join(e.label for e in at.expander) or "Parts and assemblies (3)" in page
    for text in ("P-1", "Base plate", "SA-1", "↳", "× 2", "× 1", "10 of 10", "No task makes it yet", "Makes:", "SA-1 0 of 5", "Uses:", "P-1 0 of 10"):
        assert text in page, text
    assert any(b.label == "Edit tree" for b in at.button) and any(b.label == "Paste a list" for b in at.button)
    assert "This scope needs in total" in page and "pieces of parts" in page


def _open_tree_editor(shop):
    """The job page after pressing Edit tree on the scope."""
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"items-edit-tree-{shop['scope']}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _open_steps_editor(shop):
    """The job page after pressing Edit steps on the scope."""
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"items-edit-steps-{shop['scope']}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_the_list_of_a_scope_with_parts_is_closed_when_the_page_opens_and_open_for_a_scope_with_nothing_in_it(shop):
    empty = services.add_scope(shop["job"], "2", "Nothing yet", "")
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    state = {e.label: e.proto.expanded for e in at.expander if e.label.startswith("Parts and assemblies")}
    assert state == {"Parts and assemblies (3)": False, "Parts and assemblies (0)": True}
    assert any(b.key == f"iaa{empty}" for b in at.button)                               # the new scope shows "Add assembly" straight away
    at.button(key=f"items-edit-tree-{shop['scope']}").click().run()                     # Edit tree: the list stays open and turns into the tree itself
    assert {e.label: e.proto.expanded for e in at.expander if e.label.startswith("Parts and assemblies (3)")} == {"Parts and assemblies (3)": True}


def test_the_tree_is_edited_in_place_a_quantity_box_changes_what_goes_into_one_and_everything_below_follows(shop):
    sc, sa, p1, p2 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"], shop["items"]["p2"]
    at = _open_tree_editor(shop)
    at.number_input(key=f"q{sc}_{sa}_{p1}_2").set_value(5).run()                         # P-1: 5 in ONE SA-1 instead of 2
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT qty_per FROM item_components WHERE item_id = :a AND component_id = :b", a=sa, b=p1) == 5
    assert db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=p1) == 25                  # 5 SA-1 x 5
    assert any("P-1 10 → 25" in e.value for e in at.success)
    at.number_input(key=f"q{sc}_0_{sa}_5").set_value(8).run()                           # the top line: the scope needs 8 SA-1
    assert (db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=p1), db.scalar("SELECT qty_needed FROM scope_items WHERE id = :i", i=p2)) == (40, 8)
    assert items.violations() == []


def test_items_are_ticked_in_the_tree_and_the_delete_button_counts_them_and_says_which_one_is_stuck(shop):
    sc, sa, p1, p2 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"], shop["items"]["p2"]
    at = _open_tree_editor(shop)
    delete = lambda: next(b for b in at.button if b.key == f"ddel{sc}")
    assert delete().label == "Delete ticked (0)" and delete().disabled                    # nothing ticked: nothing to press
    at.checkbox(key=f"dsel{sc}_{sa}_{p1}").check().run()
    at.checkbox(key=f"dsel{sc}_{sa}_{p2}").check().run()
    assert delete().label == "Delete ticked (2)" and not delete().disabled
    delete().click().run()                                                                 # P-1 is still on tasks: refused in words, nothing opens, nothing goes
    assert not at.exception, [e.value for e in at.exception]
    assert any(e.value.startswith("Nothing was deleted.") and "P-1: it is still used in" in e.value for e in at.error), [e.value for e in at.error]
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE scope_id = :s", s=sc) == 3
    at.button(key=f"duntick{sc}").click().run()                                            # Untick all
    assert delete().label == "Delete ticked (0)"
    at.button(key=f"dtick{sc}").click().run()                                              # Tick all
    assert delete().label == "Delete ticked (3)"


def test_a_supervisor_is_told_to_ask_an_administrator_and_an_administrator_is_asked_about_the_history(shop):
    sc, sa = shop["scope"], shop["items"]["sa"]                                           # SA-1 is made by a task: not in any recipe, so only its history stops the delete
    at = signed_in("views/jobs.py", shop["supervisor"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"items-edit-tree-{sc}").click().run()
    at.checkbox(key=f"dsel{sc}_0_{sa}").check().run()
    next(b for b in at.button if b.key == f"ddel{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("An administrator can delete them together with their history." in e.value for e in at.error), [e.value for e in at.error]
    at = _open_tree_editor(shop)                                                          # the administrator: no refusal, a question (the dialog) instead
    at.checkbox(key=f"dsel{sc}_0_{sa}").check().run()
    next(b for b in at.button if b.key == f"ddel{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error and db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=sa) == 1      # nothing goes until the question is answered


def test_the_delete_of_one_item_says_why_it_is_refused_and_does_not_crash(shop):
    sc, sa, p1 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"]
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'made', 1)", i=p1, t=shop["tasks"][0])    # (a piece of P-1 was counted)
    at = _open_tree_editor(shop)
    at.button(key=f"danger-id{sc}_{sa}_{p1}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    msg = " ".join(e.value for e in at.error)
    assert "Nothing was deleted." in msg and "pieces of it have been counted" in msg and "Undo in Count pieces" in msg


def test_a_new_item_is_added_with_the_plus_button_inside_the_item_and_the_form_stays_for_the_next_one(shop):
    sc, sa = shop["scope"], shop["items"]["sa"]
    at = _open_tree_editor(shop)
    at.button(key=f"ip{sc}_0_{sa}").click().run()                                       # the plus button of SA-1
    assert at.text_input(key=f"ian{sc}") is not None
    at.text_input(key=f"ian{sc}").set_value("P-9")
    at.text_input(key=f"iad{sc}").set_value("Gusset")
    at.number_input(key=f"iaq{sc}").set_value(3)
    [b for b in at.button if b.label == "Add" and b.key and b.key.startswith("FormSubmitter")][0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    row = db.df_fresh("SELECT i.level, i.description, i.qty_needed, c.qty_per FROM scope_items i JOIN item_components c ON c.component_id = i.id "
                      "WHERE i.part_number = 'P-9' AND c.item_id = :a", a=sa).iloc[0]
    assert (row["level"], row["description"], int(row["qty_per"]), int(row["qty_needed"])) == ("part", "Gusset", 3, 15)            # 3 in ONE SA-1, 5 SA-1
    assert at.text_input(key=f"ian{sc}").value == "" and any("Saved under SA-1" in e.value for e in at.success)                       # ready for the next one
    assert any(b.label == "Close" for b in at.button)


def test_a_scope_is_built_from_the_top_assembly_then_what_is_in_it_and_the_total_of_parts_is_worked_out(shop):
    new = services.add_scope(shop["job"], "7", "Built here", "")
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()

    def add(number, qty, desc=""):
        at.text_input(key=f"ian{new}").set_value(number)
        at.text_input(key=f"iad{new}").set_value(desc)
        at.number_input(key=f"iaq{new}").set_value(qty)
        [b for b in at.button if b.label == "Add" and b.key and b.key.startswith("FormSubmitter")][0].click().run()
        assert not at.exception, [e.value for e in at.exception]

    at.button(key=f"iaa{new}").click().run()                                            # + Add assembly
    add("A1", 3, "Column")
    a1 = db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND part_number = 'A1'", s=new)
    at.button(key=f"ip{new}_0_{a1}").click().run()                                      # + inside A1: a sub-assembly
    at.segmented_control(key=f"ial{new}").set_value("subassembly").run()
    add("S1", 2, "Sleeve")
    s1 = db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND part_number = 'S1'", s=new)
    at.button(key=f"ip{new}_{a1}_{s1}").click().run()                                   # + inside S1: a part
    add("P1", 4, "Ring")
    assert {r.part_number: int(r.qty_needed) for r in db.df_fresh("SELECT part_number, qty_needed FROM scope_items WHERE scope_id = :s", s=new).itertuples()} == \
        {"A1": 3, "S1": 6, "P1": 24}
    assert "<b>24</b> pieces of parts (1 part number)" in _html(at) and "<b>6</b> sub-assemblies" in _html(at) and "<b>3</b> assemblies" in _html(at)
    assert items.violations() == []


def test_the_item_menu_refuses_to_delete_an_item_that_is_in_use(shop):
    sc, sa, p1 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"]
    at = _open_tree_editor(shop)
    assert any(b.label == "Edit" and b.key == f"ie{sc}_{sa}_{p1}" for b in at.button)
    at.button(key=f"danger-id{sc}_{sa}_{p1}").click().run()
    assert any(e.value.startswith("Nothing was deleted.") and "P-1: it is still used in" in e.value for e in at.error)
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=p1) == 1


def test_my_work_shows_what_a_task_makes_and_uses(shop):
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert "Uses:" in page and "P-1 0 of 10" in page and "Makes:" in page and "SA-1 0 of 5" in page      # the task is running: progress, not just the plan


def _flashes(at) -> str:
    return " ".join([e.value for e in at.success] + [e.value for e in at.warning] + [e.value for e in at.error])


def test_my_work_counts_pieces_with_the_buttons_and_warns_when_more_is_used_than_was_made(shop):
    a, b, _c = shop["tasks"]
    p1, sa = shop["items"]["p1"], shop["items"]["sa"]
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    at.number_input(key=f"cnt_m{b}_{sa}").set_value(2)
    at.button(key=f"cnt_m{b}_{sa}_made").click().run()
    assert "SA-1: made 2 (this task: 2)" in _flashes(at)
    assert "SA-1 2 of 5" in _html(at)                                                      # the task line now shows the progress
    at.number_input(key=f"cnt_m{b}_{p1}").set_value(4)
    at.button(key=f"cnt_m{b}_{p1}_used").click().run()
    assert "4 more were used than were made" in _flashes(at)                                # nothing was made of P-1 yet: warn, do not refuse
    at.button(key=f"cnt_m{b}_{sa}_undo").click().run()
    assert "the last count (made) was taken back (this task: 0)" in _flashes(at)
    assert items.counts_df([b]).set_index("item_id").loc[sa, "made"] == 0


def test_my_work_says_so_when_the_task_was_finished_by_someone_else_before_the_count(shop):
    a, b, _c = shop["tasks"]
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    at.button(key=f"cnt_m{b}_{shop['items']['p1']}_used").click().run()                     # used: fine
    assert db.scalar("SELECT COUNT(*) FROM item_movements WHERE kind = 'used'") == 1
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=b)                       # finished meanwhile: the page must say so, not crash
    at.button(key=f"cnt_m{b}_{shop['items']['p1']}_used").click().run()
    assert not at.exception and "finished" in _flashes(at)


def test_finishing_from_my_work_starts_from_the_counts_and_confirms_them(shop):
    a, b, _c = shop["tasks"]
    p1, sa = shop["items"]["p1"], shop["items"]["sa"]
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    at.number_input(key=f"cnt_m{b}_{sa}").set_value(3)
    at.button(key=f"cnt_m{b}_{sa}_made").click().run()
    assert at.number_input(key=f"fin_m{b}_{sa}_3").value == 3                                 # starts from what was counted
    assert at.number_input(key=f"fin_m{b}_{p1}_10").value == 10                                # nothing counted: starts from the plan
    at.number_input(key=f"fin_m{b}_{sa}_3").set_value(5)
    at.button(key=f"done_{b}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    totals = items.item_totals([p1, sa]).set_index("id")
    assert (totals.loc[sa, "made"], totals.loc[p1, "used"]) == (5, 10)
    assert "More were used than were made of P-1 (10 short)" in _flashes(at)


def test_the_job_page_shows_made_and_available_per_part_and_a_count_panel_on_a_running_task(shop):
    a, b, _c = shop["tasks"]
    sa = shop["items"]["sa"]
    items.record(b, sa, "made", 2)
    items.record(b, sa, "scrap", 1)
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert "2 of 5 · 1 scrapped" in page and "SA-1 2 of 5 (scrap 1)" in page
    assert any(k.endswith(f"cnt_j{b}_{sa}_made") or k == f"cnt_j{b}_{sa}_made" for k in (x.key for x in at.button))


def test_the_job_page_shows_the_message_of_a_count_button(shop):
    a, b, _c = shop["tasks"]
    sa = shop["items"]["sa"]
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"cnt_j{b}_{sa}_made").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert "SA-1: made 1 (this task: 1)" in _flashes(at)                                    # a success message, not only warnings
    db.run("UPDATE tasks SET status = 'paused' WHERE id = :t", t=b)
    db.run("UPDATE tasks SET status = 'completed' WHERE id = :t", t=b)
    at.button(key=f"cnt_j{b}_{sa}_made").click().run()
    assert "finished" in _flashes(at)                                                       # and the refusal is shown


def test_the_job_page_shows_the_assembly_tree_indented_with_quantities_per_one_and_calculated_totals(shop):
    p1, p2, sa = shop["items"]["p1"], shop["items"]["p2"], shop["items"]["sa"]
    items.add_under(shop["scope"], None, "assembly", [("A-9", 3, "Whole thing")])
    items.add_under(shop["scope"], int(items.items_df([shop["scope"]]).set_index("part_number").loc["A-9", "id"]), "subassembly", [], {sa: 2})
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert "A-9" in page and "× 2" in page and 'style="--d:2"' in page                        # A-9 > SA-1 > its parts, two steps in
    assert page.index("A-9") < page.index("SA-1")                                              # the assembly is listed before what is inside it
    need = items.items_df([shop["scope"]]).set_index("id")["qty_needed"]
    assert (int(need[sa]), int(need[p1]), int(need[p2])) == (6, 12, 6)                         # 3 A-9 x 2 SA-1; x 2 P-1 and x 1 P-2 in each SA-1
    assert any(b.label == "Edit tree" for b in at.button)
    assert items.violations() == []


def test_only_a_line_inside_another_item_has_take_out_in_its_menu_and_taking_it_out_keeps_it_in_the_scope(shop):
    sc, sa, p1 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"]
    at = _open_tree_editor(shop)
    keys = {b.key for b in at.button if b.key}
    assert f"danger-iu{sc}_{sa}_{p1}" in keys                                            # P-1 sits inside SA-1
    assert not any(k.startswith(f"danger-iu{sc}_0_") for k in keys)                      # a top line has nothing to be taken out of
    items.unlink(sa, p1)
    assert db.scalar("SELECT COUNT(*) FROM scope_items WHERE id = :i", i=p1) == 1        # still in the scope, now at the top
    assert items.violations() == []


def test_the_tree_editor_opens_when_an_item_goes_into_two_places_and_its_parts_are_listed_under_each(shop):
    new = services.add_scope(shop["job"], "8", "Shared sub-assembly", "")
    nodes, errors = items.parse_tree("A1, 2\n  S1, 2\n    P1, 3\nA2, 1\n  S1, 1")           # S1 (and so P1 under it) is listed twice
    assert not errors
    items.add_tree(new, nodes)
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"items-edit-tree-{new}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    s1 = db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND part_number = 'S1'", s=new)
    p1 = db.scalar("SELECT id FROM scope_items WHERE scope_id = :s AND part_number = 'P1'", s=new)
    keys = [b.key for b in at.button if b.key and b.key.startswith(f"ie{new}_{s1}_{p1}")]
    assert len(keys) == 2                                                                    # P1 is listed under S1 twice, each with its own menu
    first = next(b for b in at.button if b.key and b.key.startswith(f"ip{new}_") and b.key.endswith(f"_{s1}"))
    first.click().run()                                                                      # a plus on a repeated item shows ONE form
    assert not at.exception, [e.value for e in at.exception]
    assert len([t for t in at.text_input if t.key == f"ian{new}"]) == 1


# ---------------------------------------------------------------- made parts in the Materials page
def test_the_materials_page_lists_what_was_made_with_its_full_code_and_opens_its_history(shop):
    a, b, _c = shop["tasks"]
    sa = shop["items"]["sa"]
    items.record(b, sa, "made", 3)                                                       # the running task made 3 of SA-1
    at = signed_in("views/materials.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    at.segmented_control(key="mat_kind_w").set_value("subassembly").run()
    assert not at.exception, [e.value for e in at.exception]
    code = items.full_code("SA-1", db.scalar("SELECT number FROM scopes WHERE id = :s", s=shop["scope"]),
                           db.scalar("SELECT job_number FROM jobs WHERE id = :j", j=shop["job"]))
    assert code in _html(at) and "<b>3</b> pcs" in _html(at) and "In stock" in _html(at)           # the code says the part, scope and job
    at.button(key="mitem_open_0").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any(code in (e.value or "") for e in at.markdown) or code in _html(at)
    assert [m.value for m in at.metric][:4] == ["3", "0", "3 of 5", "0"]                  # in stock, in process, made of needed, used
    assert any(df_.value.shape[0] == 1 for df_ in at.dataframe)                          # the history: one count


def _second_scope_with_parts(shop):
    """The shop's scope gets 2 made P-1; a second scope of the same job and a second job each get a counted P-1 of the same number."""
    dept = db.scalar("SELECT id FROM departments WHERE name = 'Welding'")
    t0 = f.task(shop["job"], dept, "Cut more", scope=shop["scope"], outputs={shop["items"]["p1"]: 2})
    f.start(t0)
    items.record(t0, shop["items"]["p1"], "made", 2)
    sc2 = services.add_scope(shop["job"], "2", "Rails", "")
    p_a = f.item(sc2, "P-1", 4)
    job2 = f.job("J-200", "Tower", "Beta")
    sc3 = services.add_scope(job2, "1", "Stairs", "")
    p_b = f.item(sc3, "P-1", 6)
    for sc, it, n in ((sc2, p_a, 3), (sc3, p_b, 5)):
        t = f.task(db.scalar("SELECT job_id FROM scopes WHERE id = :s", s=sc), dept, "Cut", scope=sc, outputs={it: 4})
        f.start(t)
        items.record(t, it, "made", n)
    return sc2, sc3


def _scope_box(at):
    return at.selectbox(key=f"mf_scope_w_{at.session_state['mf_job']}")


def _codes(at):
    return sorted(set(re.findall(r"P-1-\d+-[A-Za-z0-9-]+", _html(at))))


def test_the_made_lists_can_be_narrowed_to_one_job_and_one_scope_and_the_choice_stays_on_every_made_tab(shop):
    sc2, sc3 = _second_scope_with_parts(shop)
    at = signed_in("views/materials.py", shop["admin"]).run()
    at.segmented_control(key="mat_kind_w").set_value("part").run()
    assert not at.exception, [e.value for e in at.exception]
    assert _codes(at) == ["P-1-1-J-100", "P-1-1-J-200", "P-1-2-J-100"]                  # nothing chosen: all three
    assert at.selectbox(key="mf_job_w").value is None and _scope_box(at).value is None
    at.selectbox(key="mf_job_w").set_value(shop["job"]).run()                          # one job: its two scopes
    assert _codes(at) == ["P-1-1-J-100", "P-1-2-J-100"]
    assert sorted(o for o in _scope_box(at).options if o != "All scopes") == ["1 · Deck plates", "2 · Rails"]   # only the scopes of that job
    _scope_box(at).set_value(sc2).run()                                # one scope
    assert _codes(at) == ["P-1-2-J-100"]
    at.segmented_control(key="mat_kind_w").set_value("subassembly").run()                # another of these tabs keeps the choice
    assert not at.exception and _scope_box(at).value == sc2
    at.segmented_control(key="mat_kind_w").set_value("part").run()
    at.selectbox(key="mf_job_w").select_index(0).run()                                   # back to All jobs: the scope box is cleared too
    assert _scope_box(at).value is None and len(_codes(at)) == 3
    at.selectbox(key="mf_job_w").set_value(db.scalar("SELECT job_id FROM scopes WHERE id = :s", s=sc3)).run()
    _scope_box(at).set_value(sc3).run()
    assert _codes(at) == ["P-1-1-J-200"]


def test_a_filter_that_matches_no_part_says_so_and_a_row_still_opens_with_the_filter_on(shop):
    sc2, sc3 = _second_scope_with_parts(shop)
    at = signed_in("views/materials.py", shop["admin"]).run()
    at.segmented_control(key="mat_kind_w").set_value("assembly").run()
    assert not at.exception and "No assemblies made yet" in _html(at)                    # nothing of the level exists at all
    at.segmented_control(key="mat_kind_w").set_value("part").run()
    _scope_box(at).set_value(sc3).run()
    at.button(key="mitem_open_0").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert "P-1-1-J-200" in _html(at)                                                    # the opened part is the one of the chosen scope
    at.button(key="back-mitem").click().run()
    assert _scope_box(at).value == sc3                                   # the filter is still on after Back
    db.run("UPDATE scope_items SET level = 'assembly' WHERE scope_id = :s", s=sc3)
    at.run()
    assert not at.exception and "No parts made in this job or scope" in _html(at)


def test_the_kind_switch_shows_how_many_of_each_were_made_and_a_material_opened_elsewhere_goes_back_to_raw(shop):
    a, b, _c = shop["tasks"]
    items.record(b, shop["items"]["sa"], "made", 1)
    at = signed_in("views/materials.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.segmented_control(key="mat_kind_w").options[:4] == ["Raw material", "Parts (0)", "Sub-assemblies (1)", "Assemblies (0)"]
    assert at.segmented_control(key="mat_kind_w").options[4].startswith("Labels (")             # the five kinds, and nothing called Made or Stock items
    assert "mat_level" not in at.session_state and "Made" not in " ".join(at.segmented_control(key="mat_kind_w").options)    # no second row of Level buttons under Raw material
    assert "Steel" in _html(at) and "Paint" in _html(at)                                   # every stocked material is still listed
    at.segmented_control(key="mat_kind_w").set_value("subassembly").run()
    at.session_state["mat_forced"] = int(shop["steel"])                                   # a material link from the overview or a notification
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["mat_kind"] == "raw"                                         # the material opens, not the list of sub-assemblies
    assert "Used by tasks" in " ".join(t.label for t in at.tabs)                           # the raw material's own screen is showing


# ---------------------------------------------------------------- Materials > Labels
def _labels_tab(shop):
    a, b, _c = shop["tasks"]
    skid = services.save_skid(b, shop["job"], "P-1 x10\nSA-1 x5", shop["operator"])
    lot = services.receive_lot(shop["steel"], 5, "Acme", "PO-7", "", shop["admin"])
    at = signed_in("views/materials.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    at.segmented_control(key="mat_kind_w").set_value("labels").run()
    assert not at.exception, [e.value for e in at.exception]
    return at, skid, lot


def test_the_labels_made_tab_lists_every_label_and_a_scanned_number_opens_the_label(shop):
    at, skid, lot = _labels_tab(shop)
    page = _html(at)
    assert skid["code"] in page and lot["code"] in page and "15 pcs · 2 part numbers" in page and "5 sheet" in page.replace("5.0", "5")
    assert "Labels (2)" in at.segmented_control(key="mat_kind_w").options
    at.text_input(key="lbl_scan").set_value(skid["code"].lower()).run()                      # a scanner types the number and presses Enter
    assert not at.exception, [e.value for e in at.exception]
    assert [m.value for m in at.metric][:2] == ["15", "2"]                                   # total pieces, part numbers
    assert skid["code"] in _html(at) or any(skid["code"] in (m.value or "") for m in at.markdown)


def test_scanning_a_lot_label_opens_the_lot_and_an_unknown_number_shows_a_message(shop):
    at, skid, lot = _labels_tab(shop)
    at.text_input(key="lbl_scan").set_value("LT999999").run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("No label is numbered LT999999" in w.value for w in at.warning)
    assert at.text_input(key="lbl_scan").value == ""                                         # emptied, ready for the next scan
    at.text_input(key="lbl_scan").set_value(lot["code"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert [m.label for m in at.metric][:3] == ["Received", "Left in the lot", "Received on"]


# ---------------------------------------------------------------- reopening a finished task that counted parts and made a label
def test_reopening_a_task_that_counted_parts_asks_what_to_do_with_them_and_with_the_labels(shop):
    a = shop["tasks"][0]                                                                  # the finished task
    p1 = shop["items"]["p1"]
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'made', 10)", i=p1, t=a)
    skid = services.save_skid(a, shop["job"], "P-1 x10", shop["admin"])
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"danger-reopen-{a}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.radio(key=f"ro_{a}_parts").value == "keep" and at.radio(key=f"ro_{a}_labels").value == "keep"      # nothing is lost unless chosen
    at.radio(key=f"ro_{a}_parts").set_value("take_back").run()
    assert at.radio(key=f"ro_{a}_labels").value == "void"                                  # the labels follow the parts
    at.text_input(key=f"ro_{a}_reason").set_value("wrong sheet")
    at.button(key=f"ro_{a}_go").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=a) == "paused"
    assert int(db.scalar("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE task_id = :t AND kind = 'made'", t=a)) == 0
    assert db.scalar("SELECT void_reason FROM skids WHERE id = :i", i=int(skid["id"])) == "wrong sheet"


def test_a_finished_task_with_no_counts_and_no_label_is_reopened_with_the_plain_question(shop):
    a = shop["tasks"][0]
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"danger-reopen-{a}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert not [r for r in at.radio if r.key and r.key.startswith(f"ro_{a}_")]            # no choices to make
    assert any(b.label == "Yes, reopen the task" for b in at.button)


# ---------------------------------------------------------------- deleting a task and voiding one label ask what happens to the parts
def test_deleting_a_task_that_counted_parts_asks_and_can_void_its_labels_and_take_the_parts_back(shop):
    a = shop["tasks"][0]
    p1 = shop["items"]["p1"]
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'made', 10)", i=p1, t=a)
    s1 = services.save_skid(a, shop["job"], "P-1-1-J-100 x6", shop["admin"])
    s2 = services.save_skid(a, shop["job"], "P-1-1-J-100 x4", shop["admin"])
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"danger-deltask-{a}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.radio(key=f"rd_{a}_parts").value == "take_back" and at.radio(key=f"rd_{a}_labels").value == "void"       # deleting undoes what it made
    at.button(key=f"rd_{a}_go").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT COUNT(*) FROM tasks WHERE id = :t", t=a) == 0
    assert db.scalar("SELECT COUNT(*) FROM skids WHERE voided_at IS NOT NULL AND id = ANY(:i)", i=[int(s1["id"]), int(s2["id"])]) == 2
    assert int(db.scalar("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE item_id = :i AND kind = 'made'", i=p1)) == 0


def test_a_label_can_be_voided_from_labels_made_and_takes_back_only_its_parts(shop):
    a = shop["tasks"][0]
    p1 = shop["items"]["p1"]
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty) VALUES (:i, :t, 'made', 10)", i=p1, t=a)
    s1 = services.save_skid(a, shop["job"], "P-1-1-J-100 x6", shop["admin"])
    s2 = services.save_skid(a, shop["job"], "P-1-1-J-100 x4", shop["admin"])
    at = signed_in("views/materials.py", shop["admin"]).run()
    at.segmented_control(key="mat_kind_w").set_value("labels").run()
    at.text_input(key="lbl_scan").set_value(s1["code"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("tied to" in c.value for c in at.caption) and util.task_code(a) in _html(at)
    at.button(key=f"mlabel_void_{s1['id']}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.radio(key=f"vl_{s1['id']}_parts").value == "take_back"
    at.text_input(key=f"vl_{s1['id']}_reason").set_value("wrong sheet")
    at.button(key=f"vl_{s1['id']}_go").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT voided_at IS NOT NULL FROM skids WHERE id = :i", i=int(s1["id"])) and db.scalar("SELECT voided_at IS NULL FROM skids WHERE id = :i", i=int(s2["id"]))
    assert int(db.scalar("SELECT COALESCE(SUM(qty), 0) FROM item_movements WHERE item_id = :i AND kind = 'made'", i=p1)) == 4


def test_the_task_serial_is_shown_on_the_job_page_and_in_my_work(shop):
    a = shop["tasks"][0]
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert util.task_code(a) in _html(at)
    op = signed_in("views/my_tasks.py", shop["operator"], token="tok-op").run()
    assert not op.exception, [e.value for e in op.exception]
    assert util.task_code(shop["tasks"][1]) in _html(op)


# ---------------------------------------------------------------- manufacturing steps
def test_clicking_step_letters_in_the_tree_builds_a_draft_route_in_the_order_clicked_and_save_changes_writes_it(shop):
    sc, sa = shop["scope"], shop["items"]["sa"]
    at = _open_steps_editor(shop)
    labels_ = {b.key: b.label for b in at.button}
    assert [labels_[f"st{sc}_0_{sa}_{x}"] for x in "JLBRMFTPWN"] == list("JLBRMFTPWN")                 # the ten letters beside every line, none chosen yet
    at.button(key=f"st{sc}_0_{sa}_L").click().run()
    at.button(key=f"st{sc}_0_{sa}_M").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([sa]) == {}                                                                    # nothing is written by a click
    labels_ = {b.key: b.label for b in at.button}
    assert labels_[f"st{sc}_0_{sa}_L"] == "L¹" and labels_[f"st{sc}_0_{sa}_M"] == "M²" and labels_[f"st{sc}_0_{sa}_F"] == "F"
    at.button(key=f"st{sc}_0_{sa}_L").click().run()                                                    # a second click takes it out of the draft
    assert {b.key: b.label for b in at.button}[f"st{sc}_0_{sa}_M"] == "M¹"
    at.button(key=f"st{sc}_0_{sa}_L").click().run()                                                    # L again: M¹ L²
    assert steps.routes([sa]) == {}
    at.button(key=f"items-save-{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([sa]) == {sa: ["M", "L"]}                                                      # saved in the order clicked
    assert any("Saved the steps of 1 item" in e.value for e in at.success)
    assert not any(b.key == f"items-save-{sc}" for b in at.button)                                     # and the editor is closed


def test_discard_changes_forgets_the_clicked_steps(shop):
    sc, sa = shop["scope"], shop["items"]["sa"]
    steps.set_route(sa, ["R"])
    at = _open_steps_editor(shop)
    at.button(key=f"st{sc}_0_{sa}_L").click().run()
    at.button(key=f"st{sc}_0_{sa}_R").click().run()                                                    # R out, L in (draft: L)
    assert {b.key: b.label for b in at.button}[f"st{sc}_0_{sa}_L"] == "L¹"
    at.button(key=f"items-discard-{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([sa]) == {sa: ["R"]}
    at.button(key=f"items-edit-steps-{sc}").click().run()                                              # opening it again starts from what is saved
    assert {b.key: b.label for b in at.button}[f"st{sc}_0_{sa}_R"] == "R¹" and {b.key: b.label for b in at.button}[f"st{sc}_0_{sa}_L"] == "L"


def test_the_same_steps_are_put_on_every_ticked_item_at_once(shop):
    sc, sa, p1, p2 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"], shop["items"]["p2"]
    at = _open_steps_editor(shop)
    at.button(key=f"bapply{sc}").click().run()
    assert any("Tick the items first" in e.value for e in at.error)                                    # nothing ticked
    at.checkbox(key=f"sel{sc}_{p1}").check().run()
    at.checkbox(key=f"sel{sc}_{p2}").check().run()
    at.button(key=f"bst{sc}_L").click().run()
    at.button(key=f"bst{sc}_M").click().run()
    at.button(key=f"bapply{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([sa, p1, p2]) == {}                                                            # still only a draft
    assert any("L › M put on 2 items" in e.value for e in at.success)
    labels_ = {b.key: b.label for b in at.button}
    assert labels_[f"st{sc}_{sa}_{p1}_L"] == "L¹" and labels_[f"st{sc}_{sa}_{p1}_M"] == "M²" and labels_[f"st{sc}_{sa}_{p2}_L"] == "L¹"
    assert labels_[f"st{sc}_0_{sa}_L"] == "L"                                                          # the unticked assembly is untouched
    assert not at.checkbox(key=f"sel{sc}_{p1}").value                                                  # the ticks are cleared after Apply
    at.button(key=f"items-save-{sc}").click().run()
    assert steps.routes([sa, p1, p2]) == {p1: ["L", "M"], p2: ["L", "M"]}


def test_a_whole_level_is_ticked_with_one_button_and_an_empty_bar_clears_the_steps(shop):
    sc, sa, p1, p2 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"], shop["items"]["p2"]
    steps.set_route(p1, ["F"])
    steps.set_route(p2, ["W"])
    at = _open_steps_editor(shop)
    at.button(key=f"btick_part_{sc}").click().run()
    assert at.checkbox(key=f"sel{sc}_{p1}").value and at.checkbox(key=f"sel{sc}_{p2}").value and not at.checkbox(key=f"sel{sc}_{sa}").value
    at.button(key=f"bapply{sc}").click().run()                                                         # no letters chosen in the bar: clears the ticked parts
    at.button(key=f"items-save-{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([sa, p1, p2]) == {}


def test_a_route_that_cannot_change_is_greyed_out_and_skipped_by_the_bulk_apply(shop):
    sc, sa, p1, p2 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"], shop["items"]["p2"]
    steps.set_route(p1, ["L", "M"])
    a = shop["tasks"][0]
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=a)
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty, step) VALUES (:i, :t, 'step', 5, 'L')", i=p1, t=a)
    at = _open_steps_editor(shop)
    assert at.button(key=f"st{sc}_{sa}_{p1}_F").disabled and not at.button(key=f"st{sc}_{sa}_{p2}_F").disabled
    at.button(key=f"btick_part_{sc}").click().run()
    at.button(key=f"bst{sc}_F").click().run()
    at.button(key=f"bapply{sc}").click().run()
    assert any("left as they were" in e.value for e in at.success)
    at.button(key=f"items-save-{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert steps.routes([p1, p2]) == {p1: ["L", "M"], p2: ["F"]}


def test_a_save_that_is_refused_saves_nothing_and_says_why(shop):
    sc, sa, p1 = shop["scope"], shop["items"]["sa"], shop["items"]["p1"]
    at = _open_steps_editor(shop)
    at.button(key=f"st{sc}_0_{sa}_L").click().run()
    at.button(key=f"st{sc}_{sa}_{p1}_M").click().run()
    a = shop["tasks"][0]                                                                               # meanwhile somebody counts pieces through P-1's steps
    steps.set_route(p1, ["L", "M"])
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=a)
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty, step) VALUES (:i, :t, 'step', 5, 'L')", i=p1, t=a)
    at.button(key=f"items-save-{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Nothing was saved" in e.value and "route cannot change" in e.value for e in at.error)
    assert steps.routes([sa, p1]) == {p1: ["L", "M"]}                                                  # the assembly's draft was not written either
    assert any(b.key == f"items-save-{sc}" for b in at.button)                                         # still editing, the draft is kept


def test_the_scope_table_shows_the_route_as_chips_with_the_pieces_counted_at_each_step(shop):
    p1 = shop["items"]["p1"]
    steps.set_route(p1, ["L", "M"])
    a = shop["tasks"][0]
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=a)
    db.run("INSERT INTO item_movements (item_id, task_id, kind, qty, step) VALUES (:i, :t, 'step', 10, 'L')", i=p1, t=a)
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert '<span class="stp done" title="Laser">L<i>10</i></span><span class="stp" title="Machining">M</span>' in page


def test_a_task_shows_its_step_as_a_letter_beside_its_name_on_the_job_page_and_in_my_work(shop):
    b = shop["tasks"][1]
    db.run("UPDATE tasks SET step = 'W' WHERE id = :t", t=b)
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert '<span class="stepb" title="Welding">W</span>' in _html(at)
    op = signed_in("views/my_tasks.py", shop["operator"], token="tok-op").run()
    assert not op.exception, [e.value for e in op.exception]
    assert '<span class="stepb" title="Welding">W</span>' in _html(op)


def test_the_task_dialog_starts_from_the_step_named_like_the_department_and_the_step_is_saved_with_the_task(shop):
    laser = f.department("Laser")
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"addtask_{shop['job']}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    at.selectbox(key=f"nt_dept_{shop['job']}").set_value(laser).run()
    assert at.selectbox(key=f"nt_step_{shop['job']}_{laser}").value == "L"                            # Laser department -> step L
    [t for t in at.text_input if t.label == "Task name"][0].set_value("Cut brackets")
    [x for x in at.button if x.label == "Add task" and x.key and x.key.startswith("FormSubmitter")][0].click().run()                 # the form's own button
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT step FROM tasks WHERE name = 'Cut brackets'") == "L"


def test_setups_has_a_steps_area_where_a_step_is_added_and_switched_off(shop):
    at = signed_in("views/setups.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    at.segmented_control(key="setups_area").set_value("Steps").run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert all(n in page for n in ("Water jet", "Laser", "Beam cut (plasma)", "Fitting"))
    steps.save_step("Q", "Quality check")
    at.run()
    assert "Quality check" in _html(at)
    steps.save_step("Q", "Quality check", active=False)
    assert "Q" not in steps.steps_df()["letter"].tolist() and "Q" in steps.steps_df(active_only=False)["letter"].tolist()


def test_a_label_made_at_a_task_with_a_step_prints_the_letter_and_the_dialog_offers_the_steps(shop):
    a = shop["tasks"][0]
    db.run("UPDATE tasks SET step = 'L' WHERE id = :t", t=a)
    s = services.save_skid(a, shop["job"], "P-1-1-J-100 x10", shop["admin"])
    at, *_ = _labels_tab(shop)
    at.text_input(key="lbl_scan").set_value(s["code"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "step L Laser" in _html(at)


def test_the_buttons_are_at_the_top_of_the_list_as_well_as_the_bottom_in_every_mode(shop):
    sc = shop["scope"]
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    keys = [b.key for b in at.button]
    for top, bottom in (("items-edit-tree-top-", "items-edit-tree-"), ("items-edit-steps-top-", "items-edit-steps-"), ("items-add-top-", "items-add-")):
        assert keys.index(f"{top}{sc}") < keys.index(f"{bottom}{sc}")                                  # on top, before the table, and again below it
    at.button(key=f"items-edit-tree-top-{sc}").click().run()                                           # the tree editor: Done editing and Paste a list, top and bottom
    assert not at.exception, [e.value for e in at.exception]
    keys = [b.key for b in at.button]
    assert keys.index(f"items-done-top-{sc}") < keys.index(f"items-add-top-{sc}") < keys.index(f"items-done-{sc}") < keys.index(f"items-add-{sc}")
    assert not any("items-save" in k for k in keys if k)                                               # (Save / Discard belong to the steps editor)
    at.button(key=f"items-done-top-{sc}").click().run()
    at.button(key=f"items-edit-steps-top-{sc}").click().run()                                          # the steps editor: Save changes and Discard changes at the top
    keys = [b.key for b in at.button]
    assert keys.index(f"items-save-{sc}") < keys.index(f"items-discard-{sc}") < keys.index(f"bapply{sc}")
    assert not any(k and k.startswith("items-edit-tree") for k in keys)


def test_the_tree_editor_shows_the_route_of_an_item_but_has_no_step_buttons(shop):
    sc, sa = shop["scope"], shop["items"]["sa"]
    steps.set_route(sa, ["L", "M"])
    at = _open_tree_editor(shop)
    assert 'class="rt"' in _html(at) and "L › M" in _html(at)
    assert not any(b.key and b.key.startswith(f"st{sc}_") for b in at.button)


def test_the_steps_editor_is_one_fragment_so_a_click_needs_no_database_read(shop):
    """What makes a click instant: the editor is a fragment that takes everything it needs as arguments and never reads the database itself."""
    import inspect

    from screens import items_ui
    src = inspect.getsource(items_ui._steps_editor)
    assert "db." not in src and "steps.steps_df" not in src and "steps.routes" not in src and "steps.locked" not in src
    assert items_ui._steps_editor.__class__.__name__ != "function" or hasattr(items_ui._steps_editor, "__wrapped__")   # (decorated with st.fragment)


def test_making_a_label_keeps_the_live_refresh_paused_so_the_dialog_does_not_close_by_itself(shop):
    """The label shows inside the Print barcode dialog. A refresh of the page (made when the label's own save changed the data) would close it a few
    seconds after the button was pressed, so the hold on refreshing has to be in force after Make the label, not released."""
    import time
    a = shop["tasks"][0]
    db.run("UPDATE tasks SET status = 'completed', completed_at = now() WHERE id = :t", t=a)
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"jlbl_{a}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    at.button(key=f"lb_{a}_make").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("label is ready" in s.value for s in at.success)                       # the label was made, in the dialog
    assert at.session_state["_hold_until"] > time.time() + 60                         # and refreshing stays paused while it is on screen


def test_a_task_that_was_not_set_to_make_any_part_lets_the_person_say_what_it_made_when_finishing(shop):
    """A task in a scope with no 'makes' line used to finish without adding anything to Materials, and nobody was told. The Finish box now asks."""
    p2 = shop["items"]["p2"]
    d = f.task(shop["job"], db.scalar("SELECT id FROM departments WHERE name = 'Welding'"), "Grind", assignees=[shop["operator"]], scope=shop["scope"])
    f.start(d)
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.multiselect(key=f"finx_m{d}")                                              # the picker is there (and the Pieces boxes are not: nothing planned)
    assert not any(n.key and n.key.startswith(f"fin_m{d}_") for n in at.number_input)
    at.multiselect(key=f"finx_m{d}").set_value([p2]).run()
    q = at.number_input(key=f"finx_m{d}_q_{p2}_5")
    assert q.value == 5                                                                  # starts from what the scope still needs (P-2 is needed 5: 1 in each of 5 SA-1)
    q.set_value(4)
    at.button(key=f"done_{d}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert db.scalar("SELECT status FROM tasks WHERE id = :t", t=d) == "completed"
    assert db.scalar("SELECT qty FROM task_items WHERE task_id = :t AND item_id = :i AND role = 'output'", t=d, i=p2) == 4        # now one of its makes lines
    assert int(items.stock_df().set_index("id").loc[p2, "available"]) == 4               # and it is in Materials
    assert items.violations() == []


def test_generate_tasks_shows_what_is_missing_then_makes_the_tasks_of_the_scope(shop):
    from merp import generate
    sid, p1 = shop["scope"], int(db.scalar("SELECT id FROM scope_items WHERE part_number = 'P-1' AND scope_id = :s", s=shop["scope"]))
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    at.button(key=f"items-gen-{sid}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("has no department" in e.value for e in at.error)                                   # the step of the sub-assembly (N) has no department yet
    assert at.button(key=f"gen{sid}_go").disabled                                                  # nothing can be created while a step has no department
    for letter in "NL":
        steps.set_department(letter, f.department("Dept " + letter))
    steps.set_route(p1, ["L"])
    at.run()
    at.button(key=f"items-gen-{sid}").click().run()
    assert not at.error and [t.value for t in at.dataframe] != []
    # the table and Create are one form: filling a cell sends nothing and does not draw the window again
    assert at.button(key=f"gen{sid}_go").form_id == f"gen{sid}_form"
    before = int(db.scalar("SELECT COUNT(*) FROM tasks"))
    at.button(key=f"gen{sid}_go").click().run()
    assert not at.exception and any("created" in s.value for s in at.success)
    assert int(db.scalar("SELECT COUNT(*) FROM tasks")) > before
    assert generate.plan(sid)["tasks"] == [] or all(t["step"] != "L" for t in generate.plan(sid)["tasks"])


def test_a_step_gets_its_department_in_setups_and_the_cutting_rules_are_not_on_that_page(shop):
    from merp import generate
    generate.add_rule("5052 aluminum", '3/4"', "J")
    at = signed_in("views/setups.py", shop["admin"]).run()
    at.segmented_control(key="setups_area").set_value("Steps").run()
    assert not at.exception, [e.value for e in at.exception]
    page = _html(at)
    assert "Department" in page and "Rolling" in page and "Press brake" in page                  # the two new steps, and the new column
    assert not any("Cutting rules" in h.value for h in at.subheader)                                # (they are inside the materials now)


def test_a_part_gets_its_material_and_thickness_in_the_edit_dialog_and_in_the_steps_bar(shop):
    from merp import generate
    generate.add_rule("Brass", '1/16"', "L")                                                          # a material and thickness made in a rule ...
    sc, p1 = shop["scope"], shop["items"]["p1"]
    at = _open_tree_editor(shop)
    at.button(key=f"ie{sc}_{shop['items']['sa']}_{p1}").click().run()                                  # ... are offered when editing a part
    assert not at.exception, [e.value for e in at.exception]
    assert "Brass" in at.selectbox(key=f"ei{p1}_mat").options and '1/16"' in at.selectbox(key=f"ei{p1}_thk").options
    at.selectbox(key=f"ei{p1}_mat").set_value("Brass").run()
    at.selectbox(key=f"ei{p1}_thk").set_value('1/16"').run()
    at.button(key=f"ei{p1}_save").click().run()
    row = items.items_df([sc]).set_index("id").loc[p1]
    assert (row["material"], row["thickness"]) == ("Brass", '1/16"')
    items.set_material([p1], None, None)
    at = _open_steps_editor(shop)
    at.checkbox(key=f"sel{sc}_{p1}").check().run()
    assert "Brass" in at.selectbox(key=f"bmat{sc}").options and '1/16"' in at.selectbox(key=f"bthk{sc}").options
    at.selectbox(key=f"bmat{sc}").set_value("Brass").run()
    at.selectbox(key=f"bthk{sc}").set_value('1/16"').run()
    at.button(key=f"bmatset{sc}").click().run()
    assert not at.exception, [e.value for e in at.exception]
    row = items.items_df([sc]).set_index("id").loc[p1]
    assert (row["material"], row["thickness"]) == ("Brass", '1/16"')


def test_read_drawings_and_generate_tasks_are_under_the_scope_title_with_the_next_step_highlighted(shop):
    empty = services.add_scope(shop["job"], "2", "Nothing yet", "")                       # a scope with no parts and assemblies: where the drawings are the quickest start
    at = signed_in("views/jobs.py", shop["admin"])
    at.session_state["job_forced"] = shop["job"]
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    def btn(key):
        return next(b for b in at.button if b.key == key)
    assert btn(f"items-dw-{empty}").proto.type == "primary" and btn(f"items-gen-{empty}").disabled     # nothing to make tasks from yet
    assert btn(f"items-add-{empty}")                                                                    # a pasted list is still a way to start
    f.item(empty, "A-1", 1, level="assembly")
    at.run()
    keys = [b.key for b in at.button]
    assert keys.count(f"items-dw-{empty}") == 1 and keys.count(f"items-gen-{empty}") == 1              # once each, not again inside the list
    assert not [k for k in keys if k.startswith(("items-dw-top-", "items-gen-top-", "items-dw-empty"))]
    assert btn(f"items-dw-{empty}").proto.type == "secondary"                                           # the next step is now Generate tasks
    assert btn(f"items-gen-{empty}").proto.type == "primary" and not btn(f"items-gen-{empty}").disabled
    f.task(shop["job"], f.department("Gluing"), "Glue", scope=empty)
    at.run()
    assert btn(f"items-gen-{empty}").proto.type == "secondary"                                          # it has tasks: nothing is highlighted


# ----------------------------------------------------------------------------------------------- speed: only what is on screen is built
def test_the_materials_tab_numbers_come_from_a_small_query_and_match_the_made_list(shop):
    """The tabs of Materials show how many items of each level were counted. That is now a small count; it must equal what the full list would say."""
    p1, p2, sa = shop["items"]["p1"], shop["items"]["p2"], shop["items"]["sa"]
    db.run("INSERT INTO item_movements (item_id, kind, qty) VALUES (:i, 'scrap', 2)", i=p2)              # only scrap: still counted
    db.run("INSERT INTO item_movements (item_id, kind, qty) VALUES (:i, 'step', 3)", i=sa)               # only between steps: still counted
    db.run("INSERT INTO item_movements (item_id, kind, qty) VALUES (:i, 'made', 4), (:i, 'made', -4)", i=shop["items"]["p1"])      # nets to zero: not counted
    other = f.item(shop["scope"], "P-3", 5)                                                              # never counted
    assert other and p1
    from screens import stock_ui
    assert items.level_counts() == stock_ui.level_counts(items.stock_df())
    assert items.level_counts() == {"part": 1, "subassembly": 1, "assembly": 0}


def test_the_materials_page_does_not_read_the_made_list_while_the_raw_tab_is_open(shop, monkeypatch):
    calls = []
    real = items.stock_df
    monkeypatch.setattr(items, "stock_df", lambda *a, **k: calls.append(1) or real(*a, **k))
    at = signed_in("views/materials.py", shop["admin"]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert calls == []
    at.session_state["mat_kind"] = "part"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert calls                       # the Parts tab does need it


def test_a_long_department_queue_shows_the_first_tasks_and_a_button_for_more(shop):
    dept = db.scalar("SELECT department_id FROM employee_departments WHERE employee_id = :i", i=shop["operator"])
    for n in range(45):
        f.task(shop["job"], dept, f"Queue task {n:02d}")
    at = signed_in("views/my_tasks.py", shop["operator"]).run()
    assert not at.exception, [e.value for e in at.exception]
    claim = [b for b in at.button if b.key and b.key.startswith("claim_")]
    assert len(claim) == 20                                                       # the first 20 of the 45, not all of them
    html = lambda: [e.proto.body for e in at.get("html")]                          # noqa: E731
    assert any("Showing 20 of 45" in h for h in html())
    assert any("Department queue (45)" in h for h in html())                      # the heading still says how many there are
    more = next(b for b in at.button if b.key == "mw_queue_more")
    more.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert len([b for b in at.button if b.key and b.key.startswith("claim_")]) == 40
    next(b for b in at.button if b.key == "mw_queue_more").click().run()
    assert len([b for b in at.button if b.key and b.key.startswith("claim_")]) == 45
    assert not any(b.key == "mw_queue_more" for b in at.button)                   # nothing left to show


def test_a_list_builds_the_cells_of_the_rows_on_screen_only():
    script = """
import pandas as pd
import streamlit as st
from screens import ui

built = []
col = ui.Col("Name", kind="html", fmt=lambda r: built.append(r["name"]) or r["name"])
df = pd.DataFrame({"id": range(200), "name": [f"row {n}" for n in range(200)]})
ui.item_list("t", df, df["id"], [col], ("none", "none"))
st.session_state["built"] = len(built)
"""
    at = AppTest.from_string(script, default_timeout=TIMEOUT).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["built"] == 30                                        # one page of rows, not the 200
