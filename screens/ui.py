"""Shared look & feel: theme CSS plus small HTML helpers.

Palette comes from the colours steel turns when it is tempered:
straw -> bronze -> purple -> blue. A job's progress bar and every status chip use it.
"""
import base64
import math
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

CSS = """
/* Archivo (variable: weight and width), served by the app itself from static/fonts (server.enableStaticServing), not from Google */
@font-face { font-family: 'Archivo'; font-style: normal; font-weight: 300 800; font-stretch: 62% 125%; font-display: swap;
  src: url(/app/static/fonts/archivo-latin-ext.woff2) format('woff2');
  unicode-range: U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, U+2C60-2C7F, U+A720-A7FF; }
@font-face { font-family: 'Archivo'; font-style: normal; font-weight: 300 800; font-stretch: 62% 125%; font-display: swap;
  src: url(/app/static/fonts/archivo-latin.woff2) format('woff2');
  unicode-range: U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD; }

:root {
  --plate: #ECEEF0; --sheet: #FFFFFF; --ink: #1F2A33; --muted: #566470; --line: #CBD1D6;
  --slate: #1D2C37; --navy: #1B3A57; --brand: #2C5A7E; --brand-hi: #366386; --arc: #F5B800;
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
  content: "MERP"; grid-column: 2; grid-row: 1; align-self: start; margin-top: .3rem;
  font-family: 'Archivo', sans-serif; font-stretch: 62%; font-variation-settings: "wdth" 62;
  font-weight: 800; font-size: 2.75rem; letter-spacing: .04em; color: #fff; line-height: .72;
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

/* ---- one look for every page ---------------------------------------------- */
[data-testid="stElementToolbar"] { display: none !important; }
[data-testid="stCaptionContainer"], .stCaption { color: var(--muted) !important; opacity: 1 !important; }
a:focus-visible, [role="tab"]:focus-visible, [data-testid="stPageLink-NavLink"]:focus-visible {
  outline: 3px solid var(--blue); outline-offset: 2px; }
[data-testid="stSidebar"] a:focus-visible, [data-testid="stSidebar"] button:focus-visible { outline-color: #fff; }
[data-testid="stSidebarNavLink"] { color: #D9E1E7; }
[data-testid="stSidebarNav"] [data-testid="stNavSectionHeader"], [data-testid="stSidebarNav"] span[data-testid="stHeader"] { color: #A9B7C1; }
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] button,
[data-testid="stSidebarCollapsedControl"] button { min-width: 2.75rem; min-height: 2.75rem; }
/* destructive actions look different from everything else */
.t-wait { color: var(--oxide); margin: .1rem 0 .4rem; }
/* a menu left open must not float above the dialog it opened */
body:has([data-testid="stDialog"]) [data-testid="stPopoverBody"]:not([data-testid="stDialog"] *) { display: none !important; }
[class*="st-key-danger-"] button { border-color: var(--oxide); color: var(--oxide); background: transparent; }
[class*="st-key-danger-"] button:hover { background: #F7E4E1; border-color: var(--oxide); color: #8A2A20; }
/* "Back" link at the top of an opened item */
[class*="st-key-back-"] button { padding-left: 0; font-weight: 700; color: var(--brand); min-height: 2.75rem; }

/* ---- lists: a table on a desktop, a stack of cards on a phone ---------------- */
.il-head, .il-row { display: grid; grid-template-columns: var(--cols); gap: .75rem; align-items: center; padding: .7rem 1rem; }
.il-head { font-size: .74rem; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); font-weight: 700;
  padding-bottom: .15rem; padding-top: .2rem; }
.il-cell { min-width: 0; overflow-wrap: anywhere; font-size: .95rem; }
.il-primary { font-weight: 800; font-stretch: 72%; font-variation-settings: "wdth" 72; font-size: 1.15rem; }
.il-sub { color: var(--muted); }
.il-row.p-urgent { box-shadow: inset 5px 0 0 var(--arc); }
.il-row.p-high { box-shadow: inset 5px 0 0 var(--bronze); }
.prio { font-weight: 700; } .prio.p-urgent::before, .prio.p-high::before { content: "●"; margin-right: .3rem; }
.prio.p-urgent::before { color: #B88A00; } .prio.p-high::before { color: var(--bronze); }
.prio.p-normal, .prio.p-low { font-weight: 500; color: var(--muted); }
.late { color: var(--oxide); font-weight: 700; }
[class*="st-key-il-"] { position: relative; gap: 0 !important; background: var(--sheet); border: 1px solid var(--line);
  border-radius: 4px; margin-bottom: .4rem; }
[class*="st-key-il-"]:hover { background: #F7F9FA; border-color: var(--brand); }
[class*="st-key-il-"]:has(button:focus-visible) { outline: 3px solid var(--blue); outline-offset: 2px; }
[class*="st-key-il-"] > [data-testid="stElementContainer"]:has(button) { position: absolute; inset: 0; z-index: 2; width: 100% !important; height: 100% !important; }
[class*="st-key-il-"] [data-testid="stButton"], [class*="st-key-il-"] button { width: 100%; height: 100%; min-height: 0; opacity: 0; cursor: pointer; }
.il-more { color: var(--muted); font-size: .9rem; margin: .25rem 0 .5rem; }
@media (max-width: 760px) {
  .il-head { display: none; }
  .il-row { grid-template-columns: 1fr 1fr; row-gap: .4rem; padding: .85rem 1rem; }
  .il-primary { grid-column: 1 / -1; font-size: 1.25rem; }
  .il-cell:not(.il-primary)::before { content: attr(data-label); display: block; font-size: .68rem; text-transform: uppercase;
    letter-spacing: .05em; color: var(--muted); font-weight: 700; }
  .il-cell.il-m0, .il-cell:empty, .il-cell:has(.p-normal, .p-low) { display: none; }
  .il-cell.il-wide { grid-column: 1 / -1; }
}

/* ---- summary tiles: four across, also on a phone --------------------------------- */
.tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .5rem; margin: .25rem 0 1.25rem; }
.tile { background: var(--sheet); border: 1px solid var(--line); border-top: 4px solid var(--c); border-radius: 4px;
  padding: .5rem .65rem .55rem; min-width: 0; }
.tile-go { cursor: pointer; }
.tile-go:hover { background: #F7F9FA; border-color: var(--brand); border-top-color: var(--c); }
.tile-go:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
.sec { scroll-margin-top: 4rem; }
.tile b { display: block; font-family: 'Archivo', sans-serif; font-stretch: 72%; font-variation-settings: "wdth" 72;
  font-weight: 800; font-size: 2rem; line-height: 1.05; color: var(--ink); }
.tile span { display: block; font-size: clamp(.68rem, 3vw, .85rem); font-weight: 600; color: var(--muted); line-height: 1.2; }
.tile em { display: block; font-style: normal; font-size: .72rem; font-weight: 700; color: var(--ct); margin-top: .15rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* ---- dial gauges (reports): two side by side, also on a phone ---------------------- */
.gauges { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .5rem; margin: .25rem 0 1.25rem; }
.gauge { background: var(--sheet); border: 1px solid var(--line); border-radius: 4px; padding: .5rem .65rem .6rem; min-width: 0; text-align: center; }
.gauge img { width: 100%; max-width: 15rem; height: auto; display: block; margin: 0 auto; }
.gauge b { display: block; font-family: 'Archivo', sans-serif; font-stretch: 72%; font-variation-settings: "wdth" 72;
  font-weight: 800; font-size: 1.7rem; line-height: 1.05; color: var(--ink); margin-top: -.2rem; }
.gauge span { display: block; font-size: clamp(.68rem, 3vw, .85rem); font-weight: 600; color: var(--muted); line-height: 1.2; }
.gauge em { display: block; font-style: normal; font-size: .75rem; font-weight: 700; margin-top: .2rem; }

.cbar { position: relative; height: .6rem; background: #E3E6E8; border-radius: 3px; overflow: hidden; margin: .15rem 0; }
.cbar i { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 3px; }
.cbar::after { content: ""; position: absolute; left: 66.7%; top: 0; bottom: 0; width: 2px; background: #1F2A30; }

/* ---- empty states, task cards, action rows ---------------------------------------- */
.empty { background: var(--sheet); border: 1px dashed var(--line); border-radius: 4px; padding: 1.4rem 1.2rem; text-align: center; }
.empty b { display: block; font-size: 1.1rem; margin-bottom: .2rem; }
.empty span { color: var(--muted); }
.section-note { color: var(--muted); font-size: .9rem; margin: -.25rem 0 .6rem; }
[class*="st-key-jt-"] { background: var(--sheet); border: 1px solid var(--line); border-left-width: 6px; border-radius: 4px;
  padding: .8rem 1rem .9rem; margin-bottom: .6rem; }
[class*="st-key-jt-overdue"] { border-left-color: #D93025; } [class*="st-key-jt-late"] { border-left-color: #F4A340; }
[class*="st-key-jt-pending"] { border-left-color: #BDE5B0; } [class*="st-key-jt-in_progress"] { border-left-color: #3F9D55; }
[class*="st-key-jt-blocked"] { border-left-color: #EBB3AB; } [class*="st-key-jt-paused"] { border-left-color: #D5C9E8; }
[class*="st-key-jt-completed"] { border-left-color: var(--blue); }
.jt-head { display: flex; justify-content: space-between; gap: .75rem; align-items: baseline; flex-wrap: wrap; }
.jt-name { font-weight: 700; font-size: 1.1rem; }
.jt-meta { color: var(--muted); font-size: .88rem; margin: .1rem 0 .4rem; }
/* ---- tree view of jobs and tasks ------------------------------------------------ */
ul.tree, ul.tree ul { list-style: none; margin: 0; padding: 0; }
ul.tree ul { margin-left: 1.1rem; padding-left: 1rem; border-left: 2px solid var(--line, #C9D1D6); }
ul.tree li { position: relative; margin: .35rem 0; }
ul.tree ul > li::before { content: ""; position: absolute; left: -1rem; top: 1.05rem; width: .9rem; border-top: 2px solid var(--line, #C9D1D6); }
.tr-node { display: flex; flex-wrap: wrap; align-items: baseline; gap: .15rem .6rem; padding: .35rem .6rem;
  background: #fff; border: 1px solid var(--line, #C9D1D6); border-left: 4px solid var(--steel); border-radius: 4px; }
.tr-node.s-completed { background: #F3F6FA; }
.tr-node.waits { border-style: dashed; border-left-style: solid; }
.serial { font-size: .72rem; font-weight: 700; letter-spacing: .04em; color: var(--muted); border: 1px solid var(--line, #c9d1da); border-radius: 6px; padding: 1px 6px; margin: 0 .5rem; white-space: nowrap; vertical-align: middle; }
.stepb { display: inline-block; min-width: 1.35rem; text-align: center; margin-right: .35rem; padding: 0 .3rem; border-radius: 5px; background: var(--ink); color: #fff; font-weight: 800; font-size: .8rem; letter-spacing: .02em; vertical-align: middle; }
.tr-name { font-weight: 700; } .tr-meta { color: var(--muted); font-size: .85rem; }
.tr-wait { color: var(--oxide); font-size: .85rem; font-weight: 600; } .tr-also { color: var(--muted); font-size: .8rem; font-style: italic; }
.tr-scope > summary { cursor: pointer; list-style: none; font-weight: 700; background: #E3ECF3; border-left-color: var(--brand); }
.tr-go { cursor: pointer; } .tr-go:hover { background: #F3F6FA; box-shadow: 0 0 0 2px #CFDCE6; }
[class*="st-key-tt-"] { display: none; }
.tr-desc { font-weight: 500; color: var(--ink); }
.tr-scope > summary::-webkit-details-marker { display: none; }
.tr-scope > summary::before { content: ""; border: .3rem solid transparent; border-left: .45rem solid var(--brand); margin-right: .1rem; align-self: center; }
.tr-scope[open] > summary::before { border: .3rem solid transparent; border-top: .45rem solid var(--brand); }
@media (max-width: 760px) { ul.tree ul { margin-left: .5rem; padding-left: .6rem; } ul.tree ul > li::before { left: -.6rem; width: .5rem; } }
.detail-title { font-weight: 800; font-stretch: 72%; font-variation-settings: "wdth" 72; font-size: 1.6rem; line-height: 1.15; margin: 0; }
.detail-sub { color: var(--muted); margin: .1rem 0 .3rem; }
.sec { font-weight: 700; font-stretch: 72%; font-variation-settings: "wdth" 72; font-size: 1.25rem; margin: 1.1rem 0 .4rem; }

/* Setups area tabs: two columns on a phone instead of wrapping onto a second line */
@media (max-width: 760px) {
  .st-key-setups_area [role="radiogroup"] { display: grid !important; grid-template-columns: repeat(2, minmax(0, 1fr)); width: 100% !important; max-width: none !important; gap: .5rem; }
  .st-key-setups_area, .st-key-setups_area [data-testid="stButtonGroup"] { width: 100% !important; }
  .st-key-setups_area button { width: 100% !important; min-width: 0; margin: 0 !important; justify-content: center; min-height: 3.4rem; font-weight: 600; }
  .st-key-setups_area button { border: 1.5px solid var(--line) !important; border-radius: 10px !important; box-shadow: none !important; background: var(--sheet) !important; color: var(--ink) !important; }
  .st-key-setups_area button[aria-checked="true"] { border: 2px solid var(--brand) !important; background: #E3ECF3 !important; color: var(--brand) !important; }
}

/* Tree view: the job bar is taller (easier to tap, and the title can use two lines) */
[class*="st-key-treejob-"] summary { min-height: 4.2rem; padding-top: .9rem; padding-bottom: .9rem; font-weight: 600; }
[class*="st-key-treejob-"] summary, [class*="st-key-treejob-"] summary p { font-size: 1.3rem !important; font-weight: 800 !important; line-height: 1.2; }

/* the parts and assemblies of a scope: a table on a computer, one card per item on a phone */
/* the job number and the scope number: the navy of the logo, so they are the first thing the eye finds */
.numchip { display: inline-block; font-weight: 800; letter-spacing: .02em; line-height: 1.2; border-radius: 4px; white-space: nowrap; }
.numchip.job { background: var(--navy); color: #fff; padding: .02em .45em; }
.numchip.scope { color: var(--navy); background: rgba(27,58,87,.10); border: 2px solid var(--navy); padding: 0 .35em; }
/* the interactive tree of a scope */
.tri { font-size: .92rem; line-height: 1.25; }
.tri .arr { color: var(--muted, #5b6770); margin-right: .3rem; }
.tri .lvl { font-size: .66rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted, #5b6770); margin-left: .45rem; }
.tri .d { color: var(--muted, #5b6770); font-size: .8rem; }
.tri-n { text-align: right; font-weight: 700; padding-right: .5rem; font-size: 1rem; }
.tri-h { font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted, #5b6770); font-weight: 600; }
.tri-total { margin: .6rem 0; padding: .5rem .75rem; border-left: 5px solid var(--navy); background: rgba(27,58,87,.07); font-size: .95rem; }
.tri-total b { color: var(--navy); }
[class*="st-key-trow-"] { border-top: 1px solid var(--line, #dfe4e8); padding-top: .15rem; }
[class*="st-key-trow-"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .35rem !important; }
[class*="st-key-trow-"] [data-testid="stColumn"] { min-width: 0 !important; }
[class*="st-key-trow-"] [data-testid="stNumberInputStepUp"], [class*="st-key-trow-"] [data-testid="stNumberInputStepDown"] { display: none; }
[class*="st-key-trow-"] input[type="number"], [class*="st-key-trow-"] [data-testid="stNumberInput"] input { text-align: right; font-weight: 700; }
[class*="st-key-trow-"] button { min-height: 2.2rem; padding: 0 .3rem; }
[class*="st-key-tstep-"] button { min-height: 1.9rem; padding: 0; font-weight: 700; }
[class*="st-key-tstep-"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .25rem !important; }
[class*="st-key-tstep-"] [data-testid="stColumn"] { min-width: 0 !important; }
[class*="st-key-tsel-"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .25rem !important; }
[class*="st-key-tsel-"] [data-testid="stColumn"] { min-width: 0 !important; }
[class*="st-key-tsel-"] [data-testid="stColumn"]:first-child { flex: 0 0 1.7rem !important; width: 1.7rem !important; }
[class*="st-key-tselbar-"] { margin-bottom: .35rem; }
[class*="st-key-sname-"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .25rem !important; }
[class*="st-key-sname-"] [data-testid="stColumn"] { min-width: 0 !important; }
[class*="st-key-sname-"] [data-testid="stColumn"]:first-child { flex: 0 0 2.3rem !important; width: 2.3rem !important; }
[class*="st-key-sname-"] button { min-height: 1.9rem; padding: 0; font-weight: 700; }
[class*="st-key-sname-"][class*="_dirty"] { background: rgba(224, 168, 0, .13); border-left: 3px solid #e0a800; border-radius: .25rem; padding-left: .25rem; }
.tri .rt { font-size: .7rem; font-weight: 700; letter-spacing: .04em; color: var(--navy, #1f4a73); background: rgba(31, 74, 115, .1); border-radius: .25rem; padding: .05rem .35rem; margin-left: .45rem; }
.tri-meta { font-size: .78rem; color: var(--muted, #5b6770); margin-left: .5rem; }
.tri-steps { font-size: .72rem; font-weight: 700; letter-spacing: .05em; color: var(--muted); text-transform: uppercase; }
@media (max-width: 640px) { .tri-steps { display: none; } }
@media (max-width: 640px) {      /* on a phone the step letters (one or two each) wrap into rows of seven so that none is cut short */
  [class*="st-key-sname-"] [data-testid="stHorizontalBlock"]:has(button), [class*="st-key-tstep-"] [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; row-gap: .25rem !important; }
  [class*="st-key-sname-"] [data-testid="stHorizontalBlock"]:has(button) > [data-testid="stColumn"], [class*="st-key-tstep-"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex: 0 0 calc(14.2857% - .25rem) !important; width: calc(14.2857% - .25rem) !important; }
  [class*="st-key-sname-"] [data-testid="stHorizontalBlock"]:has(button) > [data-testid="stColumn"]:first-child, [class*="st-key-tstep-"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child { display: none !important; }
}
.itbl td.steps { white-space: nowrap; }
.stp { display: inline-block; min-width: 1.6rem; text-align: center; margin-right: .25rem; padding: 1px 6px; border: 1px solid var(--line); border-radius: 6px; font-weight: 700; font-size: .82rem; color: var(--muted); background: var(--sheet); }
.stp i { font-style: normal; font-weight: 600; margin-left: .3rem; font-size: .72rem; }
.stp.part { color: #8a5a00; border-color: #e0b24d; background: #fff6df; }
.stp.done { color: #1d6b3a; border-color: #86c79a; background: #e6f5ec; }
.itbl { overflow-x: auto; margin: 0 0 .6rem; }
.itbl table { width: 100%; border-collapse: collapse; font-size: .9rem; }
.itbl th { text-align: left; font-size: .72rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted, #5b6770); padding: .35rem .5rem; border-bottom: 2px solid var(--line, #cfd6db); }
.itbl td { padding: .45rem .5rem; border-bottom: 1px solid var(--line, #dfe4e8); vertical-align: top; }
.itbl .n { text-align: right; }
.itbl td[data-l="Made"], .itbl td[data-l="Planned"] { white-space: nowrap; }
.itbl td.item .arr { color: var(--muted, #5b6770); margin-right: .3rem; }
.itbl td.item .lvl { font-size: .66rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted, #5b6770); margin-left: .45rem; }
.itbl td.item .d { color: var(--muted, #5b6770); font-size: .8rem; }
.itbl tr.top td { border-top: 2px solid var(--line, #cfd6db); }
.itbl tr.rep td.item b { font-weight: 500; }
.itbl td.per { white-space: nowrap; font-weight: 600; }
.itbl td.ok { color: #1f7a4d; } .itbl td.warn { color: #a65b00; font-weight: 600; }
@media (max-width: 640px) {
  .itbl thead { display: none; }
  .itbl tr { display: block; border: 1px solid var(--line, #dfe4e8); border-radius: 4px; margin-bottom: .4rem; padding: .3rem .5rem; background: var(--sheet, #fff); }
  .itbl td { display: flex; justify-content: space-between; gap: 1rem; border: 0; padding: .15rem 0; text-align: right; }
  .itbl td:empty { display: none; }
  .itbl tr { margin-left: calc(var(--d, 0) * .9rem); }
  .itbl td.item { display: block; text-align: left; padding-bottom: .25rem; }
  .itbl td.item::before { display: none; }
  .itbl td.item .ind { padding-left: 0 !important; }
  .itbl tr.top td { border-top: 0; }
  .itbl td::before { content: attr(data-l); font-size: .72rem; text-transform: uppercase; color: var(--muted, #5b6770); text-align: left; }
}
/* the job's four buttons (Add scope, Add task, Edit job, More): two columns on a phone */
@media (max-width: 760px) {
  .st-key-jobactions [data-testid="stHorizontalBlock"] { flex-direction: row !important; flex-wrap: wrap !important; gap: .5rem !important; }
  .st-key-jobactions [data-testid="stColumn"] { flex: 1 1 calc(50% - .5rem) !important; min-width: calc(50% - .5rem) !important; width: auto !important; }
}

/* scope heading: the name and its menu button stay on one row on a phone */
[class*="st-key-scope-head-"] [data-testid="stHorizontalBlock"] { flex-direction: row !important; flex-wrap: nowrap !important; }
[class*="st-key-scope-head-"] [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; flex: 1 1 auto !important; }
[class*="st-key-scope-head-"] [data-testid="stColumn"]:last-child { flex: 0 0 auto !important; }

/* ---- bottom navigation (phones only) ------------------------------------------------ */
.st-key-bottomnav { display: none; }
@media (max-width: 760px) {
  [data-testid="stMainBlockContainer"] { padding: 1rem 1rem 5rem !important; }
  h1, [data-testid="stHeading"] h1 { font-size: 2.1rem !important; margin-bottom: .1rem; }
  .st-key-bottomnav { display: flex !important; flex-direction: row !important; position: fixed; left: 0; right: 0; bottom: 0;
    z-index: 999; gap: 0 !important; background: var(--slate); border-top: 1px solid rgba(255,255,255,.2);
    padding: 0 9.5rem env(safe-area-inset-bottom) 0; }   /* the right end of the bottom row is Streamlit's own "Manage app" button: the Menu button is beside it */
  .st-key-bottomnav > [data-testid="stElementContainer"] { flex: 1 1 100%; min-width: 0; width: 100% !important; }
  /* one long button that opens the menu, on the lowest row beside "Manage app", as high as it (about 2.6rem), a tab on the left edge as Manage app is on the right */
  .st-key-bottomnav .bn-menu { display: flex; flex-direction: row; align-items: center; justify-content: center; gap: .6rem;
    height: 2.6rem; min-height: 2.6rem; padding: 0 1rem; border-radius: 0 8px 8px 0; color: #fff; text-decoration: none;
    font-size: 1rem; font-weight: 700; background: rgba(255,255,255,.14); border: 0; border-left: 0; width: 100%; cursor: pointer; line-height: 1; }
  .st-key-bottomnav .bn-menu:active { background: rgba(255,255,255,.26); }
}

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
.chip-empty { background: transparent; color: #4A5560; border: 1px solid #AEB7BE; }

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
.stack b { color: #1F2A30; } .stack b.k-overdue { color: #fff; }
.keyl { display: inline-flex; align-items: center; gap: .35rem; font-size: .82rem; color: var(--ink); }
.keyl i { width: .85rem; height: .85rem; border: 1px solid #1F2A30; display: inline-block; }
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
.brand-lockup { display: flex; align-items: stretch; gap: 1.1rem; margin-top: 3rem; }
.brand-lockup img { height: 5.2rem; flex: none; }
.brand-text { display: flex; flex-direction: column; justify-content: space-between; height: 5.2rem; min-width: 0; }
.brand-co { color: #C5D4DF; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; white-space: nowrap;
  font-size: clamp(.55rem, 3.3vw, .95rem); line-height: 1; }
.brand-xl { font-family: 'Archivo'; font-weight: 800; font-stretch: 62%; font-variation-settings: "wdth" 62;
  font-size: 4.5rem; line-height: .8; letter-spacing: .03em; color: #fff; }
.brand-lockup { margin-bottom: 1.75rem; }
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


def strip_tags(html: str) -> str:
    import re
    return re.sub(r"<[^>]+>", "", html or "").strip() or "item"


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
                  priority: pd.Series | None = None):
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
        bar = st.columns([1] * len(actions) + [max(1, 5 - len(actions))])
        for n, (col, (m, (label, handler))) in enumerate(zip(bar, actions.items())):
            if col.button(label, key=f"{key}_act_{m}", icon=":material/add:", type="primary" if n == 0 else "secondary",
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


def bottom_nav() -> None:
    """Phone-only bar at the bottom: one long Menu button that opens the full sidebar (every page is in it)."""
    with st.container(key="bottomnav"):
        st.html('<button type="button" class="bn-menu" aria-label="Open menu">'
                '<span aria-hidden="true" style="font-size:1.25rem;line-height:1">&#9776;</span>Menu</button>'
                "<script>if(!window.__bnMenu){window.__bnMenu=1;document.addEventListener('click',function(ev){"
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


def step_badge(letter, name: str | None = None) -> str:
    """The manufacturing step of a task as a small dark letter (nothing when the task has no step)."""
    letter = str(letter or "").strip()[:2].upper()
    return f'<span class="stepb" title="{e(name or letter)}">{e(letter)}</span>' if letter else ""


def e(value) -> str:
    """HTML-escape any user-entered text before placing it in markup."""
    return escape("" if value is None else str(value))
