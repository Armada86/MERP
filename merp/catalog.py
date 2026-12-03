"""Material levels and categories. Each level is normally made from the one before it:
raw material -> part -> sub-assembly -> assembly."""
import streamlit as st

LEVELS = {"raw": "Raw material", "part": "Part", "sub_assembly": "Sub-assembly", "assembly": "Assembly"}
RAW_CATEGORIES = ["Sheet"]
SUBSTRATES = ["Steel", "Aluminum honeycomb", "Bronze", "Brass", "Stainless steel"]


def describe(level: str, category, substrate) -> str:
    """One line such as 'Raw material · Sheet · Steel'."""
    parts = [LEVELS.get(level, level)]
    for p in (category, substrate):
        if isinstance(p, str) and p:
            parts.append(p)
    return " · ".join(parts)


def pick(key: str, level="raw", category=None, substrate=None):
    """Level / category / substrate selectors that depend on each other. Call them outside a form so they
    update as you choose. Returns (level, category, substrate, error_message_or_None)."""
    keys = list(LEVELS)
    lvl = st.selectbox("Type", keys, index=keys.index(level) if level in keys else 0, key=f"{key}_lvl",
                       format_func=LEVELS.get, help="Raw material comes in from suppliers. Parts are made from raw material, "
                       "sub-assemblies from parts, and assemblies from sub-assemblies.")
    cat = sub = None
    err = None
    if lvl == "raw":
        cat = st.selectbox("Category", RAW_CATEGORIES, key=f"{key}_cat",
                           index=RAW_CATEGORIES.index(category) if category in RAW_CATEGORIES else 0)
        if cat == "Sheet":
            sub = st.selectbox("Substrate", SUBSTRATES, key=f"{key}_sub",
                               index=SUBSTRATES.index(substrate) if substrate in SUBSTRATES else 0)
    return lvl, cat, sub, err
