"""Login, first-run admin setup and role checks."""
import bcrypt
import streamlit as st

from . import db, util

ROLES = ["admin", "supervisor", "operator"]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def current_user() -> dict | None:
    return st.session_state.get("user")


def logout() -> None:
    st.session_state.pop("user", None)


def _no_employees() -> bool:
    return db.scalar("SELECT COUNT(*) = 0 FROM employees")


def _setup_screen() -> None:
    st.title("🏭 MERP – First-time setup")
    st.info("No users exist yet. Create the administrator account.")
    with st.form("setup"):
        name = st.text_input("Full name")
        username = st.text_input("Username")
        pw = st.text_input("Password (min 8 chars)", type="password")
        pw2 = st.text_input("Confirm password", type="password")
        if st.form_submit_button("Create admin", type="primary"):
            if not (name.strip() and username.strip()):
                st.error("Name and username are required.")
            elif len(pw) < 8 or pw != pw2:
                st.error("Passwords must match and be at least 8 characters.")
            else:
                db.run(
                    "INSERT INTO employees (full_name, username, password_hash, role) "
                    "VALUES (:n, :u, :p, 'admin')",
                    n=name.strip(), u=username.strip().lower(), p=hash_password(pw),
                )
                st.success("Admin created. You can now log in.")
                st.rerun()


def _login_screen() -> None:
    st.title("🏭 MERP")
    with st.form("login"):
        username = st.text_input("Username")
        pw = st.text_input("Password", type="password")
        if st.form_submit_button("Log in", type="primary"):
            row = db.df(
                "SELECT id, full_name, username, password_hash, role, department_id "
                "FROM employees WHERE username = :u AND active",
                u=username.strip().lower(),
            )
            if row.empty or not verify_password(pw, row.iloc[0]["password_hash"]):
                st.error("Invalid username or password.")
            else:
                r = row.iloc[0]
                dept = util.nn(r["department_id"])
                dept = None if dept is None else int(dept)
                st.session_state["user"] = {
                    "id": int(r["id"]), "full_name": r["full_name"],
                    "username": r["username"], "role": r["role"], "department_id": dept,
                }
                st.rerun()


def require_login() -> dict:
    """Show login / setup if needed (and stop); otherwise return the user."""
    user = current_user()
    if user:
        return user
    if _no_employees():
        _setup_screen()
    else:
        _login_screen()
    st.stop()
