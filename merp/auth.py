"""Login, first-run admin setup and role checks."""
import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

import bcrypt
import streamlit as st
from sqlalchemy import text

from . import audit, db, permissions

ROLES = ["admin", "supervisor", "operator"]
MAX_ATTEMPTS = 5       # every 5th wrong password in a row locks the account; the lock doubles each time: 1, 2, 4, 8, then 15 minutes
MAX_LOCK_MINUTES = 15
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
    """A new password; a lock and the wrong-password count are cleared and every device is signed out. A person may set their own; anybody else's is for an administrator."""
    permissions.require_self_or("account.password", employee_id)
    db.run("UPDATE employees SET password_hash = :p, must_change = :m, failed_attempts = 0, locked_until = NULL WHERE id = :i",
           p=hash_password(password), m=must_change, i=employee_id)
    revoke_sessions(employee_id)


def current_user() -> dict | None:
    return st.session_state.get("user")


COOKIE = "merp_session"
LEGACY_QPARAM = "s"      # older versions kept the session token in the address (?s=...): anyone who saw the link was signed in. Never read any more.
SESSION_DAYS = 14        # a session ends after this long, whatever happens
IDLE_DAYS = 4            # ... or after this long without being used (covers a long weekend)
TOUCH_MINUTES = 60       # "last seen" is written at most this often per session


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


_DEPT_IDS = "ARRAY(SELECT ed.department_id FROM employee_departments ed WHERE ed.employee_id = e.id ORDER BY ed.department_id) AS department_ids"


def _user_dict(r) -> dict:
    """The signed-in person. department_ids are the departments of their steps (a person can work in several); department_id is the first of them, or None."""
    ids = [int(x) for x in (r["department_ids"] if "department_ids" in r.index else None) or []]
    return {"id": int(r["id"]), "full_name": r["full_name"], "username": r["username"], "role": r["role"],
            "department_id": ids[0] if ids else None, "department_ids": ids, "must_change": bool(r["must_change"])}


def _start_session(employee_id: int) -> None:
    """Remember this browser: store a hash of a random token and ask the browser to keep the token."""
    token = secrets.token_urlsafe(32)
    db.run("DELETE FROM login_sessions WHERE expires_at < now() OR last_seen < now() - make_interval(days => :i)", i=IDLE_DAYS)
    db.run("INSERT INTO login_sessions (token_hash, employee_id, expires_at) "
           "VALUES (:h, :e, now() + make_interval(days => :d))", h=_hash(token), e=employee_id, d=SESSION_DAYS)
    st.session_state["_set_cookie"] = token
    st.session_state["_token"] = token


_SESSION_SQL = f"""SELECT e.id, e.full_name, e.username, e.role, {_DEPT_IDS}, e.must_change,
                         (s.last_seen < now() - make_interval(mins => :touch)) AS stale
                  FROM login_sessions s JOIN employees e ON e.id = s.employee_id
                  WHERE s.token_hash = :h AND s.expires_at > now() AND e.active
                    AND s.last_seen > now() - make_interval(days => :idle)"""


def _check_session(token: str) -> dict | None:
    """The person behind a session token, as they are in the database right now (None: expired, signed out, or switched off)."""
    row = db.df_fresh(_SESSION_SQL, h=_hash(token), touch=TOUCH_MINUTES, idle=IDLE_DAYS)
    if row.empty:
        return None
    if bool(row.iloc[0]["stale"]):
        db.run("UPDATE login_sessions SET last_seen = now() WHERE token_hash = :h", h=_hash(token))
    return _user_dict(row.iloc[0])


def _adopt(token) -> dict | None:
    """Sign in with a token the browser sent back, if the database still knows it."""
    if not isinstance(token, str) or not token:
        return None
    user = _check_session(token)
    if user:
        st.session_state["_token"] = token
    return user


def _restore_session() -> dict | None:
    """After a page refresh the Streamlit session is new, but the browser still sends its cookie."""
    return _adopt(st.context.cookies.get(COOKIE))


# Some hosts (Streamlit Community Cloud) strip cookies from the connection the app reads, so a reload would sign everyone out. The same token is
# therefore also kept in the browser's own storage, and a small component hands it back to the app after a reload. Same safety as the cookie:
# the script can read it (so it is not HttpOnly either), it is random, only its hash is stored here, and it ends with the session.
_BRIDGE_JS = """
export default function(component) {
  const { data, setStateValue } = component;
  let value = "";
  try {
    if (data && data.clear) localStorage.removeItem("merp_session");
    if (data && data.set) localStorage.setItem("merp_session", data.set);
    value = localStorage.getItem("merp_session") || "";
  } catch (e) {}
  setStateValue("stored", value);
}
"""
_bridge_component = st.components.v2.component("merp_session_bridge", js=_BRIDGE_JS)

# Until the browser has answered, the page is hidden (at most 3 seconds, by CSS alone, so a blocked script cannot leave a blank page):
# no flash of the sign-in form for someone who is about to be signed in.
_HIDE_UNTIL_ANSWERED = ("<style>[data-testid='stMain']{visibility:hidden;animation:merp-reveal 0s 3s forwards}"
                        "@keyframes merp-reveal{to{visibility:visible}}</style>")


def _bridge(set_token: str = "", clear: bool = False) -> str | None:
    """What the browser's storage holds: None until the browser has answered, "" when it holds nothing."""
    mode = "set" if set_token else "clear" if clear else "read"
    key = f"merp_bridge_{mode}"
    state = st.session_state.get(key)
    if mode != "set" and (state is None or state.get("stored") is None):
        st.html(_HIDE_UNTIL_ANSWERED)                       # drawn before anything else, so the sign-in form never shows for a moment
    res = _bridge_component(data={"set": set_token, "clear": clear}, key=key, default={"stored": None}, on_stored_change=lambda: None)
    return res.stored


def revoke_sessions(employee_id: int) -> None:
    """Sign a person out everywhere (after a password reset or deactivation). Open pages notice on their next click or refresh."""
    db.run("DELETE FROM login_sessions WHERE employee_id = :e", e=employee_id)


def logout() -> None:
    for token in (st.context.cookies.get(COOKIE), st.session_state.pop("_token", None)):
        if isinstance(token, str) and token:
            db.run("DELETE FROM login_sessions WHERE token_hash = :h", h=_hash(token))
    st.session_state.pop("user", None)
    st.session_state["_clear_cookie"] = True


def _cookie_scripts(token: str | None, clear: bool) -> None:
    """Set or clear the browser cookie. Runs in the page after sign-in / sign-out."""
    if token:
        age = SESSION_DAYS * 86400
        st.html(f"<script>document.cookie = '{COOKIE}={token}; Max-Age={age}; Path=/; SameSite=Lax'"
                f" + (location.protocol === 'https:' ? '; Secure' : '');</script>", unsafe_allow_javascript=True)
    if clear:
        st.html(f"<script>document.cookie = '{COOKIE}=; Max-Age=0; Path=/';</script>", unsafe_allow_javascript=True)


def register_failure(employee_id: int) -> dict | None:
    """One more wrong password. Every MAX_ATTEMPTS-th one in a row locks the account, for twice as long each time (1, 2, 4, 8 minutes, then
    MAX_LOCK_MINUTES). One statement, so two wrong attempts at the same moment cannot skip the lock. Returns {locked, failed_attempts}."""
    return db.one(
        """UPDATE employees SET failed_attempts = failed_attempts + 1,
               locked_until = CASE WHEN mod(failed_attempts + 1, :n) = 0
                   THEN now() + make_interval(mins => LEAST(:cap, 1 << ((failed_attempts + 1) / :n - 1))) ELSE locked_until END
           WHERE id = :i RETURNING COALESCE(locked_until > now(), FALSE) AS locked, failed_attempts""",
        i=employee_id, n=MAX_ATTEMPTS, cap=MAX_LOCK_MINUTES)


_FIRST_ADMIN_LOCK = 727001      # any fixed number: whoever creates the first administrator holds it until the transaction ends


def create_first_admin(name: str, username: str, password: str) -> int | None:
    """The administrator of an empty installation. Only while there is no account at all. The check and the insert run one person at a time
    (an advisory lock): "insert unless an account exists" alone lets two requests at the same moment both pass the check."""
    with db.get_engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _FIRST_ADMIN_LOCK})
        new_id = conn.execute(text(
            "INSERT INTO employees (full_name, username, password_hash, role) "
            "SELECT :n, :u, :p, 'admin' WHERE NOT EXISTS (SELECT 1 FROM employees) RETURNING id"),
            {"n": name.strip(), "u": username.strip().lower(), "p": hash_password(password)}).scalar()
        if new_id:
            audit.record("auth.setup_admin", "account", new_id, {"username": username.strip().lower()},
                         conn=conn, actor={"id": new_id, "full_name": name.strip()})
    return new_id


def _no_employees() -> bool:
    return db.scalar("SELECT COUNT(*) = 0 FROM employees")


def _setup_code() -> str | None:
    """The code that has to be typed to create the first administrator: `setup_code` in the app's secrets or the SETUP_CODE environment variable.
    Without it, whoever opens a new empty installation first becomes its administrator."""
    try:
        code = st.secrets["setup_code"]
    except Exception:
        code = os.environ.get("SETUP_CODE")
    return str(code) if code else None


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
    code = _setup_code()
    with mid:
        sub = "No accounts exist yet. Create the administrator account to get started."
        _brand(sub)
        if not code:
            st.warning("No setup code is configured, so anyone who can open this page can create the administrator. "
                       "Set `setup_code` in the app's secrets (or the SETUP_CODE environment variable) before putting it on a network.")
        with st.form("setup"):
            st.markdown(f"**{sub}**")
            typed = st.text_input("Setup code", type="password", help="The code set in the app's secrets by whoever installed it.") if code else ""
            name = st.text_input("Full name")
            username = st.text_input("Username")
            pw = st.text_input("Password (at least 8 characters)", type="password")
            pw2 = st.text_input("Confirm password", type="password")
            if st.form_submit_button("Create administrator", type="primary", width="stretch"):
                if code and not hmac.compare_digest(typed.encode(), code.encode()):
                    st.error("The setup code is not right.")
                elif not (name.strip() and username.strip()):
                    st.error("Enter your full name and a username.")
                elif len(pw) < MIN_PASSWORD or pw != pw2:
                    st.error(f"Passwords must match and be at least {MIN_PASSWORD} characters.")
                else:
                    create_first_admin(name, username, pw)
                    st.rerun()


BAD_LOGIN = ("Username or password is incorrect. Check both and try again. If you are sure they are right, the account may be locked "
             "after too many wrong passwords: wait a few minutes or ask an administrator to unlock it.")


def _login_screen() -> None:
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        _brand("")
        if st.session_state.pop("_session_ended", False):
            st.info("You were signed out. Sign in again to continue.")
        with st.form("login"):
            st.markdown("**Sign in to see your jobs and tasks.**")
            username = st.text_input("Username or employee number")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary", width="stretch"):
                row = db.df_fresh(
                    f"SELECT e.id, e.full_name, e.username, e.password_hash, e.role, {_DEPT_IDS}, e.active, e.must_change, "
                    "(e.locked_until > now()) AS locked FROM employees e WHERE e.username = :u",
                    u=username.strip().lower())
                if row.empty:
                    _spend_the_time(pw)
                    st.error(BAD_LOGIN)
                    return
                r = row.iloc[0]
                ok = verify_password(pw, r["password_hash"])      # always checked, locked or not, so the time taken tells nothing
                if bool(r["locked"]):
                    st.error(BAD_LOGIN)                            # the same words as a wrong password: a locked account cannot be told apart
                elif not ok:
                    hit = register_failure(int(r["id"]))
                    if hit and hit["locked"] and int(hit["failed_attempts"]) % MAX_ATTEMPTS == 0:
                        audit.record("auth.lockout", "account", int(r["id"]), {"username": r["username"]}, actor={})
                    st.error(BAD_LOGIN)
                elif not r["active"]:
                    st.error("This account is switched off. Ask an administrator to activate it.")
                else:
                    db.run("UPDATE employees SET failed_attempts = 0, locked_until = NULL, last_login = now() WHERE id = :i", i=int(r["id"]))
                    st.session_state["user"] = _user_dict(r)
                    _start_session(int(r["id"]))
                    audit.record("auth.login", "account", int(r["id"]), actor=st.session_state["user"])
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
                audit.record("auth.password_changed", "account", user["id"], actor=user)
                st.session_state["user"] = {**user, "must_change": False}
                st.rerun()


def require_login() -> dict:
    """Show login / setup if needed (and stop); otherwise return the user.
    Whoever is signed in is checked against the database on every run, so switching an account off, signing it out everywhere or
    changing its role or department takes effect on that person's next click, not when they next reload the page."""
    ss = st.session_state
    set_token, clear = ss.pop("_set_cookie", None) or "", bool(ss.pop("_clear_cookie", False))
    _cookie_scripts(set_token, clear)
    if st.query_params.get(LEGACY_QPARAM) is not None:      # a link from an older version carries a session token: drop it from the address
        st.query_params.pop(LEGACY_QPARAM, None)
    user = ss.get("user")
    if user:
        tok = ss.get("_token")
        user = _check_session(tok) if tok else None
        if user is None:                                    # signed out elsewhere, switched off, or expired
            ss.pop("user", None)
            ss.pop("_token", None)
            ss["_session_ended"] = True
        else:
            ss["user"] = user
            if set_token:                                   # just signed in: keep the token in the browser's storage too
                _bridge(set_token)
    else:
        user = _restore_session()                           # the cookie
        if not user:
            stored = _bridge(set_token, clear)              # the browser's storage, for hosts that hide cookies from the app
            user = None if clear else _adopt(stored)
        if user:
            ss["user"] = user
    if user:
        if user.get("must_change"):
            _must_change_screen(user)
            st.stop()
        return user
    if _no_employees():
        _setup_screen()
    else:
        _login_screen()
    st.stop()
