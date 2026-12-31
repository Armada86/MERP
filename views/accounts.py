"""Accounts: the administrator's view of every sign-in account (same options as the Accounts window in NestoCAM) and the only place where an
office account (a manager or another administrator who monitors the app, not a person of the shop floor) is added.

Who can sign in, when they last did, switch an account off or on, unlock it after wrong passwords, set a temporary password
(the person must choose their own at the next sign-in), change name / role, delete an account.
Shop-floor people are still added in Setups > Employees. Nobody can register on their own: there is no create-account button on the sign-in page,
so there is no approval step either."""
import re

import pandas as pd
import streamlit as st

from merp import audit, auth, db, live, services, steps, util
from screens import ui

user = auth.current_user()
if user["role"] != "admin":
    st.error("Accounts is for administrators only.")
    st.stop()

st.title("Accounts")
st.caption("Who can sign in. Switch accounts off, unlock them, set a new password, change a role, or delete an account. "
           "Passwords are stored only as hashes: nobody can read them, you can only set a new one.")

ss = st.session_state
rows = db.df(f"""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, {steps.EMP_DEPT_NAMES} AS department, e.active, e.email, e.designation, e.shop_floor,
           e.must_change, (e.locked_until > now()) AS locked, e.last_login, e.created_at,
           (SELECT count(*) FROM task_assignments a WHERE a.employee_id = e.id) AS tasks
    FROM employees e
    ORDER BY lower(e.username)""")


def status(r) -> str:
    if r["locked"]:
        return "Locked (wrong passwords)"
    if not r["active"]:
        return "Switched off"
    return "Must choose a new password" if r["must_change"] else "Active"


rows["status"] = rows.apply(status, axis=1)

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLE_LABEL = {"admin": "Administrator", "supervisor": "Supervisor", "operator": "Operator"}


def account_problems(name, username, email, password=None, password2=None, exclude_id=None) -> list[str]:
    """What is wrong with the details of an account (an empty list = fine). The password is only checked for a new account."""
    out = []
    if not name.strip():
        out.append("Enter the full name.")
    if username is not None:
        if not USERNAME_RE.match(username):
            out.append("The username must be 3 to 32 characters: letters, digits, dot, dash or underscore, no spaces, starting with a letter or digit.")
        elif db.scalar("SELECT EXISTS (SELECT 1 FROM employees WHERE lower(username) = :u)", u=username):
            out.append("This username is already taken.")
    if email and not EMAIL_RE.match(email):
        out.append("The e-mail address does not look right.")
    elif email and db.scalar("SELECT EXISTS (SELECT 1 FROM employees WHERE lower(email) = :e AND id IS DISTINCT FROM :i)", e=email.lower(), i=exclude_id):
        out.append("Another account already has this e-mail address.")
    if password is not None:
        out += auth.password_problems(password)
        if password != password2:
            out.append("The two passwords are not the same.")
        if username and password.lower() == username:
            out.append("The password cannot be the username.")
    return out


@st.dialog("Add an account")
def add_dialog():
    """An office account: a manager or another administrator who signs in to monitor the app. It has no department and is not assigned to tasks."""
    st.caption("For people who are not on the shop floor. They sign in with the username and password you set here.")
    with st.form("acc_add_form", border=False):
        a, b = st.columns(2)
        name = a.text_input("Full name", max_chars=80)
        username = b.text_input("Username", max_chars=32, help="Letters, digits, dot, dash or underscore. They type it to sign in.")
        email = a.text_input("E-mail", max_chars=120)
        designation = b.text_input("Designation", max_chars=80, help="Their position, for example Plant Manager.")
        role = a.selectbox("Role", ["admin", "supervisor"], format_func=ROLE_LABEL.get,
                           help="Administrator: everything, including Setups and Accounts. Supervisor: jobs, tasks and materials, no Setups or Accounts.")
        pw = b.text_input("Password (at least 8 characters)", type="password")
        pw2 = a.text_input("Confirm password", type="password")
        must = st.checkbox("They must choose their own password the first time they sign in", value=True)
        go = st.form_submit_button("Add the account", type="primary", width="stretch")
    if go:
        name, username, email = name.strip(), username.strip().lower(), email.strip()
        problems = account_problems(name, username, email, pw, pw2)
        for p in problems:
            st.error(p)
        if not problems:
            new_id = db.scalar(
                "INSERT INTO employees (full_name, username, email, designation, password_hash, role, shop_floor, must_change) "
                "VALUES (:n, :u, :e, :d, :p, :r, FALSE, :m) RETURNING id",
                n=name, u=username, e=email, d=designation.strip(), p=auth.hash_password(pw), r=role, m=must)
            audit.record("account.add", "account", int(new_id), {"username": username, "role": role, "must_change": must})
            ss["acc_pick_pending"] = int(new_id)
            ss["acc_msg"] = f"The account {username} was added."
            live.release()
            st.rerun()


if st.button("Add account", icon=":material/person_add:", type="primary", key="acc_add"):
    ui.show_dialog(add_dialog)
st.dataframe(pd.DataFrame({
    "Full name": rows["full_name"], "Username": rows["username"], "Designation": rows["designation"], "E-mail": rows["email"],
    "Type": rows["shop_floor"].map({True: "Shop floor", False: "Office"}), "Role": rows["role"].map(ROLE_LABEL),
    "Department": rows["department"].fillna(""), "Status": rows["status"], "Assigned tasks": rows["tasks"].astype(int),
    "Created": rows["created_at"].map(lambda t: "" if pd.isna(t) else util.local(t).strftime("%Y-%m-%d")),
    # (map, not .dt: while nobody has signed in yet the column is all empty and pandas does not treat it as dates)
    "Last sign-in": rows["last_login"].map(lambda t: "never" if pd.isna(t) else util.local(t).strftime("%Y-%m-%d %H:%M"))}),
    hide_index=True, width="stretch")

labels = {int(r["id"]): f"{r['username']} ({r['full_name']})" for _, r in rows.iterrows()}
pending = ss.pop("acc_pick_pending", None)          # the account that was just edited (its label may have changed with the name)
if pending in labels:
    ss["acc_pick"] = pending
elif ss.get("acc_pick") not in labels:
    ss["acc_pick"] = next(iter(labels))
left, right = st.columns(2, gap="large")            # side by side on a wide screen, one under the other on a phone
with left:
    pick = st.selectbox("Account", list(labels), format_func=labels.get, key="acc_pick")
    u = rows.set_index("id", drop=False).loc[pick]
    mine = pick == user["id"]
    msg = ss.pop("acc_msg", None)
    if msg:
        st.success(msg)
    if u["locked"] and st.button("Unlock this account", key="acc_unlock", icon=":material/lock_open:", width="stretch"):
        db.run("UPDATE employees SET locked_until = NULL, failed_attempts = 0 WHERE id = :i", i=int(pick))
        audit.record("account.unlock", "account", int(pick), {"username": u["username"]})
        ss["acc_msg"] = f"{u['username']} was unlocked."
        st.rerun()
    if u["active"]:
        if st.button("Switch this account off", key="acc_off", width="stretch", disabled=mine,
                     help="You cannot switch yourself off." if mine else "It cannot sign in any more (its tasks and history stay)."):
            db.run("UPDATE employees SET active = FALSE WHERE id = :i", i=int(pick))
            auth.revoke_sessions(int(pick))
            services.stop_work_of(int(pick))
            audit.record("account.switch_off", "account", int(pick), {"username": u["username"]})
            ss["acc_msg"] = f"{u['username']} was switched off and signed out everywhere."
            live.release()
            st.rerun()
    elif st.button("Activate this account", key="acc_on", type="primary", width="stretch"):
        db.run("UPDATE employees SET active = TRUE WHERE id = :i", i=int(pick))
        audit.record("account.activate", "account", int(pick), {"username": u["username"]})
        ss["acc_msg"] = f"{u['username']} is active now."
        live.release()
        st.rerun()
    with st.form("acc_reset_form", border=False, clear_on_submit=True):
        temp = st.text_input("A new password for this account", type="password", key="acc_temp",
                             help="The person has to choose another one when signing in.")
        go = st.form_submit_button("Set the password", icon=":material/key:", width="stretch")
    if go:
        problems = auth.password_problems(temp)
        if problems:
            st.error(problems[0])
        else:
            auth.set_password(int(pick), temp, must_change=not mine)
            audit.record("account.password_reset", "account", int(pick), {"username": u["username"], "must_change": not mine})
            ss["acc_msg"] = (f"The password of {u['username']} was set; it has to be changed at the next sign-in." if not mine
                             else "Your password was changed. Other devices have to sign in again.")
            st.rerun()

with right:
    st.markdown("**Details of this account**")
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    dept_ids = depts["id"].tolist()
    dept_name = dict(zip(depts["id"], depts["name"]))
    cur_depts = steps.employee_departments().get(int(pick), [])
    for d in cur_depts:                                  # a department that was switched off: still shown, so saving does not drop it
        if d not in dept_ids:
            dept_ids.append(d)
            dept_name[d] = db.scalar("SELECT name FROM departments WHERE id = :d", d=d)
    with st.form(f"acc_edit_{pick}", border=False):
        name = st.text_input("Full name", value=u["full_name"], key=f"acc_name_{pick}", max_chars=80)
        email = st.text_input("E-mail", value=u["email"], key=f"acc_email_{pick}", max_chars=120)
        desig = st.text_input("Designation", value=u["designation"], key=f"acc_desig_{pick}", max_chars=80)
        roles = auth.ROLES if u["shop_floor"] else ["admin", "supervisor"]          # an office account has no tasks, so no operator role
        role = st.selectbox("Role", roles, index=roles.index(u["role"]) if u["role"] in roles else 0, format_func=ROLE_LABEL.get,
                            key=f"acc_role_{pick}", disabled=mine, help="You cannot change your own role." if mine else None)
        if u["shop_floor"]:
            dept = st.multiselect("Departments", dept_ids, default=cur_depts, format_func=dept_name.get, key=f"acc_dept_{pick}",
                                  help="A person can work in several departments.")
        else:
            dept = []
            st.caption("An office account: no department, not assigned to tasks.")
        save = st.form_submit_button("Save the changes", icon=":material/save:", width="stretch")
    if save:
        problems = account_problems(name, None, email.strip(), exclude_id=int(pick))
        for p in problems:
            st.error(p)
        if not problems:
            db.run("UPDATE employees SET full_name = :n, role = :r, email = :e, designation = :g WHERE id = :i",
                   n=name.strip(), r=u["role"] if mine else role, e=email.strip(), g=desig.strip(), i=int(pick))
            audit.record("account.edit", "account", int(pick), {"username": u["username"], "before": {
                "name": u["full_name"], "role": u["role"], "email": u["email"]},
                "after": {"name": name.strip(), "role": u["role"] if mine else role, "email": email.strip()}})
            if u["shop_floor"]:
                try:
                    steps.set_employee_departments(int(pick), dept)
                except ValueError as ex:
                    st.error(str(ex))
            ss["acc_pick_pending"] = int(pick)
            ss["acc_msg"] = f"The details of {u['username']} were saved."
            st.rerun()

    if ss.get("acc_confirm_delete") != pick:
        if st.button("Delete this account", key="acc_delete", icon=":material/delete:", width="stretch", disabled=mine,
                     help="You cannot delete your own account." if mine else "The account and its task assignments are removed for good."):
            ss["acc_confirm_delete"] = pick
            st.rerun()
    else:
        n = int(u["tasks"])
        st.warning(f"Delete the account **{u['username']}** ({u['full_name']})"
                   + (f" and its **{n} task assignment{'s' if n != 1 else ''}**" if n else "")
                   + "? This cannot be undone. To keep the history, switch the account off instead.", icon=":material/warning:")
        c1, c2 = st.columns(2)
        if c1.button("Yes, delete it", key="acc_delete_yes", type="primary", width="stretch"):
            services.stop_work_of(int(pick))
            db.run("DELETE FROM employees WHERE id = :i", i=int(pick))
            audit.record("account.delete", "account", int(pick), {"username": u["username"], "name": u["full_name"], "assignments": n})
            ss.pop("acc_confirm_delete", None)
            ss["acc_msg"] = f"The account {u['username']} was deleted."
            live.release()
            st.rerun()
        if c2.button("Cancel", key="acc_delete_no", width="stretch"):
            ss.pop("acc_confirm_delete", None)
            st.rerun()
