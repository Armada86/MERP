"""Login, first-run admin setup and role checks."""
import base64
import hashlib
import secrets
import time
from pathlib import Path

import bcrypt
import streamlit as st

from . import db, util

ROLES = ["admin", "supervisor", "operator"]
MAX_ATTEMPTS = 5       # wrong passwords before an account is locked
LOCK_MINUTES = 10
MIN_PASSWORD = 8


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


_DUMMY = None


def _spend_the_time(password: str) -> None:
    """An unknown username takes as long as a known one, so the answer time does not tell which usernames exist."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password("not a real password")
    verify_password(password, _DUMMY)


def password_problems(password: str) -> list[str]:
    return [f"The password must be at least {MIN_PASSWORD} characters."] if len(password or "") < MIN_PASSWORD else []


def set_password(employee_id: int, password: str, must_change: bool = False) -> None:
    """A new password; a lock and the wrong-password count are cleared and every device is signed out."""
    db.run("UPDATE employees SET password_hash = :p, must_change = :m, failed_attempts = 0, locked_until = NULL WHERE id = :i",
           p=hash_password(password), m=must_change, i=employee_id)
    revoke_sessions(employee_id)


def current_user() -> dict | None:
    return st.session_state.get("user")


COOKIE = "merp_session"
QPARAM = "s"
SESSION_DAYS = 30


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(employee_id: int) -> None:
    """Remember this browser: store a hash of a random token and ask the browser to keep the token."""
    token = secrets.token_urlsafe(32)
    db.run("DELETE FROM login_sessions WHERE expires_at < now()")
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) "
           "VALUES (:h, :e, now() + make_interval(days => :d))", h=_hash(token), e=employee_id, d=SESSION_DAYS)
    st.session_state["_set_cookie"] = token
    st.session_state["_token"] = token


def _restore_session() -> dict | None:
    """After a page refresh the Streamlit session is new, but the browser still sends its cookie."""
    token = st.context.cookies.get(COOKIE)
    if not isinstance(token, str) or not token:
        token = st.query_params.get(QPARAM)  # fallback when the host blocks cookies
    if not isinstance(token, str) or not token:
        return None
    row = db.df("""SELECT e.id, e.full_name, e.username, e.role, e.department_id, e.must_change
                   FROM login_sessions s JOIN employees e ON e.id = s.employee_id
                   WHERE s.token_hash = :h AND s.expires_at > now() AND e.active""", h=_hash(token))
    if row.empty:
        return None
    r = row.iloc[0]
    dept = util.nn(r["department_id"])
    st.session_state["_token"] = token
    return {"id": int(r["id"]), "full_name": r["full_name"], "username": r["username"], "role": r["role"],
            "department_id": None if dept is None else int(dept), "must_change": bool(r["must_change"])}


def revoke_sessions(employee_id: int) -> None:
    """Sign a person out everywhere (after a password reset or deactivation)."""
    db.run("DELETE FROM login_sessions WHERE employee_id = :e", e=employee_id)


def logout() -> None:
    for token in (st.context.cookies.get(COOKIE), st.session_state.pop("_token", None), st.query_params.get(QPARAM)):
        if isinstance(token, str) and token:
            db.run("DELETE FROM login_sessions WHERE token_hash = :h", h=_hash(token))
    st.query_params.pop(QPARAM, None)
    st.session_state.pop("user", None)
    st.session_state["_clear_cookie"] = True


def _cookie_scripts() -> None:
    """Set or clear the browser cookie. Runs in the page after sign-in / sign-out."""
    ss = st.session_state
    token = ss.pop("_set_cookie", None)
    if token:
        age = SESSION_DAYS * 86400
        st.html(f"<script>document.cookie = '{COOKIE}={token}; Max-Age={age}; Path=/; SameSite=Lax'"
                f" + (location.protocol === 'https:' ? '; Secure' : '');</script>", unsafe_allow_javascript=True)
    if ss.pop("_clear_cookie", False):
        st.html(f"<script>document.cookie = '{COOKIE}=; Max-Age=0; Path=/';</script>", unsafe_allow_javascript=True)


def _no_employees() -> bool:
    return db.scalar("SELECT COUNT(*) = 0 FROM employees")


# Set to True to bring the logo and the company name back on the sign-in page. They return in their original place.
SHOW_LOGIN_LOGO = True
SHOW_LOGIN_COMPANY = True


def _brand(sub: str) -> None:
    logo = ""
    if SHOW_LOGIN_LOGO:
        data = base64.b64encode((Path(__file__).parent.parent / "assets" / "logo-mark-white.png").read_bytes()).decode()
        logo = f'<img alt="Mariani Metal" src="data:image/png;base64,{data}">'
    company = '<div class="brand-co">Mariani Metal Fabricators Ltd.</div>' if SHOW_LOGIN_COMPANY else ""
    st.markdown(f'<div class="brand-lockup">{logo}'
                f'<div class="brand-text"><div class="brand-xl">MERP</div>{company}</div></div>', unsafe_allow_html=True)


def _setup_screen() -> None:
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        sub = "No accounts exist yet. Create the administrator account to get started."
        _brand(sub)
        with st.form("setup"):
            st.markdown(f"**{sub}**")
            name = st.text_input("Full name")
            username = st.text_input("Username")
            pw = st.text_input("Password (at least 8 characters)", type="password")
            pw2 = st.text_input("Confirm password", type="password")
            if st.form_submit_button("Create administrator", type="primary", width="stretch"):
                if not (name.strip() and username.strip()):
                    st.error("Enter your full name and a username.")
                elif len(pw) < 8 or pw != pw2:
                    st.error("Passwords must match and be at least 8 characters.")
                else:
                    db.run(
                        "INSERT INTO employees (full_name, username, password_hash, role) "
                        "VALUES (:n, :u, :p, 'admin')",
                        n=name.strip(), u=username.strip().lower(), p=hash_password(pw),
                    )
                    st.rerun()


def _login_screen() -> None:
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        _brand("")
        with st.form("login"):
            st.markdown("**Sign in to see your jobs and tasks.**")
            username = st.text_input("Username or employee number")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                row = db.df(
                    "SELECT id, full_name, username, password_hash, role, department_id, active, must_change, locked_until, "
                    "(locked_until > now()) AS locked FROM employees WHERE username = :u",
                    u=username.strip().lower())
                if row.empty:
                    _spend_the_time(pw)
                    st.error("Username or password is incorrect. Check both and try again.")
                    return
                r = row.iloc[0]
                if bool(r["locked"]):
                    st.error(f"Too many wrong passwords. Try again in {LOCK_MINUTES} minutes, or ask an administrator to unlock the account.")
                elif not verify_password(pw, r["password_hash"]):
                    db.run("UPDATE employees SET failed_attempts = failed_attempts + 1 WHERE id = :i", i=int(r["id"]))
                    db.run("UPDATE employees SET locked_until = now() + make_interval(mins => :m), failed_attempts = 0 "
                           "WHERE id = :i AND failed_attempts >= :a", m=LOCK_MINUTES, i=int(r["id"]), a=MAX_ATTEMPTS)
                    st.error("Username or password is incorrect. Check both and try again.")
                elif not r["active"]:
                    st.error("This account is switched off. Ask an administrator to activate it.")
                else:
                    db.run("UPDATE employees SET failed_attempts = 0, locked_until = NULL, last_login = now() WHERE id = :i", i=int(r["id"]))
                    dept = util.nn(r["department_id"])
                    dept = None if dept is None else int(dept)
                    st.session_state["user"] = {
                        "id": int(r["id"]), "full_name": r["full_name"], "username": r["username"], "role": r["role"],
                        "department_id": dept, "must_change": bool(r["must_change"]),
                    }
                    _start_session(int(r["id"]))
                    st.rerun()


def _must_change_screen(user: dict) -> None:
    """After an administrator set a password for this account: the person has to choose their own before anything else."""
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        _brand("")
        with st.form("must_change"):
            st.markdown("**An administrator set a temporary password for you. Choose your own password to continue.**")
            pw = st.text_input("New password (at least 8 characters)", type="password")
            pw2 = st.text_input("Confirm new password", type="password")
            go = st.form_submit_button("Save password", type="primary", width="stretch")
        if go:
            row = db.df("SELECT password_hash FROM employees WHERE id = :i", i=user["id"])
            problems = password_problems(pw)
            if pw != pw2:
                problems = problems + ["The two passwords are not the same."]
            if not row.empty and verify_password(pw, row.iloc[0]["password_hash"]):
                problems = problems + ["The new password has to be different from the temporary one."]
            if problems:
                for p in problems:
                    st.error(p)
            else:
                db.run("UPDATE employees SET password_hash = :p, must_change = FALSE WHERE id = :i", p=hash_password(pw), i=user["id"])
                own = st.session_state.get("_token")           # other devices sign in again; this one stays
                db.run("DELETE FROM login_sessions WHERE employee_id = :i AND token_hash <> :h", i=user["id"], h=_hash(own or ""))
                st.session_state["user"] = {**user, "must_change": False}
                st.rerun()


def require_login() -> dict:
    """Show login / setup if needed (and stop); otherwise return the user."""
    _cookie_scripts()
    user = current_user()
    if not user:
        user = _restore_session()
        if user:
            st.session_state["user"] = user
    if user:
        if user.get("must_change"):
            _must_change_screen(user)
            st.stop()
        tok = st.session_state.get("_token")
        if tok and st.query_params.get(QPARAM) != tok:
            st.query_params[QPARAM] = tok  # survives a refresh even where cookies do not
        return user
    if _no_employees():
        _setup_screen()
    else:
        _login_screen()
    st.stop()
