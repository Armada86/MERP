import pandas as pd
import streamlit as st

from merp import auth, catalog, db, items, label_book, lots_ui, services, stock_ui, ui, util

user = auth.current_user()
st.title("Materials")
st.caption("Stock levels. Finishing a task takes the materials it used out of stock. Tap a material to see where it is used "
           "or adjust its stock." + (" Add or edit materials in Setups." if user["role"] == "admin" else "")
           + " The pieces that tasks make (parts, sub-assemblies, assemblies) are under the Made tabs, each with the scope and job it belongs to. "
           "Every label that was made (skid labels and material labels) is under Labels made: open one by its number or by scanning it.")

# ---- what has been made: parts, sub-assemblies and assemblies, each with its full code (part - scope - job) ----
ss = st.session_state
ss.setdefault("mat_kind", "raw")
if ss.get("mat_forced") is not None or ss.get("mat_mode") is not None:
    ss["mat_kind"] = "raw"                                            # a material was opened (from the overview or a notification)
made = items.stock_df(include_unmade=bool(ss.get("mitem_all_v")))
if all(ss.get(k) is None for k in ("mat_forced", "mat_mode", "mitem_forced", "mitem_mode", "mlabel_forced", "mlabel_mode")):
    n = stock_ui.level_counts(made) | {"labels": label_book.count()}
    st.segmented_control("Kind", list(stock_ui.KINDS), default=ss["mat_kind"], key="mat_kind_w", label_visibility="collapsed",
                         format_func=lambda k: stock_ui.KINDS[k] + ("" if k == "raw" else f" ({n[k]})"),
                         on_change=lambda: ss.update(mat_kind=ss.get("mat_kind_w") or ss["mat_kind"]))
if ss["mat_kind"] == "labels":
    label_book.view()
    st.stop()
if ss["mat_kind"] != "raw":
    stock_ui.view(ss["mat_kind"], made)
    st.stop()

mats = db.df("""
    SELECT m.id, m.name, m.unit, m.thickness, m.length, m.width, m.stock_qty, m.reorder_level, m.active, m.type_id,
           m.stock_qty <= m.reorder_level AS low_stock, mt.name AS type_name, mc.name AS category_name, ms.name AS substrate_name
    FROM raw_materials m LEFT JOIN material_types mt ON mt.id = m.type_id
         LEFT JOIN material_categories mc ON mc.id = m.category_id
         LEFT JOIN material_substrates ms ON ms.id = m.substrate_id
    ORDER BY m.active DESC, m.name""")


def stock(r):
    return f'{float(r["stock_qty"]):g} {ui.e(r["unit"])}'


def level(r):
    if float(r["stock_qty"]) < 0:
        return '<span class="chip chip-blocked">Below zero</span>'
    return ('<span class="chip chip-blocked">Low stock</span>' if r["low_stock"]
            else '<span class="chip chip-completed">OK</span>')


if user["role"] == "admin":
    bad = services.stock_mismatches()
    if not bad.empty:
        st.warning("The stock of " + ", ".join(bad["name"].head(5)) + (f" and {len(bad) - 5} more" if len(bad) > 5 else "")
                   + " does not match its stock history: someone changed the number outside MERP. Open the material and adjust it with a reason to bring them together.")


shown = mats
if st.session_state.get("mat_forced") is None:
    types = db.df("SELECT id, name FROM material_types ORDER BY position, name")
    names = dict(zip(types["id"].astype(int), types["name"]))
    counts = mats["type_id"].value_counts()
    pick = st.pills("Level", ["all", *names], default="all", key="mat_level", label_visibility="collapsed",
                    format_func=lambda k: "All" if k == "all" else f"{names[k]} ({int(counts.get(k, 0))})")
    if pick and pick != "all":
        shown = mats[mats["type_id"] == pick]

mat_id, mode = ui.master_detail(
    "mat", shown, shown["id"],
    [ui.Col("Material", "name", width="1.6fr"),
     ui.Col("Level", kind="html", fmt=lambda r: ui.e(catalog.describe(r["type_name"], r["category_name"], r["substrate_name"])), width="1.5fr"),
     ui.Col("Size", kind="html", fmt=lambda r: ui.e(catalog.dims(r) or "-"), width="1.1fr", mobile=False),
     ui.Col("In stock", kind="html", fmt=stock, width="1fr"),
     ui.Col("Reorder at", kind="html", fmt=lambda r: f'{float(r["reorder_level"]):g} {ui.e(r["unit"])}', width="1fr", mobile=False),
     ui.Col("Status", kind="html", fmt=level, width=".9fr")],
    actions={"receive": ("Receive material", lambda: lots_ui.open_receive())},
    empty=("No materials yet", "An administrator adds materials in Setups."), back="All materials")

if mat_id is not None:
    row = mats.set_index("id").loc[mat_id]
    ui.detail_header("mat", f"{row['name']}", f"{catalog.describe(row['type_name'], util.nn(row['category_name']), util.nn(row['substrate_name']))}"
                     f"{(' · ' + catalog.dims(row)) if catalog.dims(row) else ''} · {float(row['stock_qty']):g} {row['unit']} in stock",
                     edit_area="Materials", item_id=mat_id)
    tab_used, tab_lots, tab_adj, tab_hist = st.tabs(["Used by tasks", "Lots", "Adjust stock", "History"])

    with tab_lots:
        lots_ui.lots_tab(int(mat_id), user)

    with tab_used:
        used = db.df("""
            SELECT j.job_number, t.name AS task, d.name AS department, t.status, tm.qty_required AS qty,
                   tm.added_by IS NOT NULL AS added_by_operator
            FROM task_materials tm JOIN tasks t ON t.id = tm.task_id JOIN jobs j ON j.id = t.job_id
            JOIN departments d ON d.id = t.department_id
            WHERE tm.material_id = :m AND j.status <> 'cancelled' ORDER BY (t.status = 'completed'), j.id, t.sequence""",
                     m=int(mat_id))
        if used.empty:
            ui.empty_state("No task uses this material yet", "Add it to a task's planned materials on the Jobs & tasks page.")
        else:
            st.dataframe(used.assign(status=used["status"].map(ui.STATUS_LABEL),
                                     added_by_operator=used["added_by_operator"].map({True: "Operator", False: "Planned"})),
                         hide_index=True, width="stretch",
                         column_config={"job_number": "Job", "task": "Task", "department": "Department",
                                        "status": "Status", "qty": st.column_config.NumberColumn("Quantity", format="%.3f"),
                                        "added_by_operator": "Added by"})

    with tab_adj:
        with st.form(f"adjust_{mat_id}"):
            delta = st.number_input("Change (positive to receive, negative to issue)", step=1.0, format="%.3f")
            note = st.text_input("Reason or reference", placeholder="Delivery note 4471, stock count, scrapped sheet ...",
                                 help="Required. It is kept with the change in the History tab.")
            if st.form_submit_button("Update stock", type="primary"):
                try:
                    services.adjust_stock(int(mat_id), float(delta), note, user["id"])
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))

    with tab_hist:
        hist = db.df("""
            SELECT s.created_at, s.kind, s.qty, s.note, e.full_name AS who, j.job_number, t.name AS task, l.code AS lot
            FROM stock_movements s LEFT JOIN material_lots l ON l.id = s.lot_id LEFT JOIN employees e ON e.id = s.created_by
                 LEFT JOIN tasks t ON t.id = s.task_id LEFT JOIN jobs j ON j.id = t.job_id
            WHERE s.material_id = :m ORDER BY s.created_at DESC, s.id DESC LIMIT 300""", m=int(mat_id))
        if hist.empty:
            ui.empty_state("No stock changes yet", "Every receipt, issue and task that used this material is listed here.")
        else:
            kinds = {"opening": "Opening stock", "receipt": "Received", "issue": "Issued", "adjustment": "Adjusted",
                     "task_use": "Used by a task", "task_reopen": "Put back (task reopened or deleted)",
                     "lot_draw": "Taken from a lot by a task", "lot_return": "Put back into a lot", "relabel": "Given a lot label"}
            st.dataframe(pd.DataFrame({
                "When": hist["created_at"].map(lambda t: util.local(t).strftime("%Y-%m-%d %H:%M")),
                "What": hist["kind"].map(kinds), "Change": hist["qty"].astype(float),
                "Lot": hist["lot"].fillna(""), "Job": hist["job_number"].fillna(""), "Task": hist["task"].fillna(""),
                "By": hist["who"].fillna(""), "Reason": hist["note"].fillna("")}),
                hide_index=True, width="stretch", column_config={"Change": st.column_config.NumberColumn(format="%+.3f")})
            if len(hist) == 300:
                st.caption("The latest 300 changes.")
