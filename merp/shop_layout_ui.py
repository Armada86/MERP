"""Shop layout (Setups > Shop layout): the plan of the fabrication shop as a diagram editor. Administrators move, resize, rename, add and delete the machines and
storage areas and save the plan. It is part of Setups, so only administrators reach it; a view for everybody comes with the material locations.
The drawing is assets/shop_layout_bg.svg (walls, doors, paving ...) with the shapes in assets/shop_layout_shapes.json as the starting point
(built from the old drawing MMF-SSL rev. A by tools/build_shop_layout.py); a saved plan is one row in the table shop_layout."""
import json
import math
from pathlib import Path

import streamlit as st

from merp import auth, db, ui
from merp.shop_editor import shop_editor

ASSETS = Path(__file__).parent.parent / "assets"
ss = st.session_state


@st.cache_data
def _base() -> tuple[str, dict]:
    return (ASSETS / "shop_layout_bg.svg").read_text(), json.loads((ASSETS / "shop_layout_shapes.json").read_text())


def _clean(raw) -> list[dict] | None:
    """The shapes the browser sends, checked: None when they are not a list of shapes."""
    if not isinstance(raw, list) or len(raw) > 500:
        return None
    out = []
    for i, s in enumerate(raw):
        try:
            nums = {k: float(s[k]) for k in ("x", "y", "w", "h")}
        except (KeyError, TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in nums.values()) or nums["w"] <= 0 or nums["h"] <= 0 or max(map(abs, nums.values())) > 1e5:
            return None
        item = {"id": str(s.get("id") or f"s{i}")[:20], **{k: round(v, 1) for k, v in nums.items()},
                "label": str(s.get("label") or "")[:120], "rot": bool(s.get("rot"))}
        if isinstance(s.get("box"), list) and len(s["box"]) == 4:
            try:
                item["box"] = [max(0.0, min(1.0, float(v))) for v in s["box"]]
            except (TypeError, ValueError):
                return None
        if isinstance(s.get("pts"), list):
            try:
                item["pts"] = [[round(float(a), 4), round(float(b), 4)] for a, b in s["pts"]][:64]
            except (TypeError, ValueError):
                return None
        out.append(item)
    return out


def shop_layout_area():
    user = auth.current_user()
    admin = user["role"] == "admin"
    st.caption(("Drag a shape to move it, drag a dot to resize it, double-click it to rename it. Press Save to keep the plan for everybody. "
                if admin else "Drag to move, scroll or pinch to zoom, double-click to fit the screen. Only an administrator can change the plan. ")
               + "The machines on this plan come from the old drawing (rev. A, 2025-07-31): their sizes and places are not up to date yet.")

    bg, base = _base()
    row = db.df("SELECT shapes, rev FROM shop_layout WHERE id = 1")
    shapes, rev = (row.iloc[0]["shapes"], int(row.iloc[0]["rev"])) if not row.empty else (base["shapes"], 0)

    value = shop_editor(bg=bg, view=base["view"], shapes=shapes, ft_per_pt=base["ft_per_pt"], editable=admin, rev=rev,
                    saved=ss.get("shop_saved_id"), key="shop_editor", default=None)
    if admin and isinstance(value, dict) and value.get("id") and value["id"] != ss.get("shop_saved_id"):
        clean = _clean(value.get("shapes"))
        if clean is None:
            st.error("The plan could not be saved: the shapes were not valid.")
        else:
            db.run("""INSERT INTO shop_layout (id, shapes, rev, updated_by) VALUES (1, CAST(:s AS jsonb), 1, :u)
                      ON CONFLICT (id) DO UPDATE SET shapes = EXCLUDED.shapes, rev = shop_layout.rev + 1, updated_at = now(), updated_by = EXCLUDED.updated_by""",
                   s=json.dumps(clean), u=user["id"])
            ss["shop_saved_id"] = value["id"]
            st.rerun()                                    # the editor gets the new revision

    if admin and rev:
        def _reset():
            db.run("DELETE FROM shop_layout WHERE id = 1")
            ss.pop("shop_saved_id", None)

        if st.button("Back to the original drawing", icon=":material/history:",
                     help="Throws the saved plan away and shows the machines of the old drawing again."):
            ui.confirm("Back to the original drawing?", "Every change that was saved to the plan is lost for everybody.", "Yes, go back", _reset, keep_label="Keep the plan")

