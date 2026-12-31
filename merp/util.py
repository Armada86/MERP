import os
import re
from datetime import date, datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

import pandas as pd

# The shop's time zone. "Today" (late tasks, label dates) and every time shown on screen use it, not the server's clock (which is UTC on most hosts).
SHOP_TZ = ZoneInfo(os.environ.get("SHOP_TIMEZONE") or "America/Toronto")


def today() -> date:
    """Today's date at the shop. Pass it to SQL as a parameter instead of using CURRENT_DATE (which is the database server's date)."""
    return datetime.now(SHOP_TZ).date()


def local(ts) -> pd.Timestamp | None:
    """A timestamp from the database in the shop's time zone (a value without a zone is taken as UTC); None for a missing value."""
    if ts is None or pd.isna(ts):
        return None
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(SHOP_TZ)


def task_code(task_id) -> str:
    """The serial number of a task, TK000123: automatic (it is the task's own number), the same wherever the task is shown and on its labels."""
    return f"TK{int(task_id):06d}"


def nn(value):
    """Normalise pandas missing values (None / NaN / NaT / pd.NA) to None."""
    return None if pd.isna(value) else value


# ---------------------------------------------------------------- sizes typed as a decimal or as a fraction (1/8, 1 1/2)
_SIZE_WORDS = re.compile(r"\s*(?:inches|inch|in|mm|\"|\u201d|\u2033)\s*$", re.I)
MAX_SIZE = 1_000_000


def parse_size(text) -> float | None:
    """A size typed in a box: '0.125', '.125', '1/8', '1 1/2' or '1-1/2' (a whole number and a fraction), with an optional unit word or inch mark after it
    (3/4", 48 in, 1220 mm). Empty gives None. ValueError, with a sentence for the person, for anything else, a zero denominator, or a negative number."""
    raw = "" if text is None else str(text).strip()
    if not raw:
        return None
    t = _SIZE_WORDS.sub("", raw).strip()
    if t.count(",") == 1 and "." not in t:
        t = t.replace(",", ".")                                   # 1,5 is 1.5
    wrong = ValueError(f"'{raw}' is not a size. Type a number such as 0.125, or a fraction such as 1/8 or 1 1/2.")
    if m := re.fullmatch(r"(\d+)[\s-]+(\d+)\s*/\s*(\d+)", t):
        whole, num, den = int(m[1]), int(m[2]), int(m[3])
    elif m := re.fullmatch(r"(\d+)\s*/\s*(\d+)", t):
        whole, num, den = 0, int(m[1]), int(m[2])
    elif re.fullmatch(r"\d+(?:\.\d*)?|\.\d+", t):
        whole, num, den = 0, 0, 1
        value = float(t)
        if value > MAX_SIZE:
            raise ValueError(f"'{raw}' is too large for a size.")
        return value
    else:
        raise wrong
    if den == 0:
        raise ValueError(f"'{raw}' has a zero under the line. Type a fraction such as 1/8.")
    value = float(whole + Fraction(num, den))
    if value > MAX_SIZE:
        raise ValueError(f"'{raw}' is too large for a size.")
    return value


def format_size(value, unit: str = "mm") -> str:
    """A stored size as it is shown in its box: in inches a whole number of 64ths is a fraction (0.125 -> '1/8', 1.5 -> '1 1/2'), anything else, and
    every size in millimeters, a plain number. Empty for a missing value."""
    value = nn(value)
    if value is None:
        return ""
    value = float(value)
    if unit == "in":
        sixty_fourths = round(value * 64)
        if sixty_fourths and abs(value - sixty_fourths / 64) < 0.0001:        # (the database keeps four decimals, so 5/64 comes back as 0.0781)
            f = Fraction(sixty_fourths, 64)
            whole, rest = divmod(f.numerator, f.denominator)
            if rest:
                return (f"{whole} " if whole else "") + f"{rest}/{f.denominator}"
            return str(whole)
    return f"{value:g}"
