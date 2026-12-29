import os
from datetime import date, datetime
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
