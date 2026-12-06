"""Accounts: the administrator's view of every sign-in account (same options as the Accounts window in NestoCAM).

Who can sign in, when they last did, switch an account off or on, unlock it after wrong passwords, set a temporary password
(the person must choose their own at the next sign-in), change name / role / department, delete an account.
New accounts are still added in Setups > Employees; nobody can register on their own, so there is no approval step."""
import pandas as pd
import streamlit as st

from merp import auth, db, live, ui, util

user = auth.current_user()
if user["role"] != "admin":
    st.error("Accounts is for administrators only.")
    st.stop()

st.title("Accounts")
st.caption("Who can sign in. Switch accounts off, unlock them, set a new password, change a role, or delete an account. "
           "Passwords are stored only as hashes: nobody can read them, you can only set a new one.")

ss = st.session_state
rows = db.df("""
    SELECT e.id, e.employee_no, e.full_name, e.username, e.role, e.department_id, d.name AS department, e.active,
           e.must_change, (e.locked_until > now()) AS locked, e.last_login, e.created_at,
           (SELECT count(*) FROM task_assignments a WHERE a.employee_id = e.id) AS tasks
    FROM employees e LEFT JOIN departments d ON d.id = e.department_id
    ORDER BY lower(e.username)""")


def status(r) -> str:
    if r["locked"]:
        return "Locked (wrong passwords)"
    if not r["active"]:
        return "Switched off"
    return "Must choose a new password" if r["must_change"] else "Active"


rows["status"] = rows.apply(status, axis=1)
st.dataframe(pd.DataFrame({
    "Full name": rows["full_name"], "Username": rows["username"], "Role": rows["role"].str.capitalize(),
    "Department": rows["department"].fillna(""), "Status": rows["status"], "Assigned tasks": rows["tasks"].astype(int),
    "Created": rows["created_at"].map(lambda t: "" if pd.isna(t) else t.strftime("%Y-%m-%d")),
    # (map, not .dt: while nobody has signed in yet the column is all empty and pandas does not treat it as dates)
    "Last sign-in": rows["last_login"].map(lambda t: "never" if pd.isna(t) else t.strftime("%Y-%m-%d %H:%M"))}),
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
        ss["acc_msg"] = f"{u['username']} was unlocked."
        st.rerun()
    if u["active"]:
        if st.button("Switch this account off", key="acc_off", width="stretch", disabled=mine,
                     help="You cannot switch yourself off." if mine else "It cannot sign in any more (its tasks and history stay)."):
            db.run("UPDATE employees SET active = FALSE WHERE id = :i", i=int(pick))
            auth.revoke_sessions(int(pick))
            ss["acc_msg"] = f"{u['username']} was switched off and signed out everywhere."
            live.release()
            st.rerun()
    elif st.button("Activate this account", key="acc_on", type="primary", width="stretch"):
        db.run("UPDATE employees SET active = TRUE WHERE id = :i", i=int(pick))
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
            ss["acc_msg"] = (f"The password of {u['username']} was set; it has to be changed at the next sign-in." if not mine
                             else "Your password was changed. Other devices have to sign in again.")
            st.rerun()

with right:
    st.markdown("**Details of this account**")
    depts = db.df("SELECT id, name FROM departments WHERE active ORDER BY name")
    dept_ids = [None] + depts["id"].tolist()
    dept_name = dict(zip(depts["id"], depts["name"])) | {None: "No department"}
    cur_dept = util.nn(u["department_id"])
    cur_dept = None if cur_dept is None else int(cur_dept)
    if cur_dept not in dept_ids:                     # the department was switched off: still show it, so saving does not drop it
        dept_ids.append(cur_dept)
        dept_name[cur_dept] = u["department"]
    with st.form(f"acc_edit_{pick}", border=False):
        name = st.text_input("Full name", value=u["full_name"], key=f"acc_name_{pick}", max_chars=80)
        role = st.selectbox("Role", auth.ROLES, index=auth.ROLES.index(u["role"]), format_func=str.capitalize,
                            key=f"acc_role_{pick}", disabled=mine, help="You cannot change your own role." if mine else None)
        dept = st.selectbox("Department", dept_ids, index=dept_ids.index(cur_dept), format_func=dept_name.get, key=f"acc_dept_{pick}")
        save = st.form_submit_button("Save the changes", icon=":material/save:", width="stretch")
    if save:
        if not name.strip():
            st.error("Enter the full name.")
        else:
            db.run("UPDATE employees SET full_name = :n, role = :r, department_id = :d WHERE id = :i",
                   n=name.strip(), r=u["role"] if mine else role, d=dept, i=int(pick))
            ss["acc_pick_pending"] = f"{pick}"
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
            db.run("DELETE FROM employees WHERE id = :i", i=int(pick))
            ss.pop("acc_confirm_delete", None)
            ss["acc_msg"] = f"The account {u['username']} was deleted."
            live.release()
            st.rerun()
        if c2.button("Cancel", key="acc_delete_no", width="stretch"):
            ss.pop("acc_confirm_delete", None)
            st.rerun()
