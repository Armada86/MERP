"""Status colours and the small drawings built from them: the colour code of the shop plan and of a task, a task's urgency, the tempering bar, ratio bars,
the material gauges and the step badge. screens/ui.py re-exports these names, so ui.plan_state, ui.gauge_row and the others work as before."""
import base64
import math

import pandas as pd
import streamlit as st

from merp import util
from screens.markup import e


def temper_bar(done: int, total: int) -> str:
    pct = 0 if not total else round(100 * done / total)
    size = 100 * 100 // max(pct, 1)  # keep the gradient anchored to the full track
    fill = f'<i style="width:{pct}%;background-size:{size}% 100%"></i>' if pct else ""
    return (f'<div class="temper" role="progressbar" aria-valuenow="{pct}" aria-valuemin="0" '
            f'aria-valuemax="100" aria-label="{done} of {total} tasks done">{fill}</div>')


# One colour code for the shop floor plan and the open tasks by department on the Overview, most serious first.
# "Late" = the due date has passed; "started" = in progress, paused or blocked. Blocked and paused tasks that are not late keep their own colours.
PLAN_STATES = [("overdue", "Not started and late", "#D93025"), ("late", "Started but late", "#F4A340"),
               ("pending", "Not started, on schedule", "#BDE5B0"), ("in_progress", "In progress, on schedule", "#3F9D55"),
               ("blocked", "Blocked", "#EBB3AB"), ("paused", "Paused", "#D5C9E8")]


def task_state(status: str, due) -> str:
    """The plan colour state of one task (completed tasks keep their own blue)."""
    if status == "completed":
        return "completed"
    return plan_state(status, bool(due is not None and not pd.isna(due) and due < util.today()))


_URGENCY = [k for k, _, _ in PLAN_STATES] + ["completed"]


def urgency(status: str, due) -> int:
    """0 = most urgent (red) ... then the legend order ... done tasks last."""
    return _URGENCY.index(task_state(status, due))


def scope_name(number, title) -> str:
    """How a scope is named everywhere: its number, then its title ("01 · Base frame")."""
    return " · ".join(str(x).strip() for x in (number, title) if x is not None and str(x).strip())


def scope_colour(tasks: list) -> str:
    """The colour of the most urgent open task of a scope (blue when every task is done). tasks: (status, due) pairs."""
    return state_colour(_URGENCY[min((urgency(s, d) for s, d in tasks), default=len(_URGENCY) - 1)])


def state_colour(state: str) -> str:
    return {k: c for k, _, c in PLAN_STATES}.get(state, "#2D5C9B")


def plan_state(status: str, late: bool) -> str:
    if late:
        return "overdue" if status == "pending" else "late"
    return status


def ratio_colour(ratio: float) -> str:
    """Green while within the expected amount, orange close to it (over 80 %), red over it."""
    return "#2F7D4F" if ratio <= .8 else ("#B9823A" if ratio <= 1 else "#B3382C")


def ratio_bar(used: float, expected: float) -> str:
    """A small bar for a list row: full length is 150 % of the expected amount, the tick is 100 %."""
    if not expected:
        return '<span class="il-sub">not planned</span>' if used else ""
    r = used / expected
    c = ratio_colour(r)
    return (f'<div class="cbar"><i style="width:{min(r / 1.5, 1) * 100:.0f}%;background:{c}"></i></div>'
            f'<div class="il-sub" style="color:{c};font-weight:700">{r * 100:.0f}% of expected</div>')


def gauge_row(items: list[tuple[str, float, float]], unit: str = "h") -> None:
    """Dial gauges from green over orange to red. items: (label, used, expected) in `unit` (hours by default).
    The dial runs from 0 to 150 % of the expected hours; the tick is 100 %. Under it the needle is in the green, over it in the red."""
    cells = []
    noun = "hours" if unit == "h" else "quantity"
    for n, (label, used, expected) in enumerate(items):
        gid = f"gg{n}"
        ratio = used / expected if expected else None
        frac = 0 if ratio is None else min(ratio / 1.5, 1)
        a = math.pi * (1 - frac)
        tx, ty = 100 + 66 * math.cos(a), 100 - 66 * math.sin(a)
        t = math.pi * (1 - 1 / 1.5)
        k1, k2 = (100 + 68 * math.cos(t), 100 - 68 * math.sin(t)), (100 + 94 * math.cos(t), 100 - 94 * math.sin(t))
        if ratio is None:
            colour, verdict, needle = "var(--muted)", f"No {noun} expected yet", ""
        else:
            colour = ratio_colour(ratio)
            verdict = f"{ratio * 100:.0f}% of the expected {noun}" if ratio <= 1 else f"{(ratio - 1) * 100:.0f}% over the expected {noun}"
            needle = (f'<line x1="100" y1="100" x2="{tx:.1f}" y2="{ty:.1f}" stroke="#1F2A30" stroke-width="4" stroke-linecap="round"/>'
                      '<circle cx="100" cy="100" r="7" fill="#1F2A30"/>')
        arc = ('<path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke-width="18" '
               f'stroke="{"url(#" + gid + ")" if ratio is not None else "#D5DADD"}"/>')
        # st.html strips inline <svg>, so the dial is an image (a data URI) instead.
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 112">'
               f'<defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="20" y1="0" x2="180" y2="0">'
               '<stop offset="0" stop-color="#2F7D4F"/><stop offset=".45" stop-color="#7FA84A"/><stop offset=".62" stop-color="#E08A2B"/>'
               '<stop offset="1" stop-color="#B3382C"/></linearGradient></defs>'
               f'{arc.replace("url(#" + gid + ")", "url(#g)")}<line x1="{k1[0]:.1f}" y1="{k1[1]:.1f}" x2="{k2[0]:.1f}" y2="{k2[1]:.1f}" '
               f'stroke="#1F2A30" stroke-width="2"/>{needle}</svg>')
        src = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
        cells.append(
            f'<div class="gauge"><img src="{src}" alt="{e(label)}: {e(verdict)}">'
            f'<b>{used:,.2f} {e(unit)}</b><span>{e(label)}</span>'
            f'<em style="color:{colour}">{e(verdict)}</em>'
            f'<span>{"of " + format(expected, ",.2f") + " " + unit + " expected" if ratio is not None else ""}</span></div>')
    st.html(f'<div class="gauges">{"".join(cells)}</div>')


def step_badge(letter, name: str | None = None) -> str:
    """The manufacturing step of a task as a small dark letter (nothing when the task has no step)."""
    letter = str(letter or "").strip()[:2].upper()
    return f'<span class="stepb" title="{e(name or letter)}">{e(letter)}</span>' if letter else ""
