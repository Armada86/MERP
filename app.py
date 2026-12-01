import streamlit as st

from merp import auth

st.set_page_config(page_title="MERP", page_icon="🏭", layout="wide")

user = auth.require_login()

PAGES = {
    "overview": st.Page("views/overview.py", title="Overview", icon="📊", default=user["role"] != "operator"),
    "jobs": st.Page("views/jobs.py", title="Jobs & Tasks", icon="📋"),
    "my_tasks": st.Page("views/my_tasks.py", title="My Tasks", icon="🛠️", default=user["role"] == "operator"),
    "materials": st.Page("views/materials.py", title="Raw Materials", icon="🧱"),
    "employees": st.Page("views/employees.py", title="Employees", icon="👷"),
    "departments": st.Page("views/departments.py", title="Departments", icon="🏢"),
}
ACCESS = {
    "admin": ["overview", "jobs", "my_tasks", "materials", "employees", "departments"],
    "supervisor": ["overview", "jobs", "my_tasks", "materials"],
    "operator": ["my_tasks"],
}

with st.sidebar:
    st.markdown(f"**{user['full_name']}**  \n`{user['role']}`")
    if st.button("Log out", width="stretch"):
        auth.logout()
        st.rerun()

st.navigation([PAGES[k] for k in ACCESS[user["role"]]]).run()
