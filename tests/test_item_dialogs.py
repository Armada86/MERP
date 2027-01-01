"""The Read drawings dialog's "Done" screen (screens/item_dialogs.py): what it tells the person after Apply."""
from streamlit.testing.v1 import AppTest

SCRIPT = """
import streamlit as st
from screens import item_dialogs
item_dialogs._drawings_result("dw7", st.session_state["done"])
"""


def _run(done: dict) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=30)
    at.session_state["done"] = done
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


DONE = {"tree": {"assembly": 2, "subassembly": 4, "part": 12}, "set": 12, "added": 0, "routes": 12, "asm_routes": 6, "route_locked": 0, "same": 0, "skipped": 0,
        "notes": []}


def test_the_done_screen_says_what_was_built_and_offers_close():
    at = _run(DONE)
    text = at.success[0].value
    assert text.startswith("Done: the tree was built: 2 assemblies, 4 sub-assemblies, 12 parts")
    assert "material and thickness put on 12 parts" in text
    assert "a route (cutting, then rolling or press brake) set on 12 parts" in text
    assert text.endswith("Press Generate tasks to see the tasks.")
    assert [b.key for b in at.button] == ["dw7_close"]
    assert not at.warning


def test_the_done_screen_lists_the_parts_that_got_no_route_and_what_was_kept():
    at = _run({**DONE, "tree": {"assembly": 0, "subassembly": 0, "part": 0}, "routes": 0, "asm_routes": 0, "route_locked": 2, "same": 3, "added": 1,
               "notes": ["P006: no cutting rule fits A36 steel 1/8\""]})
    text = at.success[0].value
    assert "1 part in no assembly added" in text and "2 kept their route because pieces are already counted on it" in text and "3 already had them" in text
    assert "the tree was built" not in text
    assert "P006: no cutting rule fits" in at.warning[0].value
