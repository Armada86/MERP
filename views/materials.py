import streamlit as st

from merp import auth, catalog, db, ui, util

user = auth.current_user()
st.title("Materials")
st.caption("Stock levels. Finishing a task takes the materials it used out of stock. Tap a material to see where it is used "
           "or adjust its stock." + (" Add or edit materials in Setups." if user["role"] == "admin" else ""))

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
    return ('<span class="chip chip-blocked">Low stock</span>' if r["low_stock"]
            else '<span class="chip chip-completed">OK</span>')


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
    empty=("No materials yet", "An administrator adds materials in Setups."), back="All materials")

if mat_id is not None:
    row = mats.set_index("id").loc[mat_id]
    ui.detail_header("mat", f"{row['name']}", f"{catalog.describe(row['type_name'], util.nn(row['category_name']), util.nn(row['substrate_name']))}"
                     f"{(' · ' + catalog.dims(row)) if catalog.dims(row) else ''} · {float(row['stock_qty']):g} {row['unit']} in stock",
                     edit_area="Materials", item_id=mat_id)
    tab_used, tab_adj = st.tabs(["Used by tasks", "Adjust stock"])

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
            if st.form_submit_button("Update stock", type="primary"):
                if delta == 0:
                    st.error("Enter an amount other than zero.")
                else:
                    db.run("UPDATE raw_materials SET stock_qty = stock_qty + :d WHERE id = :i", d=delta, i=int(mat_id))
                    st.rerun()
