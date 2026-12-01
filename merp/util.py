import pandas as pd


def nn(value):
    """Normalise pandas missing values (None / NaN / NaT / pd.NA) to None."""
    return None if pd.isna(value) else value
