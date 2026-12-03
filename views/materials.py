import streamlit as st

from merp import auth, db, ui

user = auth.current_user()
st.title("Materials")
st.caption("Stock levels. Finishing a task takes the materials it used out of stock. Tap a material to see where it is used "
           "or adjust its stock." + (" Add or edit materials in Setups." if user["role"] == "admin" else ""))

mats = db.df("""
    SELECT id, sku, name, unit, stock_qty, reorder_level, active,
           stock_qty <= reorder_level AS low_stock
    FROM raw_materials ORDER BY active DESC, name""")


def stock(r):
    return f'{float(r["stock_qty"]):g} {ui.e(r["unit"])}'


def level(r):
    return ('<span class="chip chip-blocked">Low stock</span>' if r["low_stock"]
            else '<span class="chip chip-completed">OK</span>')


mat_id, mode = ui.master_detail(
    "mat", mats, mats["id"],
    [ui.Col("Material", "name", width="1.6fr"), ui.Col("SKU", "sku", width=".9fr", mobile=False),
     ui.Col("In stock", kind="html", fmt=stock, width="1fr"),
     ui.Col("Reorder at", kind="html", fmt=lambda r: f'{float(r["reorder_level"]):g} {ui.e(r["unit"])}', width="1fr", mobile=False),
     ui.Col("Level", kind="html", fmt=level, width=".9fr")],
    empty=("No materials yet", "An administrator adds materials in Setups."), back="All materials")

if mat_id is not None:
    row = mats.set_index("id").loc[mat_id]
    ui.detail_header("mat", f"{row['name']}", f"{row['sku']} · {float(row['stock_qty']):g} {row['unit']} in stock",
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
