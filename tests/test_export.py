import io

import pandas as pd
import pytest
from openpyxl import load_workbook

from merp import export


def frame():
    return pd.DataFrame({"Title": ["=HYPERLINK(\"http://evil\",\"x\")", "+1+1", "-2", "@SUM(A1)", "Fine title", "  =not at the start"],
                         "Hours": [1.5, 2.0, 0.25, 3.0, 4.0, 5.0]})


def test_text_that_would_run_as_a_formula_is_written_as_text():
    out = export.clean(frame())
    assert out["Title"].tolist() == ["'=HYPERLINK(\"http://evil\",\"x\")", "'+1+1", "'-2", "'@SUM(A1)", "Fine title", "  =not at the start"]
    assert out["Hours"].tolist() == [1.5, 2.0, 0.25, 3.0, 4.0, 5.0]               # numbers are left alone (a negative number stays a number)
    assert frame()["Title"][0].startswith("=")                                     # the original is not changed


def test_a_negative_number_is_not_turned_into_text():
    out = export.clean(pd.DataFrame({"Over / under": [-1.5, 2.0]}))
    assert out["Over / under"].tolist() == [-1.5, 2.0]


def test_column_names_are_cleaned_too():
    assert list(export.clean(pd.DataFrame({"=cmd": [1]})).columns) == ["'=cmd"]


def test_csv_has_a_byte_order_mark_so_excel_shows_accents_and_quotes_properly():
    raw = export.csv_bytes(pd.DataFrame({"Name": ["Zoë, \"Z\" Ñandú"], "Hours": [1.25]}))
    assert raw.startswith(b"\xef\xbb\xbf")
    back = pd.read_csv(io.BytesIO(raw))
    assert back["Name"][0] == "Zoë, \"Z\" Ñandú" and back["Hours"][0] == 1.25


def test_the_excel_file_opens_has_a_bold_frozen_header_and_no_formulas():
    wb = load_workbook(io.BytesIO(export.xlsx_bytes(frame(), "Man-hours: per job / all [x]")))
    ws = wb.active
    assert ws.title == "Man-hours per job  all x"                                    # characters Excel does not allow in a sheet name are dropped
    assert [c.value for c in ws[1]] == ["Title", "Hours"] and ws["A1"].font.bold and ws.freeze_panes == "A2"
    assert ws["A2"].value == "'=HYPERLINK(\"http://evil\",\"x\")" and ws["A2"].data_type == "s"
    assert ws["B2"].value == 1.5
    assert all(c.data_type != "f" for row in ws.iter_rows() for c in row)


def test_times_come_out_in_toronto_time_without_a_time_zone_object():
    ts = pd.Series(pd.to_datetime(["2026-07-01 03:00:00+00:00"])).dt.tz_convert("UTC")      # 23:00 the evening before in Toronto (UTC-4)
    wb = load_workbook(io.BytesIO(export.xlsx_bytes(pd.DataFrame({"When": ts}))))
    assert str(wb.active["A2"].value) == "2026-06-30 23:00:00"


def test_an_empty_table_still_exports():
    empty = pd.DataFrame({"A": pd.Series(dtype=object), "B": pd.Series(dtype=float)})
    assert load_workbook(io.BytesIO(export.xlsx_bytes(empty))).active["A1"].value == "A"
    assert export.csv_bytes(empty).decode("utf-8-sig").strip() == "A,B"


def test_file_names_carry_the_date():
    assert export.filename("man-hours-per-job", "xlsx").startswith("merp-man-hours-per-job-20") and export.filename("x", "csv").endswith(".csv")


@pytest.mark.parametrize("bad", ["=1", "+1", "-1", "@a", "\tx", "\rx"])
def test_every_formula_starter_is_neutralised(bad):
    assert export.clean(pd.DataFrame({"t": [bad]}))["t"][0] == "'" + bad
