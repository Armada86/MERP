import streamlit as st

from merp import db, ui

st.title("Materials")
st.caption("Stock levels. Finishing a task takes the materials it used out of stock. Select a material to see where it is used or adjust its stock. Administrators add and edit materials in Setups.")

mats = db.df("""
    SELECT id, sku, name, unit, stock_qty, reorder_level, active,
           stock_qty <= reorder_level AS low_stock
    FROM raw_materials ORDER BY active DESC, name""")

low = mats[mats["active"] & mats["low_stock"]]
if not low.empty:
    st.warning(f"Low stock: {', '.join(low['name'])}. Reorder soon.")

table = mats.assign(level=mats["low_stock"].map({True: "Low", False: "OK"})).drop(columns=["id", "low_stock"])
mat_id, mode = ui.master_detail(
    "mat", table, mats["id"], {}, empty="No materials yet. Add the first one.",
    column_config={
        "sku": "SKU", "name": "Material", "unit": "Unit",
        "stock_qty": st.column_config.NumberColumn("In stock", format="%.3f"),
        "reorder_level": st.column_config.NumberColumn("Reorder at", format="%.3f"),
        "active": st.column_config.CheckboxColumn("Active"), "level": "Level"})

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
            st.info("No task uses this material yet.")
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
