import streamlit as st

from merp import auth, db, label_ui, services, ui, util

user = auth.current_user()
st.title("My work")
label_ui.offer("my")

PRIO_LABEL = ui.PRIORITY_LABEL
tasks = db.df("""
    SELECT t.id, j.job_number, j.title AS job, j.priority, t.sequence, t.name, t.description,
           d.name AS department, t.status, t.start_date, t.due_date, t.estimated_hours,
           (t.worked_seconds + COALESCE(EXTRACT(EPOCH FROM now() - t.run_started_at), 0))::float8 AS elapsed_seconds,
           (t.run_started_at IS NOT NULL) AS running,
           EXISTS (SELECT 1 FROM time_entries e WHERE e.task_id = t.id AND e.employee_id = :uid AND e.ended_at IS NULL) AS me_on,
           EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid) AS mine,
           (SELECT string_agg(e.full_name, ', ') FROM task_assignments a
              JOIN employees e ON e.id = a.employee_id WHERE a.task_id = t.id) AS team,
           COALESCE((SELECT array_agg(pt.name ORDER BY pt.sequence) FROM task_prerequisites p
                     JOIN tasks pt ON pt.id = p.prerequisite_id
                     WHERE p.task_id = t.id AND pt.status <> 'completed'), '{}') AS waiting_on
    FROM tasks t
    JOIN jobs j ON j.id = t.job_id
    JOIN departments d ON d.id = t.department_id
    WHERE t.status <> 'completed' AND j.status <> 'cancelled'
      AND (EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id AND a.employee_id = :uid)
           OR (t.department_id = :dept
               AND NOT EXISTS (SELECT 1 FROM task_assignments a WHERE a.task_id = t.id)))
    ORDER BY CASE t.status WHEN 'in_progress' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
             CASE j.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END,
             t.due_date NULLS LAST, j.id, t.sequence""",
    uid=user["id"], dept=user["department_id"])
catalog = db.df("SELECT id, name, unit, stock_qty FROM raw_materials WHERE active ORDER BY name")
# the materials of all the tasks on the page and who is on each clock: one query each (it used to be one per task)
task_ids = [int(i) for i in tasks["id"]]
tm_all = db.df("""SELECT tm.task_id, tm.id, m.name, m.unit, tm.qty_required, m.stock_qty, tm.added_by
                  FROM task_materials tm JOIN raw_materials m ON m.id = tm.material_id
                  WHERE tm.task_id = ANY(:ids) ORDER BY m.name""", ids=task_ids)
clock = services.on_the_clock(task_ids)

is_mine = tasks["mine"].astype(bool)  # an empty result has an untyped column
mine = tasks[is_mine]
queue = tasks[~is_mine]
running = int((mine["status"] == "in_progress").sum())
if st.session_state.get("_flash_err"):
    st.error(st.session_state.pop("_flash_err"))
if st.session_state.get("_flash_warn"):
    st.warning(st.session_state.pop("_flash_warn"))
st.caption(f"{len(mine)} assigned to you" + (f", {running} running" if running else "") + ".")


# The actions run as button callbacks: Streamlit runs a callback BEFORE it runs the page again, so a tap runs the page once and shows the
# result. (Doing the work after the click and then calling st.rerun() ran the whole page twice: the screen blinked twice and took seconds.)
def _flash(msg: str) -> None:
    st.session_state["_flash_err"] = msg


def _claim(task_id: int) -> None:
    services.claim_task(task_id, user["id"])


def _start(task_id: int) -> None:
    res = services.clock_in(task_id, user["id"])
    if res["result"] == "waiting":
        _flash("A task before this one is not finished yet.")
    elif res["result"] == "refused":
        _flash("You cannot start this task now: it may be finished, or you are not assigned to it.")
    if res["left"]:
        st.session_state["_flash_warn"] = ("You can be on one task at a time, so " + ", ".join(f"“{n}”" for n in res["left"])
                                           + " was taken off your clock.")


def _stop_my_time(task_id: int) -> None:
    services.clock_out(task_id, user["id"])


def _finish(task_id: int, tm_ids: list, label: str) -> None:
    used = {i: st.session_state[f"used_{task_id}_{i}"] for i in tm_ids}
    done = services.complete_task(task_id, used, by=user["id"])
    if done:
        st.session_state["label_offer"] = {"task_id": int(task_id), "name": label}
        if done.short:
            st.session_state["_flash_warn"] = ui.short_stock_message(done.short)


def _add_material(task_id: int) -> None:
    pick, qty = st.session_state.get(f"mpick_{task_id}"), st.session_state.get(f"mqty_{task_id}")
    if pick is None or not qty or not services.add_task_material(task_id, int(pick), float(qty), user["id"]):
        _flash("That material could not be added. The task may have been finished or reassigned.")


def _remove_material(task_id: int) -> None:
    rm = st.session_state.get(f"mrm_{task_id}")
    if rm is not None:
        services.remove_task_material(task_id, int(rm), user["id"])


def materials_popover(t, tm):
    """Let the operator record a material they are using that was not planned."""
    with st.popover("Materials", icon=":material/inventory_2:", width="stretch"):
        if catalog.empty:
            st.caption("There are no materials in inventory yet.")
        else:
            label = {int(r.id): f"{r.name} ({r.unit}) · {float(r.stock_qty):g} in stock" for r in catalog.itertuples()}
            pick = st.selectbox("Material you are using", list(label), format_func=label.get, key=f"mpick_{t.id}",
                                index=None, placeholder="Search the inventory")
            qty = st.number_input("Quantity", min_value=0.0, step=1.0, format="%.3f", key=f"mqty_{t.id}")
            st.button("Add to this task", key=f"madd_{t.id}", type="primary", width="stretch",
                      disabled=pick is None or qty <= 0, on_click=_add_material, args=(t.id,))
        own = tm[tm["added_by"] == user["id"]]
        if not own.empty:
            st.divider()
            rm = st.selectbox("Remove a material you added", own["id"].tolist(), index=None,
                              format_func=lambda i: own.set_index("id").loc[i, "name"], key=f"mrm_{t.id}")
            st.button("Remove", key=f"mdel_{t.id}", disabled=rm is None, width="stretch", on_click=_remove_material, args=(t.id,))


def card(t, is_queue: bool):
    due_val = util.nn(t.due_date)
    late = due_val is not None and due_val < util.today()
    due = ("No due date" if due_val is None
           else f'<span class="{"late" if late else ""}">{"Late: was due" if late else "Due"} {due_val:%b %d}</span>')
    urgent = '<span class="t-urgent">URGENT</span>' if t.priority == "urgent" else ""
    prio = "" if t.priority in ("normal", "urgent") else f" · {PRIO_LABEL[t.priority]} priority"
    team_txt, desc_txt = util.nn(t.team), util.nn(t.description)
    team = f" · With {ui.e(team_txt)}" if team_txt else ""
    kind = "queue" if is_queue else t.status
    waiting = list(t.waiting_on)
    tm = tm_all[tm_all["task_id"] == t.id]
    on_clock = clock.get(int(t.id), [])

    with st.container(key=f"ticket-{kind}-{t.id}"):
        mats = "".join(
            f'<li><span>{ui.e(r.name)}{" <i>(added by you)</i>" if r.added_by == user["id"] else ""}</span>'
            f'<span class="{"short" if r.stock_qty < r.qty_required else ""}">'
            f'{float(r.qty_required):g} {ui.e(r.unit)}'
            f'{" · only " + format(float(r.stock_qty), "g") + " in stock" if r.stock_qty < r.qty_required else ""}</span></li>'
            for r in tm.itertuples())
        st.markdown(
            f'<div class="t-head"><div class="t-job">{ui.e(t.job_number)}<span>{ui.e(t.job)}</span></div>'
            f'<div>{urgent} {"" if is_queue else ui.chip(t.status)}</div></div>'
            f'<div class="t-name">{ui.e(t.name)}</div>'
            f'<div class="t-meta">{ui.e(t.department)} · {due}{prio}{team}</div>'
            + (f'<div class="t-meta"><b>On the clock:</b> {ui.e(", ".join(on_clock))}</div>' if on_clock else "")
            + (f'<p class="t-wait"><b>Waiting for:</b> {ui.e(", ".join(waiting))}</p>' if waiting else "")
            + (f'<p>{ui.e(desc_txt)}</p>' if desc_txt else "")
            + (f'<ul class="t-mats">{mats}</ul>' if mats else ""),
            unsafe_allow_html=True)

        if is_queue:
            st.button("Claim this task", key=f"claim_{t.id}", type="primary", width="stretch", on_click=_claim, args=(t.id,))
            return

        # How long it has run against the time allocated.
        ui.timer(t.elapsed_seconds, t.estimated_hours, t.status, bool(t.running), size="lg")

        usage_inputs = {}
        cols = st.columns(4)
        if t.status in ("pending", "paused", "blocked"):
            cols[0].button("Resume" if t.status == "paused" else "Start", key=f"start_{t.id}", type="primary",
                           icon=":material/play_arrow:", width="stretch", disabled=bool(waiting), on_click=_start, args=(t.id,))
        elif t.status == "in_progress" and not t.me_on:       # somebody else started it: join the work (your own time is counted from now)
            cols[0].button("Join", key=f"join_{t.id}", type="primary", icon=":material/group_add:", width="stretch",
                           help="Others are on this task. Join to count your own time.", on_click=_start, args=(t.id,))
        elif t.status == "in_progress" and len(on_clock) > 1:  # others stay on it: only your time stops
            cols[0].button("Stop my time", key=f"stop_{t.id}", icon=":material/person_remove:", width="stretch",
                           help="The task keeps running for the others.", on_click=_stop_my_time, args=(t.id,))
        elif t.status == "in_progress" and cols[0].button("Pause", key=f"pause_{t.id}", icon=":material/pause:", width="stretch"):
            ui.confirm("Pause this task?", f"The timer for “{t.name}” will stop until you resume it.",
                       "Yes, pause", lambda: services.clock_out(t.id, user["id"]))
        with cols[1].popover("Finish task", icon=":material/check_circle:", width="stretch",
                             disabled=bool(waiting) and t.status == "pending", key=f"finish-{'primary' if t.status == 'in_progress' else 'plain'}-{t.id}"):
            st.caption("Confirm the material you actually used. It is taken out of stock.")
            for r in tm.itertuples():
                usage_inputs[int(r.id)] = st.number_input(
                    f"{r.name} ({r.unit})", min_value=0.0, value=float(r.qty_required), step=1.0,
                    format="%.3f", key=f"used_{t.id}_{r.id}")
                if usage_inputs[int(r.id)] > float(r.stock_qty):
                    st.warning(f"The system shows only {float(r.stock_qty):g} {r.unit} of {r.name} in stock. You can still finish; "
                               "stock will show below zero until a supervisor checks the count.")
            if not len(tm):
                st.caption("No materials recorded. Use the Materials button to add any you used.")
            st.button("Mark as done", key=f"done_{t.id}", type="primary", width="stretch", on_click=_finish,
                      args=(t.id, list(usage_inputs), f"{t.name} ({t.job_number})"))
        with cols[2]:
            materials_popover(t, tm)
        with cols[3].popover("More", icon=":material/more_horiz:", width="stretch"):
            if t.status != "blocked" and st.button("Report a problem", key=f"block_{t.id}",
                                                   icon=":material/block:", width="stretch"):
                ui.confirm("Report a problem?", "The task is marked as blocked and your supervisor will see it. "
                           "The timer stops.", "Yes, report it",
                           lambda: services.set_task_status(t.id, "blocked"), keep_label="Go back")
            if t.status != "pending" and st.button("Cancel and reset", key=f"cancel_{t.id}",
                                                   icon=":material/restart_alt:", width="stretch"):
                ui.confirm("Cancel this task?", f"“{t.name}” goes back to Not started and its timer is reset to zero. "
                           "Use Pause instead if you want to keep the time.", "Yes, cancel and reset",
                           lambda: services.reset_task(t.id), keep_label="No, keep it")


if mine.empty:
    ui.empty_state("Nothing is assigned to you", "Claim a task from the department queue below, or ask your supervisor.")
active_now = mine[mine["status"].isin(["in_progress", "paused"])]
up_next = mine[~mine["status"].isin(["in_progress", "paused"])]
if not active_now.empty:
    st.html(f'<p class="sec">Working now ({len(active_now)})</p>')
    for t in active_now.itertuples():
        card(t, is_queue=False)
if not up_next.empty:
    st.html(f'<p class="sec">Up next ({len(up_next)})</p>')
    for t in up_next.itertuples():
        card(t, is_queue=False)

if user["department_id"] is not None:
    st.html(f'<p class="sec">Department queue ({len(queue)})</p>'
            '<p class="section-note">Unassigned tasks in your department. Claim one to add it to your list.</p>')
    if queue.empty:
        ui.empty_state("The queue is empty", "New unassigned tasks for your department appear here.")
    for t in queue.itertuples():
        card(t, is_queue=True)
elif user["role"] == "operator":
    st.warning("You are not in a department yet. Ask an administrator to set it so your queue shows tasks.")
