"""Receive material: the dialog that records a delivery and makes its barcode label, the lot label printed again, and the lots of a material."""
import streamlit as st
import streamlit.components.v1 as components

from merp import auth, catalog, db, labels, live, services, util
from screens import ui


def _label(lot_id: int, size: str, copies: int, key: str) -> None:
    """Show the label of a lot (with its Print button)."""
    lot = services.lot_info(lot_id)
    if lot is None:
        return
    dims = catalog.dims(lot)
    by = db.scalar("SELECT e.full_name FROM material_lots l JOIN employees e ON e.id = l.received_by WHERE l.id = :i", i=lot_id)
    f = {"material": lot["material"], "dims": dims or "", "qty": f"{float(lot['qty_received']):g} {lot['unit']}", "supplier": lot["supplier"] or "",
         "reference": lot["reference"] or "", "note": lot["note"] or "", "received_by": by or "",
         "date": util.local(lot["received_at"]).strftime("%Y-%m-%d")}
    html, height = labels.lot_label_html(lot["code"], f, size, copies)
    components.html(html, height=height)


def show_label(lot_id: int, size: str, copies: int) -> None:
    """The label of a lot, with its Print button (used by the Labels tab)."""
    _label(lot_id, size, copies, "book")


def open_receive(material_id: int | None = None) -> None:
    for k in [k for k in st.session_state if str(k).startswith("rcv_")]:
        del st.session_state[k]
    if material_id is not None:
        st.session_state["rcv_material"] = int(material_id)
    ui.show_dialog(_receive_dialog)


@st.dialog("Receive material", width="large")
def _receive_dialog() -> None:
    ss, user = st.session_state, auth.current_user()
    mats = db.df("SELECT id, name, unit, thickness, length, width, size_unit FROM raw_materials WHERE active ORDER BY name")
    made = ss.get("rcv_made")
    left, right = st.columns([1, 1], gap="large")
    with left:
        if mats.empty:
            st.info("There are no materials yet. An administrator adds them in Setups.")
            return
        label = {int(r.id): f"{r.name} ({r.unit})" + (f" · {catalog.dims(r._asdict())}" if catalog.dims(r._asdict()) else "") for r in mats.itertuples()}
        mid = st.selectbox("Material", list(label), format_func=label.get, key="rcv_material", index=None, placeholder="Search the materials",
                           disabled=made is not None)
        unit = mats.set_index("id").loc[mid, "unit"] if mid is not None else ""
        qty = st.number_input(f"Quantity received{f' ({unit})' if unit else ''}", min_value=0.0, step=1.0, format="%.3f", key="rcv_qty",
                              help="The whole delivery: a crate of 100 sheets is 100. One label is made for the delivery.", disabled=made is not None)
        a, b = st.columns(2)
        supplier = a.text_input("Supplier", key="rcv_supplier", max_chars=80, disabled=made is not None)
        ref = b.text_input("Delivery note or PO", key="rcv_ref", max_chars=80, disabled=made is not None)
        note = st.text_input("Notes (printed on the label)", key="rcv_note", max_chars=120, disabled=made is not None,
                             help="Anything the label should say: for example the heat number or the job it is for.")
        a, b = st.columns([2, 1])
        size = a.selectbox("Label size", list(labels.SIZES), key="label_size", help="Set the same paper size in the print window.")
        copies = b.number_input("Copies", 1, 20, 1, key="rcv_copies")
        if made is None:
            if st.button("Receive and make the label", type="primary", icon=":material/qr_code_2:", width="stretch", key="rcv_go",
                         disabled=mid is None or qty <= 0):
                try:
                    ss["rcv_made"] = services.receive_lot(int(mid), float(qty), supplier, ref, note, user["id"])["id"]
                    live.hold(600)          # the label is shown in this dialog: a background refresh must not close it
                    st.rerun(scope="fragment")
                except ValueError as ex:
                    st.error(str(ex))
        else:
            if st.button("Receive another delivery", icon=":material/add:", width="stretch", key="rcv_again"):
                for k in [k for k in ss if str(k).startswith("rcv_") and k not in ("rcv_material",)]:
                    del ss[k]
                st.rerun(scope="fragment")
    with right:
        if made is None:
            st.caption("The label shows here when you press Receive. The delivery goes into stock at the same time.")
        else:
            lot = services.lot_info(made)
            st.success(f"Received: lot {lot['code']}, {float(lot['qty_received']):g} {lot['unit']} of {lot['material']}. Press Print below the label.")
            _label(made, size, int(copies), "rcv")


def open_label(lot_id: int) -> None:
    for k in [k for k in st.session_state if str(k).startswith("lotlbl_")]:
        del st.session_state[k]
    ui.show_dialog(_label_dialog, int(lot_id))


@st.dialog("Print lot label", width="large")
def _label_dialog(lot_id: int) -> None:
    lot = services.lot_info(lot_id)
    if lot is None:
        st.error("This lot no longer exists.")
        return
    a, b = st.columns([2, 1])
    size = a.selectbox("Label size", list(labels.SIZES), key="label_size", help="Set the same paper size in the print window.")
    copies = b.number_input("Copies", 1, 20, 1, key="lotlbl_copies")
    _label(lot_id, size, int(copies), "again")


def lots_tab(material_id: int, user: dict) -> None:
    """The Lots tab of a material: what was received, how much is left of each, the unlabelled stock, and the label of any lot again."""
    mat = db.df("SELECT name, unit, stock_qty FROM raw_materials WHERE id = :m", m=material_id).iloc[0]
    lots = services.lots_for_material(material_id)
    free = services.unlabelled_stock(material_id)
    c1, c2 = st.columns([3, 1], vertical_alignment="center")
    c1.caption("Every delivery has its own barcode label. A task takes material from a lot when its label is scanned.")
    c2.button("Receive material", key=f"rcv_open_{material_id}", icon=":material/add:", type="primary", width="stretch",
              on_click=open_receive, args=(material_id,))
    if lots.empty:
        ui.empty_state("No lots yet", "Press Receive material when a delivery arrives. It gets a barcode label.")
    else:
        import pandas as pd
        st.dataframe(pd.DataFrame({
            "Lot": lots["code"], "Received": lots["received_at"].map(lambda t: util.local(t).strftime("%Y-%m-%d")),
            "Quantity received": lots["qty_received"].astype(float), "Left": lots["qty_left"].astype(float),
            "Supplier": lots["supplier"].fillna(""), "Reference": lots["reference"].fillna(""), "Notes": lots["note"].fillna(""),
            "Received by": lots["received_by"].fillna(""),
            "Kind": lots["relabel"].map({True: "Labelled existing stock", False: "Delivery"})}),
            hide_index=True, width="stretch",
            column_config={"Quantity received": st.column_config.NumberColumn(format="%g"), "Left": st.column_config.NumberColumn(format="%g")})
        if (lots["qty_left"].astype(float) < 0).any():
            st.warning("A lot shows below zero: more was taken from it than it held. Check the count and fix it with an adjustment.")
        pick = st.selectbox("Print a lot's label again", lots["id"].tolist(), index=None, key=f"lot_again_{material_id}",
                            format_func=lambda i: lots.set_index("id").loc[i, "code"] + f" · {float(lots.set_index('id').loc[i, 'qty_received']):g} {mat['unit']}",
                            placeholder="Choose a lot")
        if pick is not None:
            st.button("Open the label", key=f"lot_lbl_{material_id}", icon=":material/print:", on_click=open_label, args=(int(pick),))
    if free < -1e-9:
        st.warning(f"The lots hold {-free:g} {mat['unit']} more than the material's stock. Someone adjusted the stock after the delivery was received: check the count.")
    elif free > 1e-9:
        st.info(f"{free:g} {mat['unit']} of this material is not in a lot (counted before lots, or adjusted by hand). Give it a label so it can be scanned:")
        with st.form(f"relabel_{material_id}"):
            q = st.number_input(f"Quantity to label ({mat['unit']})", min_value=0.0, max_value=float(free), value=float(free), step=1.0, format="%.3f")
            note = st.text_input("Notes (printed on the label)", max_chars=120)
            if st.form_submit_button("Make a lot and its label", type="primary", icon=":material/qr_code_2:"):
                try:
                    lot = services.receive_lot(material_id, float(q), note=note, by=user["id"], from_stock=True)
                    live.release()
                    st.session_state["_open_lot_label"] = lot["id"]
                    st.rerun()
                except ValueError as ex:
                    st.error(str(ex))
    if lot_id := st.session_state.pop("_open_lot_label", None):
        open_label(int(lot_id))
