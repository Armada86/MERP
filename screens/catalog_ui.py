"""The dropdowns of a material's level, category and substrate, and the screen that lists, adds, renames and deletes them. The rules are in merp/catalog.py."""
import streamlit as st

from merp import catalog, db, live
from merp.queries import materials as queries
from screens import ui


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


def _done(message: str, ok: bool = True) -> None:
    st.session_state["lists_flash"] = (ok, message)


def _name_dialog(title: str, label: str, start: str, save, note: str = "") -> None:
    """One box for a name. `save(name)` does it and returns the sentence to show; a ValueError is shown in the window."""
    @st.dialog(title)
    def _dialog():
        if note:
            st.caption(note)
        with st.form("lists_name", border=False):
            name = st.text_input(label, start, max_chars=catalog.NAME_MAX, key=f"lists_name_{title}")
            if st.form_submit_button("Save", type="primary"):
                try:
                    message = save(name)
                except ValueError as ex:
                    st.error(str(ex))
                else:
                    _done(message)
                    live.release()
                    st.rerun()
    ui.show_dialog(_dialog)


def _add(kind: str, parent_id: int | None = None, parent: str = "") -> None:
    def save(name):
        catalog.add_entry(kind, name, parent_id)
        return f"Added the {kind} {' '.join(name.split())}."
    _name_dialog(f"Add {kind}" + (f" under {parent}" if parent else ""), f"{kind.title()} name", "", save)


def _rename(kind: str, entry_id: int, old: str) -> None:
    def save(name):
        catalog.rename_entry(kind, entry_id, name)
        return f"Saved the {kind} {' '.join(name.split())}."
    note = "Materials stay filed under it."
    if kind == "substrate":
        note += " Drawings are matched to materials by this name."
    _name_dialog(f"Rename {kind} {old}", "New name", old, save, note)


def _delete(kind: str, entry_id: int, name: str, under: list[str], last_level: bool) -> None:
    """Ask, then delete; or say why it cannot be."""
    used = catalog.used_by(kind, entry_id)
    why = ""
    if used:
        listed = "".join(f"\n- {ui.e(m)}" for m in used[:15]) + (f"\n- and {len(used) - 15} more" if len(used) > 15 else "")
        why = (f"**{ui.e(name)}** is in use, so it stays. Open each of these materials and choose another {kind}, then delete it:\n{listed}")
    elif last_level:
        why = "There has to be at least one level."
    if why:
        @st.dialog(f"Cannot delete {kind} {name}")
        def _blocked():
            st.markdown(why)
            if st.button("OK", type="primary", width="stretch"):
                live.release()
                st.rerun()
        ui.show_dialog(_blocked)
        return

    def act():
        try:
            catalog.delete_entry(kind, entry_id)
        except ValueError as ex:
            _done(str(ex), ok=False)
        else:
            _done(f"Deleted the {kind} {name}.")
    also = f" This also deletes what is under it: {', '.join(under)}." if under else ""
    ui.confirm(f"Delete {kind} {name}?", f"No material uses it.{also}", "Delete", act, keep_label="Keep it")


def _line(kind: str, row, depth: int, child: str | None = None, under: list[str] | None = None, last_level: bool = False) -> None:
    """One entry: its name and how many materials use it, then add-under-it, rename and delete."""
    entry_id, name = int(row.id), row.name
    used = f"{int(row.used)} material{'s' if row.used != 1 else ''}" if row.used else "not used"
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"lst_row_{kind}_{entry_id}"):
        st.markdown(f'<div class="cat-line cat-{kind}" style="padding-left:{depth * 1.1}rem"><span class="cat-name">{ui.e(name)}</span> '
                    f'<span class="cat-used">{used}</span></div>', unsafe_allow_html=True, width="stretch")
        if child and st.button(child.title(), icon=":material/add:", key=f"lst_add_{kind}_{entry_id}", help=f"Add a {child} under {name}"):
            _add(child, entry_id, name)
        if st.button("", icon=":material/edit:", key=f"lst_ren_{kind}_{entry_id}", help=f"Rename {name}"):
            _rename(kind, entry_id, name)
        if st.button("", icon=":material/delete:", key=f"lst_del_{kind}_{entry_id}", help=f"Delete {name}"):
            _delete(kind, entry_id, name, under or [], last_level)


def lists_screen() -> None:
    """Everything that exists, level by level, with add, rename and delete on each line."""
    st.subheader("Levels, categories and substrates")
    st.caption("A level holds categories and a category holds substrates. Use + to add under a line, the pencil to rename it and the bin to delete it. "
               "An entry that a material uses cannot be deleted.")
    flash = st.session_state.pop("lists_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    levels, categories, substrates = queries.material_levels(), queries.material_categories(), queries.material_substrates()
    for level in levels.itertuples():
        cats = categories[categories["parent_id"] == level.id]
        with st.container(border=True):
            below = [f"{c.name}" for c in cats.itertuples()] + substrates[substrates["parent_id"].isin(cats["id"])]["name"].tolist()
            _line("level", level, 0, child="category", under=below, last_level=len(levels) <= 1)
            for category in cats.itertuples():
                subs = substrates[substrates["parent_id"] == category.id]
                _line("category", category, 1, child="substrate", under=subs["name"].tolist())
                for substrate in subs.itertuples():
                    _line("substrate", substrate, 2)
    if st.button("Add level", icon=":material/add:", key="lst_add_level"):
        _add("level")
