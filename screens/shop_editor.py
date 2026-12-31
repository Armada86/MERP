"""Streamlit wrapper of the shop layout editor (components/shop_editor, plain HTML and JavaScript, no build step).
It lives in a module of its own because Streamlit can only declare a component from an importable module, not from a page script."""
from pathlib import Path

import streamlit.components.v1 as components

_component = components.declare_component("merp_shop_editor", path=str(Path(__file__).parent.parent / "components" / "shop_editor"))


def shop_editor(**kwargs):
    """Draws the plan. Returns None, or after a Save {"id": ..., "shapes": [...]} (the same value again on later runs: use the id)."""
    return _component(**kwargs)
