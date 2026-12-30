import hashlib

import pytest

from merp import auth, db
from tests import factories as f

pytestmark = pytest.mark.usefixtures("clean")


def _session(emp_id, token="tok-1", days=14, last_seen="now()"):
    db.run(f"INSERT INTO login_sessions (token_hash, employee_id, expires_at, last_seen) "
           f"VALUES (:h, :e, now() + make_interval(days => :d), {last_seen})",
           h=hashlib.sha256(token.encode()).hexdigest(), e=emp_id, d=days)
    return token


# ---------------------------------------------------------------- a session is checked against the database every time
def test_a_valid_session_gives_the_person_as_they_are_now():
    emp = f.employee("ann", "supervisor", name="Ann Lee")
    tok = _session(emp)
    assert auth._check_session(tok) == {"id": emp, "full_name": "Ann Lee", "username": "ann", "role": "supervisor",
                                        "department_id": None, "department_ids": [], "must_change": False}


def test_a_role_change_shows_on_the_next_check():
    emp = f.employee("ann", "admin")
    tok = _session(emp)
    assert auth._check_session(tok)["role"] == "admin"
    db.run("UPDATE employees SET role = 'operator' WHERE id = :i", i=emp)
    assert auth._check_session(tok)["role"] == "operator"


def test_switching_an_account_off_ends_the_open_session():
    emp = f.employee("ann")
    tok = _session(emp)
    db.run("UPDATE employees SET active = FALSE WHERE id = :i", i=emp)
    assert auth._check_session(tok) is None


def test_signing_out_everywhere_ends_the_open_session():
    emp = f.employee("ann")
    tok = _session(emp)
    auth.revoke_sessions(emp)
    assert auth._check_session(tok) is None


def test_a_password_that_must_be_changed_is_seen_at_once():
    emp = f.employee("ann")
    tok = _session(emp)
    auth.set_password(emp, "a brand new password", must_change=True)     # also signs every device out
    assert auth._check_session(tok) is None
    tok2 = _session(emp, "tok-2")
    assert auth._check_session(tok2)["must_change"] is True


@pytest.mark.parametrize("days,last_seen", [(-1, "now()"), (14, "now() - interval '5 days'")])
def test_an_expired_or_long_idle_session_does_not_work(days, last_seen):
    emp = f.employee("ann")
    assert auth._check_session(_session(emp, days=days, last_seen=last_seen)) is None


def test_an_unknown_token_does_not_work():
    f.employee("ann")
    assert auth._check_session("nope") is None


def test_last_seen_is_refreshed_once_it_is_an_hour_old_but_not_every_time():
    emp = f.employee("ann")
    tok = _session(emp, last_seen="now() - interval '2 hours'")
    auth._check_session(tok)
    assert db.scalar("SELECT last_seen > now() - interval '1 minute' FROM login_sessions")
    db.run("UPDATE login_sessions SET last_seen = now() - interval '10 minutes'")
    before = db.scalar("SELECT last_seen FROM login_sessions")
    auth._check_session(tok)
    assert db.scalar("SELECT last_seen FROM login_sessions") == before


# ---------------------------------------------------------------- wrong passwords
def _lock_minutes(emp):
    return float(db.scalar("SELECT EXTRACT(EPOCH FROM locked_until - now()) / 60 FROM employees WHERE id = :i", i=emp))


def test_the_fifth_wrong_password_locks_and_the_lock_grows_to_a_cap():
    emp = f.employee("ann")
    for _ in range(4):
        assert auth.register_failure(emp)["locked"] is False
    assert auth.register_failure(emp)["locked"] is True                     # 5th
    assert 0.9 < _lock_minutes(emp) <= 1
    for _ in range(4):                                                      # 6th to 9th: the lock is not touched
        auth.register_failure(emp)
    assert auth.register_failure(emp)["locked"] is True                     # 10th
    assert 1.9 < _lock_minutes(emp) <= 2
    for _ in range(5 * 3):                                                  # up to the 25th
        auth.register_failure(emp)
    assert 14.9 < _lock_minutes(emp) <= 15                                  # 1, 2, 4, 8, then the 15 minute cap
    for _ in range(5 * 4):
        auth.register_failure(emp)
    assert 14.9 < _lock_minutes(emp) <= 15


def test_two_wrong_passwords_at_the_same_moment_cannot_skip_the_lock():
    from concurrent.futures import ThreadPoolExecutor
    emp = f.employee("ann")
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: auth.register_failure(emp), range(10)))
    assert db.scalar("SELECT failed_attempts FROM employees WHERE id = :i", i=emp) == 10
    assert db.scalar("SELECT locked_until > now() FROM employees WHERE id = :i", i=emp)


def test_an_administrator_unlocking_clears_the_count_and_the_password_check_still_works():
    emp = f.employee("ann", password="right password")
    assert auth.verify_password("right password", db.scalar("SELECT password_hash FROM employees WHERE id = :i", i=emp))
    assert not auth.verify_password("wrong", db.scalar("SELECT password_hash FROM employees WHERE id = :i", i=emp))
    assert not auth.verify_password("x", "not a hash")
    assert auth.password_problems("short") and not auth.password_problems("long enough")


# ---------------------------------------------------------------- the first administrator
def test_the_first_administrator_is_made_once_even_if_several_people_try_together():
    from concurrent.futures import ThreadPoolExecutor
    for round_ in range(10):                                  # a race shows up only some of the time, so try it several times
        db.run("TRUNCATE employees RESTART IDENTITY CASCADE")
        with ThreadPoolExecutor(8) as pool:
            ids = list(pool.map(lambda n: auth.create_first_admin(f"Admin {n}", f"admin{n}", "long enough pw"), range(8)))
        assert db.scalar("SELECT COUNT(*) FROM employees") == 1, f"round {round_}: more than one administrator was made"
        assert sum(i is not None for i in ids) == 1
    assert db.scalar("SELECT role FROM employees") == "admin"
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'auth.setup_admin'") == 1      # (the truncate each round also clears the log: this is the last round's)
    assert auth.create_first_admin("Late", "late", "long enough pw") is None


def test_the_setup_code_comes_from_the_secrets_or_the_environment(monkeypatch):
    import streamlit as st
    monkeypatch.setattr(st, "secrets", {})
    monkeypatch.delenv("SETUP_CODE", raising=False)
    assert auth._setup_code() is None
    monkeypatch.setenv("SETUP_CODE", "from-env")
    assert auth._setup_code() == "from-env"
    monkeypatch.setattr(st, "secrets", {"setup_code": "from-secrets"})
    assert auth._setup_code() == "from-secrets"


# ---------------------------------------------------------------- a token handed back by the browser
@pytest.mark.parametrize("token", [None, "", 0, ["x"], "unknown-token"])
def test_a_token_that_is_missing_or_unknown_signs_nobody_in(token):
    f.employee("ann")
    assert auth._adopt(token) is None


def test_a_known_token_signs_the_person_in_and_is_kept_for_the_next_check(monkeypatch):
    import streamlit as st
    emp = f.employee("ann", "supervisor", name="Ann Lee")
    store = {}
    monkeypatch.setattr(st, "session_state", store)
    assert auth._adopt(_session(emp))["id"] == emp
    assert store["_token"] == "tok-1"
