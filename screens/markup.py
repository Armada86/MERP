"""Two helpers every piece of HTML needs: escaping text a person typed, and taking the tags out of a cell to get its plain text. screens/ui.py re-exports them
(ui.e is used on every page)."""
import re
from html import escape


def strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html or "").strip() or "item"


def e(value) -> str:
    """HTML-escape any user-entered text before placing it in markup."""
    return escape("" if value is None else str(value))
