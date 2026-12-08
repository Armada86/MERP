import time

import streamlit as st
from PIL import Image

from merp import auth, live, ui

st.set_page_config(page_title="MERP", page_icon=Image.open("assets/favicon.png"), layout="wide")
ui.inject()

user = auth.require_login()
st.logo("assets/logo-mark-white.png", size="large")

PAGES = {
    "overview": st.Page("views/overview.py", title="Overview", icon=":material/dashboard:",
                        default=user["role"] != "operator"),
    "jobs": st.Page("views/jobs.py", title="Jobs & tasks", icon=":material/assignment:"),
    "my_tasks": st.Page("views/my_tasks.py", title="My work", icon=":material/construction:",
                        default=user["role"] == "operator"),
    "employees": st.Page("views/employees.py", title="Employees", icon=":material/badge:"),
    "departments": st.Page("views/departments.py", title="Departments", icon=":material/domain:"),
    "materials": st.Page("views/materials.py", title="Materials", icon=":material/inventory_2:"),
    "setups": st.Page("views/setups.py", title="Setups", icon=":material/tune:"),
    "reports": st.Page("views/reports.py", title="Reports", icon=":material/bar_chart:"),
    "accounts": st.Page("views/accounts.py", title="Accounts", icon=":material/manage_accounts:"),
    "audit": st.Page("views/audit.py", title="Audit log", icon=":material/history:"),
}
# The menu has two groups: what you do all day, and the reference lists behind it.
MENU = {
    "admin": {"Work": ["overview", "jobs", "my_tasks"],
              "Reference": ["employees", "departments", "materials", "reports", "setups", "accounts", "audit"]},
    "supervisor": {"Work": ["overview", "jobs", "my_tasks"],
                   "Reference": ["employees", "departments", "materials", "reports"]},
    "operator": {"": ["my_tasks"]},
}

st.session_state["_last_run"] = time.time()
version = live.current_version()     # read before the page queries, so a change in between is caught
groups = MENU[user["role"]]
if user["role"] == "operator":
    nav = st.navigation([PAGES[k] for k in groups[""]])
else:
    nav = st.navigation({g: [PAGES[k] for k in keys] for g, keys in groups.items()})
ui.bottom_nav([PAGES[k] for k in groups.get("Work", groups.get("", []))])   # phones: tab bar at the bottom

with st.sidebar:
    st.markdown(f'<div class="user-block"><b>{ui.e(user["full_name"])}</b>'
                f'<span>{ui.e(user["role"].capitalize())}</span></div>', unsafe_allow_html=True)
    if st.button("Sign out", width="stretch"):
        auth.logout()
        st.rerun()
    live.watch(version)      # checks every few seconds whether anyone changed anything

nav.run()
