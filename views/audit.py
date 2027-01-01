"""Audit log: who did what and when (administrators only). Written by merp/audit.py; stock changes are in each material's History tab."""
import pandas as pd
import streamlit as st

from merp import audit, auth, util
from merp.queries import audit_log as audit_q

user = auth.current_user()
if user["role"] != "admin":
    st.error("The audit log is for administrators only.")
    st.stop()

st.title("Audit log")
st.caption("Who changed accounts, passwords, stock, the shop plan, and who reopened or deleted what. Times are Toronto time. "
           "Stock changes of one material are in its History tab on the Materials page.")

LIMIT = 500
actions = audit_q.action_names()["action"].tolist()
people = audit_q.actor_names()["actor_name"].tolist()
c1, c2, c3 = st.columns(3)
action = c1.selectbox("What", [None] + actions, format_func=lambda a: "Everything" if a is None else audit.ACTION_LABEL.get(a, a), key="aud_action")
who = c2.selectbox("Who", [None] + people, format_func=lambda a: "Everyone" if a is None else a, key="aud_who")
days = c3.selectbox("When", [1, 7, 30, 365, None], index=2, key="aud_days",
                    format_func=lambda d: "All time" if d is None else ("Today" if d == 1 else f"Last {d} days"))

rows = audit_q.entries(action, who, days, LIMIT)          # (the query has now(), so it is read fresh every time)

if rows.empty:
    st.info("Nothing in the log for this choice.")
else:
    def detail(d) -> str:
        if not isinstance(d, dict):
            return ""
        return " · ".join(f"{k}: {v}" for k, v in d.items())

    st.dataframe(pd.DataFrame({
        "When": rows["at"].map(lambda t: util.local(t).strftime("%Y-%m-%d %H:%M:%S")),
        "Who": rows["actor_name"].replace("", "(system or not signed in)"),
        "What": rows["action"].map(lambda a: audit.ACTION_LABEL.get(a, a)),
        "Item": rows["entity"].fillna("") + rows["entity_id"].map(lambda i: "" if pd.isna(i) or i is None else f" #{i}"),
        "Details": rows["detail"].map(detail)}), hide_index=True, width="stretch")
    if len(rows) == LIMIT:
        st.caption(f"The latest {LIMIT} lines. Narrow the choice above to see older ones.")
