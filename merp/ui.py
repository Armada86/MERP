"""Shared look & feel: theme CSS plus small HTML helpers.

Palette comes from the colours steel turns when it is tempered:
straw -> bronze -> purple -> blue. A job's progress bar and every status chip use it.
"""
import time
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from . import live

STATUS_LABEL = {
    "pending": "Not started", "in_progress": "In progress", "paused": "Paused", "blocked": "Blocked",
    "completed": "Done", "cancelled": "Cancelled",
}
PRIORITY_LABEL = {"low": "Low", "normal": "Normal", "high": "High", "urgent": "Urgent"}

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,300..800&display=swap');

:root {
  --plate: #ECEEF0; --sheet: #FFFFFF; --ink: #1F2A33; --muted: #566470; --line: #CBD1D6;
  --slate: #1D2C37; --brand: #2C5A7E; --brand-hi: #366386; --arc: #F5B800;
  --straw: #E3C77A; --bronze: #B9823A; --purple: #6E4B8E; --blue: #2D5C9B;
  --oxide: #B3382C; --steel: #8A949B;
}

/* ---- type: one family, two widths -------------------------------------- */
.stApp, .stApp p, .stApp label, .stApp li, .stApp input, .stApp textarea, .stApp button,
.stApp [data-baseweb="select"] *:not([data-testid="stIconMaterial"]), .stApp th, .stApp td {
  font-family: 'Archivo', system-ui, sans-serif;
}
.stApp { font-variant-numeric: tabular-nums; line-height: 1.5; }
h1, h2, h3, h4, [data-testid="stHeading"] * {
  font-family: 'Archivo', system-ui, sans-serif !important;
  font-stretch: 72%; font-variation-settings: "wdth" 72;
  font-weight: 700 !important; letter-spacing: 0.005em; color: var(--ink);
}
h1 { font-size: 2.5rem !important; line-height: 1.05 !important; padding-bottom: .25rem !important; }
h2 { font-size: 1.6rem !important; } h3 { font-size: 1.2rem !important; margin-top: 1.25rem; }
[data-testid="stCaptionContainer"] { color: var(--muted); }

[data-testid="stMainBlockContainer"] { max-width: 1180px; padding-top: 2.5rem; }
[data-testid="stHeader"] { background: transparent; }

/* ---- sidebar: the logo's blue glow ------------------------------------- */
[data-testid="stSidebar"] > div:first-child {
  background: radial-gradient(120% 70% at 85% 0%, #3A6A8E 0%, rgba(58,106,142,0) 60%),
              linear-gradient(170deg, #26455C 0%, #1D2C37 60%, #161B1F 100%);
}
[data-testid="stSidebarHeader"] { align-items: center; padding-top: 1.4rem; }
[data-testid="stSidebarLogo"] { height: 2.6rem !important; width: 1.77rem !important; max-width: none !important; min-width: 1.77rem; flex-shrink: 0; }
[data-testid="stSidebarHeader"] > div:first-child {
  display: grid; grid-template-columns: max-content minmax(0, 1fr); grid-template-rows: auto 1fr; column-gap: .75rem; align-items: start; width: 100%;
}
[data-testid="stSidebarHeader"] > div:first-child > * { grid-column: 1; grid-row: 1 / span 2; }
[data-testid="stSidebarHeader"] > div:first-child::after {
  content: "MERP"; grid-column: 2; grid-row: 1; align-self: start; margin-top: 0;
  font-family: 'Archivo', sans-serif; font-stretch: 62%; font-variation-settings: "wdth" 62;
  font-weight: 800; font-size: 1.9rem; letter-spacing: .04em; color: #fff; line-height: 1;
}
[data-testid="stSidebarHeader"] > div:first-child::before {
  content: "Mariani Metal Fabricators Ltd."; grid-column: 2; grid-row: 2; align-self: end; order: 3;
  font-size: clamp(.5rem, 2.6vw, .6rem); font-weight: 700; letter-spacing: .03em; text-transform: uppercase; white-space: nowrap;
  color: #A9B7C1; line-height: 1;
}
[data-testid="stSidebarNav"] ul, [data-testid="stSidebarNavItems"] { gap: .45rem; }
[data-testid="stSidebarNavLink"] {
  border-radius: 4px; font-weight: 500; min-height: 3rem; margin-bottom: .1rem;
  background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.14);
}
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: rgba(255,255,255,.12); box-shadow: inset 3px 0 0 #fff; font-weight: 700;
}
.user-block { padding: .5rem 0 .25rem; border-top: 1px solid rgba(255,255,255,.18); margin-top: .25rem; padding-top: .9rem; }
.user-block b { display: block; font-size: 1rem; }
.user-block span { color: #A9B7C1; font-size: .85rem; }

/* ---- controls ----------------------------------------------------------- */
button[data-testid^="stBaseButton"], [data-testid="stPopover"] button { min-height: 2.75rem; font-weight: 600; }
button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"] {
  background: var(--brand); color: #fff; border: 1px solid #234A67;
}
button[data-testid="stBaseButton-primary"]:hover, button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: var(--brand-hi); color: #fff; border-color: #234A67;
}
button[data-testid^="stBaseButton"]:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] {
  background: rgba(255,255,255,.06); color: #fff; border-color: rgba(255,255,255,.35);
}
[data-testid="stForm"] { background: var(--sheet); box-shadow: 0 6px 24px rgba(10,20,30,.25); border: 1px solid var(--line); border-radius: 4px; padding: 1.25rem; }
[data-testid="stTabs"] [role="tab"] { font-weight: 600; min-height: 2.75rem; }
[data-testid="stExpander"] { background: var(--sheet); border-radius: 4px; }
[data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: 4px; }

[class*="st-key-finish-primary"] button { background: var(--brand); color: #fff; border: 1px solid #234A67; }
[class*="st-key-finish-primary"] button:hover { background: var(--brand-hi); border-color: #234A67; color: #fff; }

/* ---- metrics: plain numbers, no tile ------------------------------------ */
[data-testid="stMetric"] { border-left: 3px solid var(--line); padding-left: .9rem; }
[data-testid="stMetricValue"] {
  font-family: 'Archivo', sans-serif; font-stretch: 72%; font-variation-settings: "wdth" 72;
  font-weight: 700; font-size: 2.6rem; line-height: 1.1;
}
[data-testid="stMetricLabel"] { color: var(--muted); }

/* ---- gauge row: rings side by side, also on a phone ----------------------- */
.gauges { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .5rem; margin: .25rem 0 1rem; }
.gauge { background: var(--sheet); border: 1px solid var(--line); border-radius: 4px; padding: .6rem .3rem .5rem;
  text-align: center; }
.gauge .ring { width: 100%; max-width: 84px; aspect-ratio: 1; margin: 0 auto; border-radius: 50%; display: grid;
  place-items: center; background: conic-gradient(var(--c) calc(var(--p) * 1%), #E1E5E8 0); }
.gauge .ring > span { width: 74%; aspect-ratio: 1; border-radius: 50%; background: var(--sheet); display: grid;
  place-items: center; font-family: 'Archivo', sans-serif; font-stretch: 72%; font-variation-settings: "wdth" 72;
  font-weight: 800; font-size: clamp(1.1rem, 6vw, 1.6rem); color: var(--ink); line-height: 1; }
.gauge .g-label { margin-top: .35rem; font-size: clamp(.64rem, 2.9vw, .85rem); font-weight: 600; color: var(--muted);
  line-height: 1.15; }

/* ---- status chip -------------------------------------------------------- */
.chip { display: inline-flex; align-items: center; gap: .4rem; padding: .1rem .6rem .1rem .45rem;
  border-radius: 2px; font-size: .82rem; font-weight: 600; white-space: nowrap; }
.chip::before { content: ""; width: .5rem; height: .5rem; border-radius: 50%; background: currentColor; }
.chip-pending { background: #DDE1E4; color: #3A444C; }
.chip-in_progress { background: #F6E9C2; color: #6B4E0C; }
.chip-paused { background: #E7E0F0; color: #4A3868; }
.chip-blocked { background: #F3D9D5; color: #8A2A20; }
.chip-completed { background: #D6E2F1; color: #1E4673; }
.chip-cancelled { background: #DDE1E4; color: #5F6B75; text-decoration: line-through; }

/* ---- temper bar: gradient is anchored to the full track ------------------ */
.temper { height: .55rem; background: #D5DADE; border-radius: 1px; overflow: hidden; }
.temper > i { display: block; height: 100%;
  background-image: linear-gradient(90deg, var(--straw), var(--bronze) 38%, var(--purple) 70%, var(--blue)); }

/* ---- time bar: how much of a task's allocated time is used --------------- */
.tb-clock { display: flex; justify-content: space-between; align-items: baseline; gap: .75rem; }
.tb-clock b { font-family: 'Archivo'; font-stretch: 72%; font-variation-settings: "wdth" 72; font-weight: 700; font-size: 1.3rem; }
.tb-sub { color: var(--muted); font-size: .85rem; }
.tb .temper { margin: .25rem 0; }
.tb.lg .tb-clock b { font-size: 2.8rem; line-height: 1.05; }
.tb.lg .temper { height: .95rem; }
.tb.lg .tb-sub { font-size: .95rem; }
.tb.paused .temper > i { background-image: repeating-linear-gradient(135deg, var(--purple) 0 7px, #8F70AE 7px 14px) !important; background-size: auto !important; }
.tb.over .temper > i { background-image: none !important; background-color: var(--oxide); }
.tb.over .tb-sub { color: var(--oxide); font-weight: 700; }
.hair { border: 0; border-top: 1px solid var(--line); margin: .55rem 0; }

/* ---- job board ---------------------------------------------------------- */
.board { background: var(--sheet); border: 1px solid var(--line); border-radius: 4px; }
.board-row { display: grid; grid-template-columns: 5.5rem minmax(10rem, 2.4fr) 7rem minmax(10rem, 2fr);
  gap: 1rem; align-items: center; padding: .85rem 1.1rem; border-top: 1px solid var(--line); }
.board-row:first-child { border-top: 0; }
.board-no { font-weight: 800; font-stretch: 72%; font-variation-settings: "wdth" 72; font-size: 1.15rem; }
.board-title { font-weight: 600; }
.board-sub { color: var(--muted); font-size: .85rem; }
.board-due.late { color: var(--oxide); font-weight: 700; }
.board-sub .prio { font-weight: 700; }
.board-row.is-urgent { box-shadow: inset 4px 0 0 var(--arc); }
/* stacked task counts per department */
.dept-row { display: grid; grid-template-columns: 8.5rem 1fr; gap: .8rem; align-items: center; padding: .45rem 0; border-top: 1px solid var(--line); }
.dept-row:first-child { border-top: 0; }
.stack { display: flex; height: 1.7rem; gap: 2px; }
.stack b { display: flex; align-items: center; justify-content: center; color: #fff; font-size: .85rem; min-width: 1.6rem; }
.stack .s-paused { background: var(--purple); } .stack .s-pending { background: var(--steel); } .stack .s-in_progress { background: var(--bronze); } .stack .s-blocked { background: var(--oxide); }
.legend { display: flex; gap: .6rem; flex-wrap: wrap; margin-top: .6rem; }
@media (max-width: 760px) {
  .board-row { grid-template-columns: 1fr 1fr; }
}

/* ---- operator work tickets ---------------------------------------------- */
[class*="st-key-ticket-"] { background: var(--sheet); border: 1px solid var(--line); border-left-width: 8px;
  border-radius: 3px; padding: 1rem 1.25rem; }
[class*="st-key-ticket-pending"] { border-left-color: var(--steel); }
[class*="st-key-ticket-in_progress"] { border-left-color: var(--bronze); }
[class*="st-key-ticket-paused"] { border-left-color: var(--purple); }
[class*="st-key-ticket-blocked"] { border-left-color: var(--oxide); }
[class*="st-key-ticket-queue"] { border-left-color: var(--line); border-style: dashed; border-left-style: solid; }
.t-head { display: flex; justify-content: space-between; gap: 1rem; align-items: baseline; }
.t-job { font-weight: 800; font-stretch: 72%; font-variation-settings: "wdth" 72; font-size: 1.05rem; }
.t-job span { font-family: 'Archivo'; font-stretch: 100%; font-variation-settings: "wdth" 100; font-weight: 500; color: var(--muted); margin-left: .5rem; }
.t-name { font-size: 1.65rem; font-weight: 700; font-stretch: 78%; font-variation-settings: "wdth" 78; line-height: 1.15; margin: .15rem 0 .35rem; }
.t-meta { color: var(--muted); font-size: .92rem; }
.t-meta .late { color: var(--oxide); font-weight: 700; }
.t-urgent { background: var(--arc); color: #1A1F24; font-weight: 800; padding: 0 .5rem; border-radius: 2px; font-size: .8rem; }
.t-mats { margin: .6rem 0 .8rem !important; padding: 0 !important; list-style: none !important; border-top: 1px solid var(--line); }
.t-mats li { margin: 0 !important; padding-left: 0 !important; display: flex; justify-content: space-between; padding: .3rem 0; border-bottom: 1px solid var(--line); font-size: .92rem; }
.t-mats .short { color: var(--oxide); font-weight: 700; }

/* ---- login -------------------------------------------------------------- */
.login-bg .stApp, .stApp:has(.brand-xl) {
  background: radial-gradient(90% 70% at 80% 10%, #3A6A8E 0%, rgba(58,106,142,0) 60%),
              linear-gradient(160deg, #26455C 0%, #1D2C37 55%, #161B1F 100%);
}
.stApp:has(.brand-xl) [data-testid="stHeader"] { background: transparent; }
.brand-lockup { display: flex; align-items: center; gap: 1.1rem; margin-top: 3rem; }
.brand-lockup img { height: 5.2rem; }
.brand-xl { font-family: 'Archivo'; font-weight: 800; font-stretch: 62%; font-variation-settings: "wdth" 62;
  font-size: 4.5rem; line-height: 1; letter-spacing: .03em; color: #fff; }
.brand-sub { color: #C5D4DF; margin: .75rem 0 1.5rem; }

@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
"""


def inject() -> None:
    st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)


def chip(status: str) -> str:
    return f'<span class="chip chip-{escape(status)}">{escape(STATUS_LABEL.get(status, status))}</span>'


def temper_bar(done: int, total: int) -> str:
    pct = 0 if not total else round(100 * done / total)
    size = 100 * 100 // max(pct, 1)  # keep the gradient anchored to the full track
    fill = f'<i style="width:{pct}%;background-size:{size}% 100%"></i>' if pct else ""
    return (f'<div class="temper" role="progressbar" aria-valuenow="{pct}" aria-valuemin="0" '
            f'aria-valuemax="100" aria-label="{done} of {total} tasks done">{fill}</div>')


def fmt_clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _timebar_html(elapsed: float, allocated: float | None, state: str, size: str) -> str:
    over = bool(allocated) and elapsed > allocated
    pct = 0 if not allocated else min(100, 100 * elapsed / allocated)
    mode = "over" if over else ("paused" if state == "paused" else "")
    if not allocated:
        sub = "No time allocated"
    elif over:
        sub = f"over by {fmt_clock(elapsed - allocated)} of {fmt_clock(allocated)}"
    else:
        sub = f"{fmt_clock(allocated - elapsed)} left of {fmt_clock(allocated)}"
    if state == "paused":
        sub = "Paused · " + sub
    fill = f'<i style="width:{pct:.1f}%;background-size:{10000 / max(pct, 1):.0f}% 100%"></i>' if pct else ""
    label = f"{fmt_clock(elapsed)} worked" + (f", {sub}" if allocated else "")
    return (f'<div class="tb {size} {mode}"><div class="tb-clock"><b>{fmt_clock(elapsed)}</b>'
            f'<span class="tb-sub">{e(sub)}</span></div>'
            f'<div class="temper" role="progressbar" aria-valuenow="{pct:.0f}" aria-valuemin="0" aria-valuemax="100" '
            f'aria-label="{e(label)}">{fill}</div></div>')


def _live_body(base: float, allocated: float | None, loaded_at: float, size: str) -> None:
    # Re-runs every second on its own: no database call, just arithmetic on the values it was given.
    st.markdown(_timebar_html(base + (time.time() - loaded_at), allocated, "in_progress", size),
                unsafe_allow_html=True)


_live_fast = st.fragment(run_every=1)(_live_body)    # operator ticket: the clock ticks every second
_live_slow = st.fragment(run_every=5)(_live_body)    # lists for supervisors: every 5 seconds is enough


@st.fragment
def _still_timer(base: float, allocated: float | None, state: str, size: str) -> None:
    st.markdown(_timebar_html(base, allocated, state, size), unsafe_allow_html=True)


def timer(elapsed_seconds: float, estimated_hours, status: str, running: bool, size: str = "md") -> None:
    """Progress bar of time worked against the time allocated. Ticks live while the task is running."""
    hours = None if estimated_hours is None or pd.isna(estimated_hours) else float(estimated_hours)
    allocated = hours * 3600 if hours else None
    if running:
        (_live_fast if size == "lg" else _live_slow)(float(elapsed_seconds), allocated, time.time(), size)
    else:
        _still_timer(float(elapsed_seconds), allocated, status, size)


def task_list(df: pd.DataFrame, show_job: bool = True) -> None:
    """Flat rows: job, task and who is on it, status, and the time bar."""
    today = date.today()
    for t in df.itertuples():
        c = st.columns([1.1, 3, 1.4, 3.4], vertical_alignment="center")
        if show_job:
            c[0].markdown(f'<div class="board-no">{e(t.job_number)}</div>', unsafe_allow_html=True)
        due = None if pd.isna(t.due_date) else t.due_date
        late = due is not None and due < today and t.status != "completed"
        bits = [e(t.department), e(t.people) if t.people else "Unassigned"]
        if due is not None:
            bits.append(f'<span class="board-due{" late" if late else ""}">Due {due:%b %d}</span>')
        c[1].markdown(f'<div class="board-title">{e(t.task)}</div>'
                      f'<div class="board-sub">{e(t.job)} · {" · ".join(bits)}</div>', unsafe_allow_html=True)
        c[2].markdown(chip(t.status), unsafe_allow_html=True)
        with c[3]:
            timer(t.elapsed_seconds, t.estimated_hours, t.status, bool(t.running))
        st.markdown('<hr class="hair">', unsafe_allow_html=True)


def confirm(title: str, body: str, confirm_label: str, action, keep_label: str = "Keep working") -> None:
    """Open a modal that asks before running `action`. Call it from the button's click handler."""
    @st.dialog(title)
    def _dialog():
        st.write(body)
        a, b = st.columns(2)
        if a.button(confirm_label, type="primary", width="stretch"):
            live.release()
            action()
            st.rerun()
        if b.button(keep_label, width="stretch"):
            live.release()
            st.rerun()
    live.hold()          # a refresh would close the dialog while someone is reading it
    _dialog()


# ---- list pages: pick a row to open it ------------------------------------------------------
def master_detail(key: str, table: pd.DataFrame, ids: pd.Series, actions: dict[str, str],
                  column_config: dict | None = None, empty: str = "Nothing here yet."):
    """Show a table; nothing opens until a row is selected or an action button is pressed.
    Returns (selected_id, action_mode); at most one of them is set."""
    ss = st.session_state
    n = ss.setdefault(f"{key}_n", 0)
    cols = st.columns([1] * len(actions) + [max(1, 5 - len(actions))]) if actions else []
    for col, (mode, label) in zip(cols, actions.items()):
        if col.button(label, key=f"{key}_act_{mode}", icon=":material/add:", width="stretch"):
            ss[f"{key}_mode"] = mode
            ss.pop(f"{key}_forced", None)
            ss[f"{key}_n"] = n + 1          # new table key clears the row selection
            st.rerun()
    if table.empty:
        st.info(empty)
    event = st.dataframe(table, key=f"{key}_tbl_{n}", on_select="rerun", selection_mode="single-row",
                         hide_index=True, width="stretch", column_config=column_config)
    rows = event.selection.rows
    if rows and rows[0] < len(ids):
        ss[f"{key}_mode"] = None
        ss.pop(f"{key}_forced", None)
        return int(ids.iloc[rows[0]]), None
    forced = ss.get(f"{key}_forced")
    if forced is not None:
        if int(forced) in set(ids.astype(int)):
            return int(forced), None
        ss[f"{key}_forced"] = None      # the row was deleted elsewhere: fall back to the list
    mode = ss.get(f"{key}_mode")
    if mode is None and not table.empty:
        st.caption("Select a row to open it.")
    return None, mode


def open_item(key: str, item_id: int) -> None:
    """Open a specific row's details (for example the job that was just created)."""
    st.session_state[f"{key}_forced"] = item_id
    st.session_state[f"{key}_mode"] = None
    st.session_state[f"{key}_n"] = st.session_state.get(f"{key}_n", 0) + 1


def close_detail(key: str) -> None:
    st.session_state[f"{key}_forced"] = None
    st.session_state[f"{key}_mode"] = None
    st.session_state[f"{key}_n"] = st.session_state.get(f"{key}_n", 0) + 1
    st.rerun()


# Which Setups sections each role may open, and the table key each section uses.
SETUP_AREAS = {"admin": ["Employees", "Departments", "Materials"]}
SETUP_KEYS = {"Employees": "su_emp", "Departments": "su_dept", "Materials": "su_mat"}


def detail_header(key: str, title: str, subtitle: str | None = None,
                  edit_area: str | None = None, item_id: int | None = None) -> None:
    """Title row for an opened item, with Close and (on status pages) a shortcut to edit it in Setups."""
    st.divider()
    role = (st.session_state.get("user") or {}).get("role")
    can_edit = edit_area in SETUP_AREAS.get(role, []) and item_id is not None
    cols = st.columns([4, 1.5, 1] if can_edit else [5, 1], vertical_alignment="center")
    cols[0].subheader(title)
    if can_edit and cols[1].button("Edit in Setups", key=f"{key}_edit", icon=":material/edit:", width="stretch"):
        st.session_state["_setups_area_pref"] = edit_area
        open_item(SETUP_KEYS[edit_area], int(item_id))
        st.switch_page("views/setups.py")
    if cols[-1].button("Close", key=f"{key}_close", icon=":material/close:", width="stretch"):
        close_detail(key)
    if subtitle:
        st.caption(subtitle)


def gauge_row(items: list[tuple[str, int, int, str]]) -> None:
    """Ring gauges side by side. items: (label, value, out_of, css colour). The ring shows value / out_of."""
    cells = []
    for label, value, total, color in items:
        pct = 0 if total <= 0 else round(100 * min(1, value / total))
        cells.append(f'<div class="gauge"><div class="ring" style="--p:{pct};--c:{color}"><span>{value}</span></div>'
                     f'<div class="g-label">{e(label)}</div></div>')
    st.html(f'<div class="gauges">{"".join(cells)}</div>')


def e(value) -> str:
    """HTML-escape any user-entered text before placing it in markup."""
    return escape("" if value is None else str(value))
