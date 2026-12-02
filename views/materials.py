import streamlit as st

from merp import db

st.title("Raw materials")
st.caption("Stock levels. Finishing a task takes its materials out of stock.")

mats = db.df("""
    SELECT id, sku, name, unit, stock_qty, reorder_level, active,
           stock_qty <= reorder_level AS low_stock
    FROM raw_materials ORDER BY active DESC, name""")

low = mats[mats["active"] & mats["low_stock"]]
if not low.empty:
    st.warning(f"Low stock: {', '.join(low['name'])}. Reorder soon.")

table = mats.assign(level=mats["low_stock"].map({True: "Low", False: "OK"})).drop(columns=["id", "low_stock"])
st.dataframe(table, hide_index=True, width="stretch", column_config={
    "sku": "SKU", "name": "Material", "unit": "Unit", "stock_qty": st.column_config.NumberColumn("In stock", format="%.3f"),
    "reorder_level": st.column_config.NumberColumn("Reorder at", format="%.3f"),
    "active": st.column_config.CheckboxColumn("Active"), "level": "Level"})

tab_add, tab_adj, tab_edit = st.tabs(["Add material", "Adjust stock", "Edit material"])
with tab_add:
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
                db.run("INSERT INTO raw_materials (sku, name, unit, stock_qty, reorder_level) "
                       "VALUES (:s, :n, :u, :q, :r)",
                       s=sku.strip(), n=name.strip(), u=unit.strip() or "pcs", q=stock, r=reorder)
                st.rerun()

by_id = mats.set_index("id")
fmt = lambda i: f"{by_id.loc[i, 'sku']} – {by_id.loc[i, 'name']}"
with tab_adj:
    if mats.empty:
        st.caption("Add a material first.")
    else:
        with st.form("adjust"):
            sel = st.selectbox("Material", mats["id"], format_func=fmt)
            delta = st.number_input("Change (positive to receive, negative to issue)", step=1.0, format="%.3f")
            if st.form_submit_button("Update stock", type="primary"):
                if delta == 0:
                    st.error("Enter an amount other than zero.")
                else:
                    db.run("UPDATE raw_materials SET stock_qty = stock_qty + :d WHERE id = :i",
                           d=delta, i=int(sel))
                    st.rerun()
with tab_edit:
    if not mats.empty:
        sel = st.selectbox("Material", mats["id"], format_func=fmt, key="edit_sel")
        row = by_id.loc[sel]
        with st.form(f"edit_mat_{sel}"):
            name = st.text_input("Name", row["name"])
            unit = st.text_input("Unit", row["unit"])
            reorder = st.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                      step=1.0, format="%.3f")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save changes", type="primary"):
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, i=int(sel))
                st.rerun()
