"""The plan of the shop (Setups > Stations, formerly Shop layout) as a diagram editor. Administrators move, resize, rename, add and delete the machines and
storage areas and save the plan. It is part of Setups, so only administrators reach it; a view for everybody comes with the material locations.
The drawing is assets/shop_layout_bg.svg (walls, doors, paving ...) with the shapes in assets/shop_layout_shapes.json as the starting point
(built from the old drawing MMF-SSL rev. A by tools/build_shop_layout.py); a saved plan is one row in the table shop_layout."""
import json
import math
from pathlib import Path

import pandas as pd
import streamlit as st

from merp import audit, auth, db, ui, util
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
                "label": str(s.get("label") or "")[:120].upper(), "rot": bool(s.get("rot"))}               # the plan draws every name in capitals: store it that way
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

    depts = db.df("SELECT id, name FROM departments ORDER BY active DESC, name")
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
            audit.record("shop_layout.save", "shop_layout", 1, {"shapes": len(clean)})
            ss["shop_saved_id"] = value["id"]
            st.rerun()                                    # the editor gets the new revision

    linked = stations_table(shapes, base, {int(r.id): r.name for r in depts.itertuples()}, station_departments())
    with st.expander(f"Stations linked to a department ({len(linked)})", icon=":material/pin_drop:", key="shop-stations"):
        if linked.empty:
            st.caption("No shape is linked to a department yet. A department gets its stations in Setups > Assignment.")
        else:
            st.caption("These are the names a task offers under Station. To find one in the plan, select a shape and compare its From left / From top; to rename it, "
                       "double-click it, or change its Name in the panel and press Save. The department of a station is chosen in Setups > Assignment.")
            st.dataframe(linked, hide_index=True, width="stretch")

    if admin and rev:
        def _reset():
            db.run("DELETE FROM shop_layout WHERE id = 1")
            audit.record("shop_layout.reset", "shop_layout", 1)
            ss.pop("shop_saved_id", None)

        if st.button("Back to the original drawing", icon=":material/history:",
                     help="Throws the saved plan away and shows the machines of the old drawing again."):
            ui.confirm("Back to the original drawing?", "Every change that was saved to the plan is lost for everybody.", "Yes, go back", _reset, keep_label="Keep the plan")



# ---------------------------------------------------------------------------------------- the Overview
# What a department shows when it has several states, most urgent first: a task nobody has started that is past its due date (blinking red), a started task
# past its due date (blinking orange), a task in progress on schedule (green), blocked, paused, and last tasks not started and within schedule (teal; a task
# with no due date is within schedule). The colours and names are ui.PLAN_STATES, the same code as the bars on the Overview.
_ORDER = ["overdue", "late", "in_progress", "blocked", "paused", "pending"]


def _name(label) -> str:
    """A shape's name as the plan draws it: one line, in capitals (the editor shows every name in capitals, whatever case it was typed in)."""
    return " ".join(str(label or "").split()).upper()


def _where(s: dict, base: dict) -> str:
    """The numbers the editor shows for a selected shape (From left, From top, in feet), to tell two shapes with the same name apart."""
    f, o = base["ft_per_pt"], base["view"]
    return f"{round((s['x'] - o[0]) * f, 1):g} ft from left, {round((s['y'] - o[1]) * f, 1):g} ft from top"


def plan_shapes(fresh: bool = True) -> list[dict]:
    """The shapes of the plan as saved (or the starting drawing's when nothing was saved). A shape has no department of its own: see station_departments.
    fresh=False may be a few seconds old (the short read cache), which is fine to draw a list."""
    row = (db.df_fresh if fresh else db.df)("SELECT shapes FROM shop_layout WHERE id = 1")
    return list(row.iloc[0]["shapes"]) if not row.empty else list(_base()[1]["shapes"])


def station_departments(fresh: bool = False) -> dict[str, list[int]]:
    """{shape id: [department ids]} of the shapes that are stations of a department (chosen in Setups > Assignment); a station can belong to several departments.
    A shape that is no longer in the plan is left out."""
    rows = (db.df_fresh if fresh else db.df)("SELECT station_id, department_id FROM station_departments ORDER BY station_id, department_id")
    ids = {str(x["id"]) for x in plan_shapes(fresh)}
    out: dict[str, list[int]] = {}
    for r in rows.itertuples():
        if r.station_id in ids:
            out.setdefault(r.station_id, []).append(int(r.department_id))
    return out


def _numbered(shapes: list[dict]) -> dict:
    """{shape id: name} for these shapes: the label drawn in the plan, in capitals; two shapes with the same name are told apart by where they are (the numbers
    the editor shows when you select the shape). The names a task offers under Station."""
    base = _base()[1]
    names = [_name(s.get("label")) or f"STATION {i}" for i, s in enumerate(shapes, 1)]
    return {s["id"]: (n if names.count(n) == 1 else f"{n} ({_where(s, base)})") for s, n in zip(shapes, names)}


def stations(dept_id) -> dict:
    """{shape id: name} of the shapes of the plan that are stations of this department (chosen in Setups > Assignment). Several
    stations make the choice on a task useful."""
    if dept_id is None:
        return {}
    mine = {s for s, ds in station_departments().items() if int(dept_id) in ds}
    return _numbered([x for x in plan_shapes(False) if x["id"] in mine])


def all_stations() -> dict[str, str]:
    """{shape id: name} of every shape that is a station of at least one department (the Station board offers these), in name order."""
    mine = set(station_departments())
    named = _numbered([x for x in plan_shapes(False) if x["id"] in mine])
    return dict(sorted(named.items(), key=lambda kv: kv[1]))


def addable_shapes(dept_id) -> dict:
    """{shape id: name} of the shapes of the plan that are not a station of this department yet (what Assignment offers under Add stations): every one of them,
    also a shape that is a station of another department, which is then named "... · also in Welding"."""
    links = station_departments(fresh=True)
    names = {int(r.id): r.name for r in db.df("SELECT id, name FROM departments").itertuples()}
    shapes = [x for x in plan_shapes() if int(dept_id) not in links.get(x["id"], [])]
    out = _numbered(shapes)
    for sid in out:
        others = [names[d] for d in links.get(sid, []) if d in names]
        if others:
            out[sid] += " · also in " + ", ".join(others)
    return out


def stations_table(shapes: list[dict], base: dict, depts: dict, links: dict) -> pd.DataFrame:
    """Every shape that is a station of a department, one row for each department it belongs to: where to find it in the editor (From left / From top are the
    numbers of its panel)."""
    rows = [{"Department": depts.get(d, "(a department that no longer exists)"), "Name": _name(s.get("label")) or "(no name)",
             "From left (ft)": round((s["x"] - base["view"][0]) * base["ft_per_pt"], 1), "From top (ft)": round((s["y"] - base["view"][1]) * base["ft_per_pt"], 1),
             "Width (ft)": round(s["w"] * base["ft_per_pt"], 1), "Height (ft)": round(s["h"] * base["ft_per_pt"], 1)}
            for s in shapes if s["id"] in links for d in links[s["id"]]]
    return pd.DataFrame(rows, columns=["Department", "Name", "From left (ft)", "From top (ft)", "Width (ft)", "Height (ft)"]).sort_values(["Department", "Name"], kind="stable")


def overview_plan() -> None:
    """The plan, read only, with every shape that has a department coloured by that department's open tasks. Tap a shape for its tasks."""
    bg, base = _base()
    row = db.df("SELECT shapes, rev FROM shop_layout WHERE id = 1")
    shapes, rev = (row.iloc[0]["shapes"], int(row.iloc[0]["rev"])) if not row.empty else (base["shapes"], 0)
    tasks = db.df("""
        SELECT t.department_id, t.station_id, d.name AS department, t.status, j.job_number, t.name AS task,
               COALESCE(t.due_date < :today, false) AS late, t.due_date,
               COALESCE((SELECT string_agg(e.full_name, ', ' ORDER BY e.full_name)
                         FROM task_assignments a JOIN employees e ON e.id = a.employee_id WHERE a.task_id = t.id), '') AS people
        FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN departments d ON d.id = t.department_id
        WHERE t.status <> 'completed' AND j.status <> 'cancelled'
        ORDER BY j.job_number, t.sequence""", today=util.today())
    states = {}
    links = station_departments()
    for s in shapes:
        ds = links.get(s["id"], [])
        mine = tasks[tasks["department_id"].isin(ds)] if ds else tasks.iloc[0:0]
        # a task with a station lights only that station; one without (or whose station was removed from its department) lights every shape of the department
        known = {d: {x["id"] for x in shapes if d in links.get(x["id"], [])} for d in ds}
        mine = mine[[pd.isna(r.station_id) or r.station_id == s["id"] or r.station_id not in known[int(r.department_id)] for r in mine.itertuples()]] if not mine.empty else mine
        if mine.empty:
            continue
        late = mine["late"].astype(bool)
        has = {"overdue": (late & (mine["status"] == "pending")).any(), "late": (late & (mine["status"] != "pending")).any()}
        top = next(x for x in _ORDER if has.get(x, (mine["status"] == x).any() if x not in has else False))
        states[s["id"]] = {"state": top, "dept": ", ".join(dict.fromkeys(mine["department"])),
                           "tasks": [{"t": f"{r.job_number or 'Job'} · {r.task} · {ui.STATUS_LABEL.get(r.status, r.status)}"
                                           + (f" · {_name(s.get('label'))}" if r.station_id == s["id"] else ""),
                                      "who": r.people or "Nobody assigned",
                                      "due": "No due date" if pd.isna(r.due_date) else f"{r.due_date:%b %d, %Y}", "late": bool(r.late)}
                                     for r in mine.head(12).itertuples()]
                                    + ([{"t": f"and {len(mine) - 12} more"}] if len(mine) > 12 else [])}
    shop_editor(bg=bg, view=base["view"], shapes=shapes, ft_per_pt=base["ft_per_pt"], editable=False, mode="view", rev=rev,
                states=states, legend=[{"key": k, "label": label, "color": c} for k, label, c in ui.PLAN_STATES], key="shop_overview", default=None)
