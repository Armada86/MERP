"""The dropdowns of a material's level, category and substrate (with the buttons that add to the lists). The lists themselves and the SQL pieces are merp/catalog.py."""
import streamlit as st

from merp import db


def _options(sql: str, **p):
    d = db.df(sql, **p)
    return list(zip(d["id"].astype(int), d["name"]))


def pick(key: str, type_id=None, category_id=None, substrate_id=None):
    """Level / category / substrate selectors that depend on each other. Call them outside a form so they
    update as you choose. Returns (type_id, category_id, substrate_id); a level with no options gives None."""
    types = _options("SELECT id, name FROM material_types ORDER BY position, name")
    tids = [i for i, _ in types]
    names = dict(types)
    t = st.selectbox("Level", tids, index=tids.index(type_id) if type_id in tids else 0, key=f"{key}_t",
                     format_func=names.get, help="Raw material comes in from suppliers. Parts are made from raw material, "
                     "sub-assemblies from parts, and assemblies from sub-assemblies.")
    c = s = None
    cats = _options("SELECT id, name FROM material_categories WHERE type_id = :t ORDER BY id", t=int(t))
    if cats:
        cids = [i for i, _ in cats]
        cn = dict(cats)
        c = st.selectbox("Category", cids, index=cids.index(category_id) if category_id in cids else 0,
                         key=f"{key}_c_{t}", format_func=cn.get)
        subs = _options("SELECT id, name FROM material_substrates WHERE category_id = :c ORDER BY id", c=int(c))
        if subs:
            sids = [i for i, _ in subs]
            sn = dict(subs)
            s = st.selectbox("Substrate", sids, index=sids.index(substrate_id) if substrate_id in sids else 0,
                             key=f"{key}_s_{c}", format_func=sn.get)
    return int(t), None if c is None else int(c), None if s is None else int(s)


def manage(key: str, fragment_rerun: bool = True) -> None:
    """Advanced: add a level, a category under a level, or a substrate under a category (folded away, on a material's own page)."""
    with st.expander("Advanced: add a level, category or substrate"):
        manage_form(key, fragment_rerun)


def manage_form(key: str, fragment_rerun: bool = True) -> None:
    """The fields that add to the three lists (the Materials list opens them in their own window, beside Add material)."""
    if st.session_state.get(f"{key}_added"):
        st.success(st.session_state.pop(f"{key}_added"))
    kind = st.radio("Add a new", ["Level", "Category", "Substrate"], horizontal=True, key=f"{key}_kind")
    parent = None
    if kind == "Category":
        opts = _options("SELECT id, name FROM material_types ORDER BY position, name")
        label = "Under level"
    elif kind == "Substrate":
        d = db.df("SELECT c.id, t.name || ' · ' || c.name AS name FROM material_categories c "
                  "JOIN material_types t ON t.id = c.type_id ORDER BY t.position, c.name")
        opts = list(zip(d["id"].astype(int), d["name"]))
        label = "Under category"
    else:
        opts, label = [], ""
    if kind != "Level":
        if not opts:
            st.info("Add a level first." if kind == "Category" else "Add a category first.")
            return
        nm = dict(opts)
        parent = st.selectbox(label, list(nm), format_func=nm.get, key=f"{key}_parent_{kind}")
    name = st.text_input(f"New {kind.lower()} name", key=f"{key}_name_{kind}")
    if st.button(f"Add {kind.lower()}", key=f"{key}_add"):
        name = name.strip()
        if not name:
            st.error("Enter a name.")
            return
        try:
            if kind == "Level":
                db.run("INSERT INTO material_types (name, position) VALUES (:n, "
                       "(SELECT COALESCE(MAX(position), 0) + 1 FROM material_types))", n=name)
            elif kind == "Category":
                db.run("INSERT INTO material_categories (type_id, name) VALUES (:p, :n)", p=int(parent), n=name)
            else:
                db.run("INSERT INTO material_substrates (category_id, name) VALUES (:p, :n)", p=int(parent), n=name)
        except Exception:
            st.error(f"That {kind.lower()} already exists here.")
            return
        st.session_state.pop(f"{key}_name_{kind}", None)
        st.session_state[f"{key}_added"] = f"Added the {kind.lower()} {name}."
        st.rerun(scope="fragment" if fragment_rerun else "app")
