"""The Materials page for what the shop has made: parts, sub-assemblies and assemblies counted by the tasks (rules and data: items.py), listed with their
full code (part number - scope number - job number) so the same part number in another scope or job is never mixed up with it."""
import pandas as pd
import streamlit as st

from merp import items, util
from screens import ui

KINDS = {"raw": "Raw material", "part": "Parts", "subassembly": "Sub-assemblies", "assembly": "Assemblies", "labels": "Labels"}     # the tabs of Materials, in this order
PLURAL = {"part": "parts", "subassembly": "sub-assemblies", "assembly": "assemblies"}
SINGULAR = {"part": "Part", "subassembly": "Sub-assembly", "assembly": "Assembly"}


def _status(r) -> str:
    a = int(r["available"])
    if a == 0 and int(r["in_process"]) > 0:
        return '<span class="chip chip-in_progress">In process</span>'
    if a < 0:
        return '<span class="chip chip-blocked">Used more than made</span>'
    if a == 0:
        return '<span class="chip chip-pending">None left</span>'
    return '<span class="chip chip-completed">In stock</span>'


def counted(df: pd.DataFrame) -> pd.DataFrame:
    """The rows somebody has really counted (the list can also hold items that were not made yet)."""
    return df[(df["made"] != 0) | (df["used"] != 0) | (df["scrap"] != 0) | (df["thru"] != 0)]


def level_counts(df: pd.DataFrame) -> dict[str, int]:
    """The same numbers as items.level_counts(), from a list that is already built."""
    c = counted(df)["level"].value_counts()
    return {lv: int(c.get(lv, 0)) for lv in items.LEVELS}


def _scope_text(r) -> str:
    return f'{ui.e(r["scope_number"])} · {ui.e(util.nn(r["scope_title"]) or "")}'


def _pick(df: pd.DataFrame) -> pd.DataFrame:
    """The Job and Scope boxes above the Parts, Sub-assemblies and Assemblies lists: what they pick is kept while the person moves between those tabs and in and out of an item.
    Returns the rows of the chosen job and scope (all of them while a box says All). A choice that no longer has rows (a deleted scope) falls back to All."""
    ss = st.session_state
    jobs = df.drop_duplicates("job_id").sort_values("job_number")
    jmap = {int(r.job_id): f"{r.job_number} · {util.nn(r.project) or ''}".strip(" ·") for r in jobs.itertuples()}
    if ss.get("mf_job") not in jmap:
        ss["mf_job"] = None
    scopes = df if ss["mf_job"] is None else df[df["job_id"] == ss["mf_job"]]
    scopes = scopes.drop_duplicates("scope_id").sort_values(["job_number", "scope_number"])
    smap = {int(r.scope_id): (f"{r.scope_number} · {util.nn(r.scope_title) or ''}".strip(" ·") + (f"  ({r.job_number})" if ss["mf_job"] is None else ""))
            for r in scopes.itertuples()}
    if ss.get("mf_scope") not in smap:
        ss["mf_scope"] = None

    def _job_changed():
        ss["mf_job"] = ss.get("mf_job_w")
        ss["mf_scope"] = None                                                         # the scopes of the other job are not the same

    c1, c2 = st.columns(2)
    c1.selectbox("Job", [None, *jmap], index=([None, *jmap]).index(ss["mf_job"]), key="mf_job_w", on_change=_job_changed,
                 format_func=lambda j: "All jobs" if j is None else jmap[j])
    c2.selectbox("Scope", [None, *smap], index=([None, *smap]).index(ss["mf_scope"]), key=f"mf_scope_w_{ss['mf_job']}",      # (a new key per job: a new box, not the old choice)
                 on_change=lambda: ss.update(mf_scope=ss.get(f"mf_scope_w_{ss['mf_job']}")), format_func=lambda sc: "All scopes" if sc is None else smap[sc])
    out = df
    if ss["mf_job"] is not None:
        out = out[out["job_id"] == ss["mf_job"]]
    if ss["mf_scope"] is not None:
        out = out[out["scope_id"] == ss["mf_scope"]]
    return out


def view(kind: str, df: pd.DataFrame) -> None:
    """The list of one level (parts, sub-assemblies or assemblies); a tapped row opens the item with its history.
    The Job and Scope boxes narrow each of these lists to one job or one scope of it."""
    ss = st.session_state
    everything = df
    if ss.get("mitem_forced") is None and ss.get("mitem_mode") is None and not df.empty:
        df = _pick(df)
    shown = df[df["level"] == kind]
    if ss.get("mitem_forced") is None and ss.get("mitem_mode") is None:
        st.checkbox("Also list the ones that are not made yet", value=bool(ss.get("mitem_all_v")), key="mitem_all_w",      # (a widget's own state is dropped while it is not shown)
                    on_change=lambda: ss.update(mitem_all_v=ss.get("mitem_all_w")),
                    help="Items of the scopes that no task has counted yet (nothing is in stock of them).")
    iid, _mode = ui.master_detail(
        "mitem", shown, shown["id"],
        [ui.Col("Code", kind="html", fmt=lambda r: f'<b>{ui.e(r["code"])}</b><div class="il-sub" style="font-weight:400;font-stretch:100%;font-variation-settings:\'wdth\' 100;font-size:.82rem">{ui.e(util.nn(r["description"]) or "")}</div>', width="1.8fr"),
         ui.Col("Job", kind="html", fmt=lambda r: f'{ui.e(r["job_number"])}<div class="il-sub">{ui.e(util.nn(r["project"]) or "")}</div>', width="1.2fr", mobile=False),
         ui.Col("Scope", kind="html", fmt=_scope_text, width="1.3fr", mobile=False),
         ui.Col("In stock", kind="html", fmt=lambda r: f'<b>{int(r["available"])}</b> pcs', width=".8fr"),
         ui.Col("In process", kind="html", fmt=lambda r: (f'<b>{int(r["in_process"])}</b> pcs<div class="il-sub">{ui.e(r["progress"])}</div>' if int(r["in_process"]) else "–"), width=".9fr"),
         ui.Col("Made", kind="html", fmt=lambda r: f'{int(r["made"])} of {int(r["qty_needed"])}', width=".8fr", mobile=False),
         ui.Col("Used", kind="html", fmt=lambda r: str(int(r["used"])), width=".6fr", mobile=False),
         ui.Col("Status", kind="html", fmt=_status, width="1.1fr")],
        empty=((f"No {PLURAL[kind]} made yet",
                "They show here as soon as a task counts or finishes pieces of them. Set what a task makes when you add or edit the task on the job page.")
               if everything[everything["level"] == kind].empty else
               (f"No {PLURAL[kind]} made in this job or scope", "Choose All jobs or All scopes above to see the rest.")),
        back=f"All {PLURAL[kind]}")
    if iid is not None:
        _detail(int(iid), everything)


def _detail(item_id: int, df: pd.DataFrame) -> None:
    row = df[df["id"] == item_id]
    if row.empty:
        ui.close_detail("mitem")
        return
    r = row.iloc[0]
    ui.detail_header("mitem", r["code"], f'{SINGULAR[r["level"]]}{" · " + r["description"] if util.nn(r["description"]) else ""} · '
                     f'job {r["job_number"]}{" · " + r["project"] if util.nn(r["project"]) else ""} · scope {r["scope_number"]} {util.nn(r["scope_title"]) or ""}'.rstrip())
    a, a2, b, c, d = st.columns(5)
    a.metric("In stock", int(r["available"]), help="Made minus what later tasks used.")
    a2.metric("In process", int(r["in_process"]), help="Counted at a step of its route, not yet at the next one. " + (f'Counted so far: {r["progress"]}.' if r["progress"] else ""))
    b.metric("Made", f'{int(r["made"])} of {int(r["qty_needed"])}', help="Counted at the last step of its route (or with no route): this is what goes into stock.")
    c.metric("Used by tasks", int(r["used"]))
    d.metric("Scrapped", int(r["scrap"]))
    if st.button(f"Open job {r['job_number']}", key=f"mitem_job_{item_id}", icon=":material/open_in_new:"):
        ui.open_item("job", int(r["job_id"]))
        st.switch_page("views/jobs.py")
    t_hist, t_where = st.tabs(["History", "Made and used by"])
    with t_hist:
        hist = items.history(item_id, 300)
        if hist.empty:
            ui.empty_state("Nothing counted yet", "Every count of this item (made, used, scrapped, taken back) is listed here.")
        else:
            st.dataframe(pd.DataFrame({
                "When": hist["created_at"].map(lambda t: util.local(t).strftime("%Y-%m-%d %H:%M")),
                "What": hist["kind"].map(items.KIND_LABEL), "Pieces": hist["qty"].astype(int),
                "Task": hist["task"].fillna(""), "By": hist["person"].fillna(""), "Note": hist["note"].fillna("")}),
                hide_index=True, width="stretch", column_config={"Pieces": st.column_config.NumberColumn(format="%+d")})
            if len(hist) == 300:
                st.caption("The latest 300 counts.")
    with t_where:
        tasks = items.made_by(item_id)
        if tasks.empty:
            ui.empty_state("No task makes or uses it", "Set it in the task's *What this task makes and uses*.")
        else:
            st.dataframe(pd.DataFrame({
                "Task": tasks["sequence"].astype(int).astype(str) + ". " + tasks["task"], "Department": tasks["department"],
                "": tasks["role"].map({"output": "Makes", "input": "Uses"}), "Pieces": tasks["qty"].astype(int),
                "Status": tasks["status"].map(ui.STATUS_LABEL)}), hide_index=True, width="stretch")
        made_of = items.components_of(item_id)
        if made_of:
            names = df.set_index("id")["part_number"].to_dict() | {int(x.id): x.part_number for x in items.items_df([int(r["scope_id"])]).itertuples()}
            st.caption("Made of (in one): " + ", ".join(f"{q} × {names.get(c, c)}" for c, q in made_of.items()))
