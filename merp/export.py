"""Downloads of a table as CSV or Excel. Text that people type (job titles, names, notes) can start with = + - @ , which a spreadsheet would run as a
formula (CSV / formula injection); such text is written with a leading apostrophe so it is shown as text. Times are written in the shop's time zone."""
import io

import pandas as pd

from . import util

_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def _safe(v):
    return "'" + v if isinstance(v, str) and v.startswith(_DANGEROUS) else v


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """A copy that is safe to hand to a spreadsheet: no formulas from text, no time zone objects, plain numbers."""
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if isinstance(s.dtype, pd.DatetimeTZDtype):
            out[col] = s.dt.tz_convert(util.SHOP_TZ).dt.tz_localize(None)
        elif s.dtype == object or pd.api.types.is_string_dtype(s):
            out[col] = s.map(_safe)
    out.columns = [_safe(str(c)) for c in out.columns]
    return out


def csv_bytes(df: pd.DataFrame) -> bytes:
    """UTF-8 with a byte order mark, so Excel shows accents correctly when the file is opened by double click."""
    return clean(df).to_csv(index=False).encode("utf-8-sig")


def xlsx_bytes(df: pd.DataFrame, sheet: str = "Report") -> bytes:
    """A workbook with one sheet: bold header, frozen first row, columns as wide as their text."""
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    sheet = "".join(ch for ch in sheet if ch not in '[]:*?/\\')[:31] or "Report"
    data = clean(df)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        data.to_excel(writer, sheet_name=sheet, index=False)
        ws = writer.sheets[sheet]
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.freeze_panes = "A2"
        for i, col in enumerate(data.columns, 1):
            longest = max([len(str(col))] + [len(str(v)) for v in data[col].head(500) if v is not None and v == v])
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, longest + 2))
    return buf.getvalue()


def filename(name: str, ext: str) -> str:
    return f"merp-{name}-{util.today():%Y-%m-%d}.{ext}"
