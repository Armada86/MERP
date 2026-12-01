import streamlit as st

from merp import db

st.title("🧱 Raw Materials")

mats = db.df("""
    SELECT id, sku, name, unit, stock_qty, reorder_level, active,
           stock_qty <= reorder_level AS low_stock
    FROM raw_materials ORDER BY active DESC, name""")

low = mats[mats["active"] & mats["low_stock"]]
if not low.empty:
    st.warning(f"{len(low)} material(s) at or below reorder level: " + ", ".join(low["name"]))

st.dataframe(mats.drop(columns="id"), hide_index=True, width="stretch")

c1, c2, c3 = st.columns(3)
with c1:
    st.subheader("Add material")
    with st.form("add_mat", clear_on_submit=True):
        sku = st.text_input("SKU / code")
        name = st.text_input("Name (e.g. Mild steel plate 10mm)")
        unit = st.text_input("Unit", "pcs", help="kg, m, sheet, pcs…")
        stock = st.number_input("Opening stock", min_value=0.0, step=1.0, format="%.3f")
        reorder = st.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f")
        if st.form_submit_button("Add", type="primary"):
            if not (sku.strip() and name.strip()):
                st.error("SKU and name are required.")
            elif sku.strip().lower() in mats["sku"].str.lower().tolist():
                st.error("SKU already exists.")
            else:
                db.run("INSERT INTO raw_materials (sku, name, unit, stock_qty, reorder_level) "
                       "VALUES (:s, :n, :u, :q, :r)",
                       s=sku.strip(), n=name.strip(), u=unit.strip() or "pcs", q=stock, r=reorder)
                st.rerun()

by_id = mats.set_index("id")
fmt = lambda i: f"{by_id.loc[i, 'sku']} – {by_id.loc[i, 'name']}"
with c2:
    st.subheader("Adjust stock")
    if mats.empty:
        st.caption("No materials yet.")
    else:
        with st.form("adjust"):
            sel = st.selectbox("Material", mats["id"], format_func=fmt)
            delta = st.number_input("Change (+ receive / − issue)", step=1.0, format="%.3f")
            if st.form_submit_button("Apply"):
                if delta == 0:
                    st.error("Enter a non-zero change.")
                else:
                    db.run("UPDATE raw_materials SET stock_qty = stock_qty + :d WHERE id = :i",
                           d=delta, i=int(sel))
                    st.rerun()
with c3:
    st.subheader("Edit material")
    if not mats.empty:
        sel = st.selectbox("Material", mats["id"], format_func=fmt, key="edit_sel")
        row = by_id.loc[sel]
        with st.form(f"edit_mat_{sel}"):
            name = st.text_input("Name", row["name"])
            unit = st.text_input("Unit", row["unit"])
            reorder = st.number_input("Reorder level", min_value=0.0, value=float(row["reorder_level"]),
                                      step=1.0, format="%.3f")
            active = st.checkbox("Active", bool(row["active"]))
            if st.form_submit_button("Save"):
                db.run("UPDATE raw_materials SET name=:n, unit=:u, reorder_level=:r, active=:a WHERE id=:i",
                       n=name.strip(), u=unit.strip() or "pcs", r=reorder, a=active, i=int(sel))
                st.rerun()
