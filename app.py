import logging
import time

import streamlit as st
from PIL import Image

from merp import auth, live, notifications, util
from screens import ui

st.set_page_config(page_title="MERP", page_icon=Image.open("assets/favicon.png"), layout="wide")
ui.inject()

user = auth.require_login()
st.logo("assets/logo-mark-white.png", size="large")

PAGES = {
    "overview": st.Page("views/overview.py", title="Overview", icon=":material/dashboard:",
                        default=user["role"] != "operator"),
    "jobs": st.Page("views/jobs.py", title="Jobs & tasks", icon=":material/assignment:"),
    "find": st.Page("views/find.py", title="Find", icon=":material/search:"),
    "my_tasks": st.Page("views/my_tasks.py", title="My work", icon=":material/construction:",
                        default=user["role"] == "operator"),
    "station_board": st.Page("views/station_board.py", title="Station board", icon=":material/view_kanban:"),
    "late_jobs": st.Page("views/late_jobs.py", title="Late jobs", icon=":material/schedule:"),
    "employees": st.Page("views/employees.py", title="Employees", icon=":material/badge:"),
    "departments": st.Page("views/departments.py", title="Departments", icon=":material/domain:"),
    "materials": st.Page("views/materials.py", title="Materials", icon=":material/inventory_2:"),
    "setups": st.Page("views/setups.py", title="Setups", icon=":material/tune:"),
    "reports": st.Page("views/reports.py", title="Reports", icon=":material/bar_chart:"),
    "accounts": st.Page("views/accounts.py", title="Accounts", icon=":material/manage_accounts:"),
    "audit": st.Page("views/audit.py", title="Audit log", icon=":material/history:"),
}
if user["role"] in notifications.OFFICE:
    try:
        notifications.sync_throttled(str(util.today()))      # tasks that became late, people left on a clock (at most once a minute)
    except Exception:
        logging.getLogger("merp").exception("The notifications could not be updated")
    unread = notifications.unread_count(user["id"])
    PAGES["notifications"] = st.Page("views/notifications.py", title="Notifications" + (f" ({unread})" if unread else ""),
                                     icon=":material/notifications:", url_path="notifications")
# The menu has three groups: what you do all day, the reference lists behind it and (administrators) the settings.
MENU = {
    "admin": {"Work": ["find", "overview", "jobs", "my_tasks", "station_board", "late_jobs", "notifications"],
              "Reference": ["employees", "departments", "materials", "reports"],
              "Settings": ["setups", "accounts", "audit"]},
    "supervisor": {"Work": ["find", "overview", "jobs", "my_tasks", "station_board", "late_jobs", "notifications"],
                   "Reference": ["employees", "departments", "materials", "reports"]},
    "operator": {"": ["find", "my_tasks", "station_board"]},
}

st.session_state["_last_run"] = time.time()
version = live.current_version()     # read before the page queries, so a change in between is caught
groups = MENU[user["role"]]
if user["role"] == "operator":
    nav = st.navigation([PAGES[k] for k in groups[""]])
else:
    nav = st.navigation({g: [PAGES[k] for k in keys] for g, keys in groups.items()}, expanded=True)   # (all pages: none behind "View more")
ui.bottom_nav()   # phones: the Menu button (opens the side menu) and Find, at the bottom

with st.sidebar:
    st.markdown(f'<div class="user-block"><b>{ui.e(user["full_name"])}</b>'
                f'<span>{ui.e(user["role"].capitalize())}</span></div>', unsafe_allow_html=True)
    if st.button("Sign out", width="stretch"):
        auth.logout()
        st.rerun()
    live.watch(version)      # checks every few seconds whether anyone changed anything

nav.run()
