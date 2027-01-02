"""Shared look & feel: theme CSS plus small HTML helpers.

Palette comes from the colours steel turns when it is tempered:
straw -> bronze -> purple -> blue. A job's progress bar and every status chip use it.
"""
import time
from html import escape

import pandas as pd
import streamlit as st

from merp import export, live, util

STATUS_LABEL = {
    "pending": "Not started", "in_progress": "In progress", "paused": "Paused", "blocked": "Blocked",
    "completed": "Done", "cancelled": "Cancelled", "empty": "No tasks yet",
}
PRIORITY_LABEL = {"low": "Low", "normal": "Normal", "high": "High", "urgent": "Urgent"}

from screens.styles import (  # noqa: F401  (moved to screens/styles.py: still reachable as ui.<name>)
    CSS, inject,
)


def chip(status: str) -> str:
    return f'<span class="chip chip-{escape(status)}">{escape(STATUS_LABEL.get(status, status))}</span>'


from screens.gauges import (  # noqa: F401  (moved to screens/gauges.py: still reachable as ui.<name>)
    temper_bar, PLAN_STATES, task_state, _URGENCY,
    urgency, scope_name, scope_colour, state_colour,
    plan_state, ratio_colour, ratio_bar, gauge_row,
    step_badge,
)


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
    today = util.today()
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


def confirm(title: str, body: str, confirm_label: str, action, keep_label: str = "Keep working", type_to_confirm: str | None = None) -> None:
    """Open a modal that asks before running `action`. Call it from the button's click handler.
    type_to_confirm: for what cannot be undone, the confirm button stays off until that text is typed (capitals and spaces at the ends do not matter)."""
    @st.dialog(title)
    def _dialog():
        st.write(body)
        wait = False
        if type_to_confirm:
            typed = st.text_input(f"Type {type_to_confirm} to confirm", key=f"typed-confirm-{title}", placeholder=type_to_confirm)
            wait = " ".join(typed.split()).casefold() != " ".join(type_to_confirm.split()).casefold()
        a, b = st.columns(2)
        if a.button(confirm_label, type="primary", width="stretch", disabled=wait):
            live.release()
            action()
            st.rerun()
        if b.button(keep_label, width="stretch"):
            live.release()
            st.rerun()
    live.hold()          # a refresh would close the dialog while someone is reading it
    _dialog()


# ---- lists: tap a row to open it ---------------------------------------------------------------
class Col:
    """One column of a list. The first column is the row's title. On a phone every row becomes a card;
    columns with mobile=False are left out of the card."""
    def __init__(self, label, field=None, kind="text", fmt=None, mobile=True, width="1fr", wide=False):
        self.label, self.field, self.kind, self.fmt, self.mobile, self.width, self.wide = \
            label, field, kind, fmt, mobile, width, wide

    def render(self, row) -> str:
        v = row.get(self.field) if self.field else None
        v = None if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)) else v
        if self.kind == "chip":
            return chip(v) if v else ""
        if self.kind == "html":
            return self.fmt(row)
        if self.kind == "date":
            return "" if v is None else f"{v:%b %d, %Y}"
        if self.kind == "num":
            return "" if v is None else e((self.fmt or "{:g}").format(float(v)))
        return e(v) if v is not None else ""


def prio_html(priority) -> str:
    p = priority if priority in PRIORITY_LABEL else "normal"
    return f'<span class="prio p-{p}">{PRIORITY_LABEL[p]}</span>'


def item_list(key: str, df: pd.DataFrame, ids: pd.Series, cols: list[Col], empty: tuple[str, str],
              priority: pd.Series | None = None, search: bool = True, limit: int = 30, open_key: str | None = None):
    """Rows you can tap or press Enter on. Returns the id that was chosen this run, else None.
    open_key: open that row's detail screen from the button's callback, so the click runs the script once (not click, then rerun)."""
    ss = st.session_state
    if df.empty:
        empty_state(*empty)
        return None
    df = df.reset_index(drop=True)
    total = len(df)
    idl = [int(i) for i in ids.reset_index(drop=True)]
    prios = [None] * total if priority is None else list(priority.reset_index(drop=True))
    q = ""
    if search and total > 8:
        q = st.text_input("Search", key=f"{key}_q", placeholder="Search", label_visibility="collapsed",
                          icon=":material/search:").strip().lower()
    # Only the rows on screen are turned into cells: a list of tens of thousands (the made parts of every job) costs the same as one of thirty, until a word is typed
    # in the search box, which has to look at every row.
    if q:
        records = df.to_dict("records")
        cells = [[c.render(r) for c in cols] for r in records]
        keep = [i for i in range(total) if q in " ".join(cells[i]).lower() or q in " ".join(str(v) for v in records[i].values()).lower()]
        if not keep:
            empty_state("Nothing matches", "Try a different word or clear the search box.")
            return None
    else:
        keep = range(total)
    shown = min(len(keep), ss.get(f"{key}_limit", limit))
    if not q:
        records = df.iloc[:shown].to_dict("records")
        cells = [[c.render(r) for c in cols] for r in records]
    st.html(f'<div class="il-head" style="--cols:{" ".join(c.width for c in cols)}">'
            + "".join(f'<div>{e(c.label)}</div>' for c in cols) + "</div>")
    clicked = None
    for i in keep[:shown]:
        p = prios[i] if prios[i] in ("urgent", "high") else ""
        html = "".join(
            f'<div class="il-cell{" il-primary" if n == 0 else ""}{"" if c.mobile or n == 0 else " il-m0"}'
            f'{" il-wide" if c.wide else ""}" data-label="{e(c.label)}">{cells[i][n]}</div>'
            for n, c in enumerate(cols))
        with st.container(key=f"il-{key}-{i}"):
            st.html(f'<div class="il-row{" p-" + p if p else ""}" style="--cols:{" ".join(c.width for c in cols)}">{html}</div>')
            if st.button(f"Open {strip_tags(cells[i][0])}", key=f"{key}_open_{i}",
                         **({"on_click": open_item, "args": (open_key, idl[i])} if open_key else {})):
                clicked = idl[i]
    if len(keep) > shown:
        st.html(f'<div class="il-more">Showing {shown} of {len(keep)}.</div>')
        if st.button("Show more", key=f"{key}_more"):
            ss[f"{key}_limit"] = shown + limit
            st.rerun()
    return clicked


def job_columns() -> list["Col"]:
    """The same job list on the Overview and Jobs & tasks pages."""
    def status(r):
        return chip("empty" if r["tasks"] == 0 and r["status"] == "pending" else r["status"])

    def due(r):
        d = r["due_date"]
        return "" if pd.isna(d) else f'<span class="{"late" if d < util.today() and r["status"] not in ("completed", "cancelled") else ""}">{d:%b %d, %Y}</span>'

    def progress(r):
        n = int(r["tasks"])
        return temper_bar(int(r["done"]), n) + f'<div class="il-sub">{int(r["done"])} of {n} task{"" if n == 1 else "s"} done</div>'

    return [Col("Job number", "job_number", width="0.9fr"), Col("Project", "project", width="1.2fr"),
            Col("Customer", "customer", width="1fr"),
            Col("Status", kind="html", fmt=status, width="0.95fr"),
            Col("Due", kind="html", fmt=due, width="0.9fr"),
            Col("Priority", kind="html", fmt=lambda r: prio_html(r["priority"]), width="0.8fr"),
            Col("Progress", kind="html", fmt=progress, width="1.4fr", wide=True)]


from screens.markup import (  # noqa: F401  (moved to screens/markup.py: still reachable as ui.<name>)
    strip_tags, e,
)


def empty_state(title: str, why: str) -> None:
    st.html(f'<div class="empty"><b>{e(title)}</b><span>{e(why)}</span></div>')


def in_detail(key: str) -> bool:
    ss = st.session_state
    return ss.get(f"{key}_forced") is not None or ss.get(f"{key}_mode") is not None


def show_dialog(dialog_fn, *args) -> None:
    """Open a modal. A background refresh would close it, so refreshing pauses while it is open."""
    live.hold(600)
    dialog_fn(*args)


def master_detail(key: str, df: pd.DataFrame, ids: pd.Series, cols: list[Col], actions: dict | None = None,
                  empty: tuple[str, str] = ("Nothing here yet", "Add the first one."), back: str = "Back to list",
                  priority: pd.Series | None = None, action_widths: list[float] | None = None, action_icons: dict | None = None):
    """List view: add buttons, search and rows. Tapping a row (or a screen action) opens that item on its own
    screen with a Back button. Returns (selected_id, screen_mode); both are None while the list is showing.
    actions: {mode: (label, handler)}; a handler runs on click (for example opens a dialog), None opens a screen."""
    ss = st.session_state
    forced = ss.get(f"{key}_forced")
    if forced is not None and int(forced) not in set(ids.astype(int)):
        ss[f"{key}_forced"] = forced = None          # it was deleted elsewhere: fall back to the list
    mode = ss.get(f"{key}_mode")
    if forced is not None or mode is not None:
        st.button(back, key=f"back-{key}", icon=":material/arrow_back:", type="tertiary", on_click=_close_detail, args=(key,))
        return (int(forced) if forced is not None else None), mode
    if actions:
        widths = action_widths or [1] * len(actions)                       # (action_widths: for a button with a long label)
        bar = st.columns(widths + [max(1, 5 - sum(widths))])
        for n, (col, (m, (label, handler))) in enumerate(zip(bar, actions.items())):
            if col.button(label, key=f"{key}_act_{m}", icon=(action_icons or {}).get(m, ":material/add:"), type="primary" if n == 0 else "secondary",
                          width="stretch"):
                if handler:
                    handler()
                else:
                    ss[f"{key}_mode"] = m
                    st.rerun()
    hit = item_list(key, df, ids, cols, empty, priority=priority, open_key=key)
    if hit is not None:      # (the callback has opened it already; this only matters if it could not)
        open_item(key, hit)
        st.rerun()
    return None, None


def open_item(key: str, item_id: int) -> None:
    """Open a specific row's details (for example the job that was just created)."""
    st.session_state[f"{key}_forced"] = item_id
    st.session_state[f"{key}_mode"] = None


def _close_detail(key: str) -> None:
    st.session_state[f"{key}_forced"] = None
    st.session_state[f"{key}_mode"] = None


def close_detail(key: str) -> None:
    st.session_state[f"{key}_forced"] = None
    st.session_state[f"{key}_mode"] = None
    st.rerun()


# Which Setups sections each role may open, and the list key each section uses.
SETUP_AREAS = {"admin": ["Materials", "Departments", "Stations", "Steps", "Employees", "Assignment", "Health", "Backup"]}
SETUP_GENERAL = ("Health", "Backup")          # not a list to set up: general tools, shown apart from the tabs
SETUP_KEYS = {"Employees": "su_emp", "Departments": "su_dept", "Materials": "su_mat"}


def detail_header(key: str, title: str, subtitle: str | None = None,
                  edit_area: str | None = None, item_id: int | None = None) -> None:
    """Title of an opened item, with a shortcut to edit it in Setups (admins, status pages only)."""
    role = (st.session_state.get("user") or {}).get("role")
    can_edit = edit_area in SETUP_AREAS.get(role, []) and item_id is not None
    cols = st.columns([4, 1.6] if can_edit else [1], vertical_alignment="center")
    cols[0].html(f'<p class="detail-title">{e(title)}</p>' + (f'<p class="detail-sub">{e(subtitle)}</p>' if subtitle else ""))
    if can_edit and cols[1].button("Edit in Setups", key=f"{key}_edit", icon=":material/edit:", width="stretch"):
        st.session_state["_setups_area_pref"] = edit_area
        open_item(SETUP_KEYS[edit_area], int(item_id))
        st.switch_page("views/setups.py")


def tile_row(items: list[tuple]) -> None:
    """Summary tiles, side by side on any screen. items: (label, value, note, bar colour, note colour[, go]).
    go makes the tile a link: a page name (jobs, materials ...) opens that page, "#id" scrolls to the element with that id on this page."""
    cells, linked = [], False
    for label, v, note, c, ct, *rest in items:
        go = rest[0] if rest else None
        linked = linked or bool(go)
        attrs = f' data-go="{e(go)}" role="link" tabindex="0" title="Open {e(label)}"' if go else ""
        cells.append(f'<div class="tile{" tile-go" if go else ""}" style="--c:{c};--ct:{ct}"{attrs}><b>{v}</b><span>{e(label)}</span><em>{e(note)}</em></div>')
    # No less-than sign in the script: Streamlit's HTML handling cuts a script at it.
    # One listener for the whole page (it stays when the page is drawn again). A page is opened by clicking its own link in the menu, so it is a normal
    # move inside the app and not a reload; "#id" scrolls.
    script = ("<script>if(!window.__tileGo){window.__tileGo=1;function go(t){var g=t.getAttribute('data-go');if(!g)return;"
              "if(g.charAt(0)==='#'){var x=document.getElementById(g.slice(1));if(x)x.scrollIntoView({behavior:'smooth',block:'start'});return;}"
              "var hit=Array.prototype.find.call(document.querySelectorAll('a[href]'),function(a){return !a.closest('.tile')&&"
              "new URL(a.href).pathname.replace(/\\/$/,'').split('/').pop()===g;});if(hit){hit.click();}else{location.href='/'+g;}}"
              "document.addEventListener('click',function(ev){var t=ev.target.closest&&ev.target.closest('.tile-go');if(t)go(t);});"
              "document.addEventListener('keydown',function(ev){if(ev.key!=='Enter'&&ev.key!==' ')return;var t=ev.target.closest&&ev.target.closest('.tile-go');"
              "if(t){ev.preventDefault();go(t);}});}</script>") if linked else ""
    st.html(f'<div class="tiles">{"".join(cells)}</div>')
    if linked:
        st.html(script, unsafe_allow_javascript=True)


def bottom_nav() -> None:
    """Phone-only bar at the bottom: one long Menu button that opens the full sidebar (every page is in it), and Find beside it."""
    with st.container(key="bottomnav"):
        # No less-than sign in the script. Find clicks its own link in the menu, so it is a normal move inside the app and not a reload.
        st.html('<div class="bn-row"><button type="button" class="bn-menu" aria-label="Open menu">'
                '<span aria-hidden="true" style="font-size:1.25rem;line-height:1">&#9776;</span>Menu</button>'
                '<button type="button" class="bn-find" aria-label="Find"><span aria-hidden="true" style="font-family:\'Material Symbols Rounded\';font-size:1.35rem;line-height:1">search</span>Find</button></div>'
                "<script>if(!window.__bnMenu){window.__bnMenu=1;document.addEventListener('click',function(ev){"
                "if(ev.target.closest('.bn-find')){var hit=Array.prototype.find.call(document.querySelectorAll('a[href]'),function(a){"
                "return new URL(a.href).pathname.replace(/\\/$/,'').split('/').pop()==='find';});if(hit){hit.click();}else{location.href='/find';}return;}"
                "if(!ev.target.closest('.bn-menu'))return;"
                "var b=document.querySelector('[data-testid=\"stExpandSidebarButton\"]')"
                "||document.querySelector('[data-testid=\"stSidebarCollapsedControl\"] button');if(b)b.click();});}</script>",
                unsafe_allow_javascript=True)


def export_buttons(df: pd.DataFrame, name: str, key: str, sheet: str = "Report") -> None:
    """Two download buttons (Excel and CSV) for a table. Downloading does not rerun the page."""
    a, b, _ = st.columns([1, 1, 3])
    a.download_button("Excel", export.xlsx_bytes(df, sheet), export.filename(name, "xlsx"), icon=":material/download:", key=f"{key}_xlsx", width="stretch",
                      mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
    b.download_button("CSV", export.csv_bytes(df), export.filename(name, "csv"), icon=":material/download:", key=f"{key}_csv", width="stretch",
                      mime="text/csv", on_click="ignore")


def short_stock_message(short) -> str:
    """The warning shown after a task was finished and took stock below zero. short: [(material, stock now)]."""
    items = ", ".join(f"{name}: {qty:g}" for name, qty in short)
    return (f"The task is done. Stock is now below zero for {items}. The count is probably out of date: "
            "ask a supervisor to check the stock of the material.")


