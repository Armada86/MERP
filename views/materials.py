import streamlit as st

from merp import db, ui

st.title("Materials")
st.caption("Stock levels. Finishing a task takes the materials it used out of stock. Select a material to edit it.")

mats = db.df("""
    SELECT id, sku, name, unit, stock_qty, reorder_level, active,
           stock_qty <= reorder_level AS low_stock
    FROM raw_materials ORDER BY active DESC, name""")

low = mats[mats["active"] & mats["low_stock"]]
if not low.empty:
    st.warning(f"Low stock: {', '.join(low['name'])}. Reorder soon.")

table = mats.assign(level=mats["low_stock"].map({True: "Low", False: "OK"})).drop(columns=["id", "low_stock"])
mat_id, mode = ui.master_detail(
    "mat", table, mats["id"], {"add": "Add material"}, empty="No materials yet. Add the first one.",
    column_config={
        "sku": "SKU", "name": "Material", "unit": "Unit",
        "stock_qty": st.column_config.NumberColumn("In stock", format="%.3f"),
        "reorder_level": st.column_config.NumberColumn("Reorder at", format="%.3f"),
        "active": st.column_config.CheckboxColumn("Active"), "level": "Level"})

if mode == "add":
    ui.detail_header("mat", "New material")
    with st.form("add_mat", clear_on_submit=True):
        a, b = st.columns(2)
        sku = a.text_input("SKU")
        name = b.text_input("Name", placeholder="Mild steel plate 10 mm")
        unit = a.text_input("Unit", "pcs", help="For example kg, m, sheet or pcs.")
        stock = b.number_input("Opening stock", min_value=0.0, step=1.0, format="%.3f")
        reorder = a.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f",
                                 help="You get a low-stock warning at or below this amount.")
        if st.form_submit_button("Add material", type="primary"):
            if not (sku.strip() and name.strip()):
                st.error("Enter a SKU and a name.")
            elif sku.strip().lower() in mats["sku"].str.lower().tolist():
                st.error("That SKU already exists.")
            else:
                new_id = db.scalar(
                    "INSERT INTO raw_materials (sku, name, unit, stock_qty, reorder_level) "
                    "VALUES (:s, :n, :u, :q, :r) RETURNING id",
                    s=sku.strip(), n=name.strip(), u=unit.strip() or "pcs", q=stock, r=reorder)
                ui.open_item("mat", new_id)
                st.rerun()

elif mat_id is not None:
    row = mats.set_index("id").loc[mat_id]
    ui.detail_header("mat", f"{row['name']}", f"{row['sku']} · {float(row['stock_qty']):g} {row['unit']} in stock")
    tab_used, tab_adj, tab_edit = st.tabs(["Used by tasks", "Adjust stock", "Edit"])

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

    with tab_edit:
        with st.form(f"edit_mat_{mat_id}"):
            a, b = st.columns(2)
            name = a.text_input("Name", row["name"])
            unit = b.text_input("Unit", row["unit"])
            reorder = a.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                     step=1.0, format="%.3f")
            active = b.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, i=int(mat_id))
                st.rerun()
