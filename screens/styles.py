"""The look of the whole app: the theme CSS (palette, cards, chips, the phone layout) and the call that puts it on a page. screens/ui.py re-exports both, so
ui.inject() and ui.CSS work as before. The palette comes from the colours steel turns when it is tempered: straw, bronze, purple, blue."""
import streamlit as st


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
[class*="st-key-lst_row_"] { flex-wrap: nowrap !important; }                      /* one entry, one line, on a phone too */
[class*="st-key-lst_row_"] > :first-child { flex: 1 1 0 !important; min-width: 0 !important; }
[class*="st-key-lst_row_"] > :not(:first-child) { flex: 0 0 auto !important; width: auto !important; }
@media (max-width: 640px) { [class*="st-key-lst_add_level_"] button p, [class*="st-key-lst_add_category_"] button p { display: none; } }
.cat-line { margin-bottom: .6rem; overflow-wrap: anywhere; }
.cat-line .cat-name { font-weight: 500; }
.cat-line.cat-level .cat-name { font-weight: 800; font-size: 1.1rem; }
.cat-line.cat-category .cat-name { font-weight: 700; }
.cat-line .cat-used { opacity: .6; font-size: .85rem; white-space: nowrap; }
.user-block { padding: .15rem 0 .25rem; }                     /* (the menu already draws the line above it) */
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
  .st-key-bottomnav .bn-row { display: flex; gap: .4rem; width: 100%; }
  .st-key-bottomnav .bn-find { display: flex; align-items: center; justify-content: center; gap: .4rem; flex: 0 0 auto; height: 2.6rem; padding: 0 1rem;
    border: 0; border-radius: 8px; color: #fff; font-size: 1rem; font-weight: 700; background: var(--brand); cursor: pointer; line-height: 1; }
  .st-key-bottomnav .bn-menu { display: flex; flex-direction: row; align-items: center; justify-content: center; gap: .6rem;
    height: 2.6rem; min-height: 2.6rem; padding: 0 1rem; border-radius: 0 8px 8px 0; color: #fff; text-decoration: none;
    font-size: 1rem; font-weight: 700; background: rgba(255,255,255,.14); border: 0; border-left: 0; width: 100%; cursor: pointer; line-height: 1; }
  .st-key-bottomnav .bn-menu:active { background: rgba(255,255,255,.26); }
}

/* ---- Find: what is known about the thing that was found ------------------------------ */
table.facts { border-collapse: collapse; width: 100%; max-width: 46rem; margin: .3rem 0 .6rem; }
table.facts th { text-align: left; vertical-align: top; color: var(--muted); font-weight: 600; font-size: .9rem; padding: .3rem 1rem .3rem 0; white-space: nowrap; width: 1%; }
table.facts td { padding: .3rem 0; white-space: pre-wrap; overflow-wrap: anywhere; }
table.facts tr + tr th, table.facts tr + tr td { border-top: 1px solid var(--line); }
.fd-row { padding: .25rem 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.fd-parts { white-space: pre-wrap; font-weight: 600; overflow-wrap: anywhere; }

/* ---- a sheet of a drawing: fits the window; zoomed in, it scrolls ------------------ */
.drw-sheet { max-height: 70vh; overflow: auto; background: var(--sheet); border: 1px solid var(--line); }
.drw-sheet img { display: block; max-width: none; height: auto; }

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
