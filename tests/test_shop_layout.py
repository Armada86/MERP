"""The stations of the shop plan: names as the plan draws them, duplicates told apart, and the list on the Shop layout page."""
import json

import pytest

from merp import db, shop_layout_ui as sl
from tests import factories as f
from tests.test_pages import signed_in

pytestmark = pytest.mark.usefixtures("clean")
BASE = sl._base()[1]


def _save(shapes):
    """Saves the plan (a shape's "dept", if given, is the station's department: stored in station_departments, as Setups > Assignment does)."""
    db.run("INSERT INTO shop_layout (id, shapes, rev) VALUES (1, CAST(:s AS jsonb), 1) ON CONFLICT (id) DO UPDATE SET shapes = EXCLUDED.shapes",
           s=json.dumps([{k: v for k, v in x.items() if k != "dept"} for x in shapes]))
    db.run("DELETE FROM station_departments")
    for x in shapes:
        if x.get("dept"):
            db.run("INSERT INTO station_departments (station_id, department_id) VALUES (:s, :d)", s=x["id"], d=int(x["dept"]))


def _shape(i, label, dept, x=100.0, y=50.0):
    return {"id": f"s{i}", "x": x, "y": y, "w": 60.0, "h": 36.0, "label": label, "rot": False, **({"dept": dept} if dept else {})}


def test_a_station_is_offered_with_the_name_the_plan_draws_in_capitals():
    fitting, paint = f.department("Fitting"), f.department("Paint")
    _save([_shape(1, "fITTING", fitting), _shape(2, "Welding /  fitting 2", fitting), _shape(3, "PAINT BOOTH", paint), _shape(4, "STOCK", None)])
    assert list(sl.stations(fitting).values()) == ["FITTING", "WELDING / FITTING 2"]            # one line, capitals, only this department's shapes
    assert list(sl.stations(paint).values()) == ["PAINT BOOTH"]
    assert sl.stations(None) == {}


def test_two_stations_with_the_same_name_are_told_apart_by_where_they_are():
    d = f.department("Fitting")
    o = BASE["view"]
    _save([_shape(1, "FITTING", d, o[0] + 10 / BASE["ft_per_pt"], o[1] + 20 / BASE["ft_per_pt"]), _shape(2, "fitting", d, o[0] + 30 / BASE["ft_per_pt"], o[1] + 5 / BASE["ft_per_pt"]),
           _shape(3, "", d)])
    names = sl.stations(d)
    assert names["s1"] == "FITTING (10 ft from left, 20 ft from top)" and names["s2"] == "FITTING (30 ft from left, 5 ft from top)"
    assert names["s3"] == "STATION 3"                                                          # no name: numbered by its place in the department's list


def test_saving_the_plan_stores_the_names_in_capitals():
    clean = sl._clean([_shape(1, "fITTING", None), _shape(2, "Welding cell", None)])
    assert [s["label"] for s in clean] == ["FITTING", "WELDING CELL"]


def test_a_shape_saved_by_the_editor_has_no_department_of_its_own():
    clean = sl._clean([{**_shape(1, "Laser", None), "dept": 7}])
    assert "dept" not in clean[0]


def test_the_stations_table_lists_every_shape_linked_to_a_department_with_its_place():
    fitting = f.department("Fitting")
    o = BASE["view"]
    shapes = [_shape(1, "fITTING", None, o[0] + 10 / BASE["ft_per_pt"], o[1] + 20 / BASE["ft_per_pt"]), _shape(2, "STOCK", None), _shape(3, "", None)]
    t = sl.stations_table(shapes, BASE, {fitting: "Fitting"}, {"s1": [fitting], "s3": [99999]})
    assert t.to_dict("records") == [
        {"Department": "(a department that no longer exists)", "Name": "(no name)", "From left (ft)": round((100 - o[0]) * BASE["ft_per_pt"], 1),
         "From top (ft)": round((50 - o[1]) * BASE["ft_per_pt"], 1), "Width (ft)": round(60 * BASE["ft_per_pt"], 1), "Height (ft)": round(36 * BASE["ft_per_pt"], 1)},
        {"Department": "Fitting", "Name": "FITTING", "From left (ft)": 10.0, "From top (ft)": 20.0, "Width (ft)": round(60 * BASE["ft_per_pt"], 1),
         "Height (ft)": round(36 * BASE["ft_per_pt"], 1)}]
    assert sl.stations_table([], BASE, {}, {}).empty


def test_the_shop_layout_page_opens_and_lists_the_stations():
    fitting = f.department("Fitting")
    admin = f.employee("boss", "admin", dept=None, shop_floor=False)
    _save([_shape(1, "fITTING", fitting)])
    at = signed_in("views/setups.py", admin)
    at.session_state["setups_area"] = "Stations"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Stations linked to a department (1)" in e.label for e in at.expander)
    assert any(d.value.iloc[0]["Name"] == "FITTING" for d in at.dataframe)
