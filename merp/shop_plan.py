"""The plan of the shop as data: its shapes (the saved plan, or the starting drawing's), which shapes are stations of which department (chosen in Setups >
Assignment), the names a task offers under Station, and the check of the shapes the editor sends back. The editor and the Overview plan are in screens/shop_layout_ui.py."""
import json
import math
from functools import lru_cache
from pathlib import Path

import pandas as pd

from merp import db

ASSETS = Path(__file__).parent.parent / "assets"


@lru_cache(maxsize=1)
def _files() -> tuple[str, str]:
    return (ASSETS / "shop_layout_bg.svg").read_text(), (ASSETS / "shop_layout_shapes.json").read_text()


def _base() -> tuple[str, dict]:
    """(the drawing's background as SVG, the starting shapes with their scale) from assets/. The files are read once; the shapes are parsed on every call, so nobody can change a shared copy."""
    bg, shapes = _files()
    return bg, json.loads(shapes)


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
