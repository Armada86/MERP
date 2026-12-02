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
    "employees": st.Page("views/employees.py", title="Employees", icon=":material/badge:"),
    "departments": st.Page("views/departments.py", title="Departments", icon=":material/domain:"),
    "materials": st.Page("views/materials.py", title="Materials", icon=":material/inventory_2:"),
    "jobs": st.Page("views/jobs.py", title="Jobs & tasks", icon=":material/assignment:"),
    "setups": st.Page("views/setups.py", title="Setups", icon=":material/tune:"),
    "my_tasks": st.Page("views/my_tasks.py", title="My tasks", icon=":material/construction:",
                        default=user["role"] == "operator"),
}
ACCESS = {
    "admin": ["overview", "employees", "departments", "materials", "jobs", "setups", "my_tasks"],
    "supervisor": ["overview", "employees", "departments", "materials", "jobs", "my_tasks"],
    "operator": ["my_tasks"],
}

st.session_state["_last_run"] = time.time()
version = live.current_version()     # read before the page queries, so a change in between is caught
nav = st.navigation([PAGES[k] for k in ACCESS[user["role"]]])

with st.sidebar:
    st.markdown(f'<div class="user-block"><b>{ui.e(user["full_name"])}</b>'
                f'<span>{ui.e(user["role"].capitalize())}</span></div>', unsafe_allow_html=True)
    if st.button("Sign out", width="stretch"):
        auth.logout()
        st.rerun()
    live.watch(version)      # checks every few seconds whether anyone changed anything

nav.run()
