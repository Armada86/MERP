"""Print barcode: the dialog that makes the label of a skid from a finished task, and the offer that shows up when a task has just been finished."""

import streamlit as st
import streamlit.components.v1 as components

from merp import auth, labels, live, services, steps, util
from screens import ui


def offer(where: str) -> None:
    """Under the title of a page: 'Task X is finished' with the Print barcode button. Shown until a label was printed or the message is dismissed."""
    ss = st.session_state
    o = ss.get("label_offer")
    if not o:
        return
    with st.container(border=True):
        st.markdown(f"**{o['name']}** is finished. The next step needs a label on the skid of finished parts.")
        a, b = st.columns(2)
        if a.button("Print barcode", icon=":material/qr_code_2:", type="primary", width="stretch", key=f"lbl_offer_{where}"):
            ss.pop("label_offer")
            open_label(o["task_id"])
        if b.button("Not now", width="stretch", key=f"lbl_skip_{where}"):
            ss.pop("label_offer")
            st.rerun()


def open_label(task_id: int) -> None:
    for k in [k for k in st.session_state if str(k).startswith(f"lb_{task_id}_")]:
        del st.session_state[k]
    ui.show_dialog(_dialog, task_id)


@st.dialog("Print barcode", width="large")
def _dialog(task_id: int) -> None:
    ss, user = st.session_state, auth.current_user()
    info = services.label_info(task_id)
    if info is None:
        st.error("This task no longer exists.")
        return
    k = lambda n: f"lb_{task_id}_{n}"      # noqa: E731
    skids = services.skids_for_task(task_id)[::-1]                          # the newest first
    pending = ss.pop(k("skid_pending"), None)                               # the skid that was just made: the box has to show it, not the first one
    if pending is not None:
        ss[k("skid")] = pending
    st.caption("The label is filled in from the job and the task. Change anything that is not right, add the part numbers, then make the label.")
    left, right = st.columns([1.15, 1], gap="large")          # the form and the label side by side (one under the other on a phone)
    with left:
        a, b = st.columns(2)
        f = {"job_number": a.text_input("Job number", info["job_number"] or "", key=k("job"), max_chars=40),
             "department": b.text_input("Department", info["department"] or "", key=k("dept"), max_chars=60),
             "project": a.text_input("Project name", info["project"] or "", key=k("project"), max_chars=80),
             "task": b.text_input("Task name", info["task"] or "", key=k("task"), max_chars=80)}
        f["task_code"] = info["task_code"]                                  # the serial number of the task: automatic, printed on the TASK line
        names = steps.names()
        opts = [None] + [r.letter for r in steps.steps_df().itertuples()]
        if info.get("step") and info["step"] not in opts:
            opts.append(info["step"])
        start = (util.nn(skids[0].get("step")) if skids else None) or info.get("step")
        f["step"] = st.selectbox("Step (the big letter on the label)", opts, index=opts.index(start) if start in opts else 0, key=k("step"),
                                 format_func=lambda x: "No step" if x is None else f"{x} · {names.get(x, '')}",
                                 help="The manufacturing step the pieces on this label came out of. It starts as the step of the task.")
        f["step_name"] = names.get(f["step"], "") if f["step"] else ''
        st.caption(f"Task number {info['task_code']} (automatic). A task can make several labels, each with its own part numbers.")
        if info.get("scope"):                      # only tasks that belong to a scope; it is printed on the label as SCOPE
            f["scope"] = st.text_input("Scope", info["scope"], key=k("scope"), max_chars=80)
        f["finished_by"] = st.text_input("Finished by", info["finished_by"] or user["full_name"], key=k("by"), max_chars=60)
        f["parts"] = st.text_area("Part numbers on this label", key=k("parts"), height=90, max_chars=600,
                                  value=skids[0]["part_numbers"] if skids else (info.get("parts") or ""),
                                  help="One per line, with the quantity: P001-01-24-003 x10. They are printed on the label and kept with it: voiding the label takes these parts back.")
        a, b = st.columns([2, 1])
        size = a.selectbox("Label size", list(labels.SIZES), key="label_size", help="Set the same paper size in the print window.")
        copies = b.number_input("Copies", 1, 20, 1, key=k("copies"))
        options = {s["id"]: f"{s['code']} (print it again)" for s in skids} | {None: "A new skid (new barcode)"}
        skid_id = st.selectbox("Skid", list(options), format_func=options.get, key=k("skid"),
                               help="Print the same skid's label again, or make the label of another skid from this task.") if skids else None
        if st.button("Make the label", type="primary", icon=":material/qr_code_2:", width="stretch", key=k("make")):
            ss[k("made")] = made = services.save_skid(task_id, int(info["job_id"]), f["parts"].strip(), user["id"], skid_id, f["step"])
            ss[k("skid_pending")] = int(made["id"])
            live.hold(600)          # the label is shown in this dialog: a background refresh must not close it
            st.rerun(scope="fragment")
    with right:
        made = ss.get(k("made"))
        if made:
            f["date"] = util.today().strftime("%Y-%m-%d")
            html, height = labels.label_html(made["code"], f, size, int(copies))
            st.success(f"Skid {made['code']}: the label is ready. Press Print below the label.")
            if made.get("unlinked"):
                st.warning("Not linked to a part of this job (it has no quantity, or the part number is not in the scope): " + ", ".join(made["unlinked"])
                           + ". Voiding this label will not take these back.")
            if made.get("over"):
                st.warning("The labels of this task carry more than was counted as made: " + "; ".join(made["over"]) + ".")
            components.html(html, height=height)
            st.caption("If you change a box on the left, press Make the label again to update it.")
        else:
            st.caption("The label shows here when you press Make the label. That also gives the skid its barcode.")
