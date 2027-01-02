"""The shape of the code: the logic (merp/) never draws, and the drawing (screens/) and the pages (views/) are the only places that use Streamlit's widgets.
These tests read the source files, so they fail the day somebody imports the wrong way, long before a page breaks."""
import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent

# Modules of merp/ that are plain logic and must work without Streamlit (the others read the signed-in person, the secrets, the cache or the page refresh from it).
PURE = ["backup", "barcode", "boards", "catalog", "drawing_files", "drawings", "export", "generate", "health", "item_counts", "items", "label_book", "labels", "lots", "people",
        "search", "services", "shop_plan", "skid", "steps", "stock", "util"]


def _imports(path: Path) -> set[str]:
    out = set()
    for n in ast.walk(ast.parse(path.read_text())):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module.split(".")[0])
            if n.module == "merp":
                out |= {f"merp.{a.name}" for a in n.names}
    return out


def test_the_logic_never_imports_the_screens():
    bad = {p.name: sorted(i for i in _imports(p) if i == "screens") for p in (ROOT / "merp").glob("*.py")}
    assert {k: v for k, v in bad.items() if v} == {}


def test_the_plain_logic_modules_do_not_import_streamlit():
    existing = {p.stem for p in (ROOT / "merp").glob("*.py")}
    assert set(PURE) <= existing, f"not in merp/: {sorted(set(PURE) - existing)}"
    bad = {m: "streamlit" for m in PURE if "streamlit" in _imports(ROOT / "merp" / f"{m}.py")}
    assert bad == {}


def test_every_module_of_merp_is_either_listed_as_plain_logic_or_known_to_use_streamlit():
    """A new file in merp/ must be listed in PURE, or be one of the few that read the session, the secrets or the cache from Streamlit."""
    uses_streamlit = {"audit", "auth", "db", "live", "notifications", "permissions"}
    modules = {p.stem for p in (ROOT / "merp").glob("*.py")} - {"__init__"}
    assert modules - set(PURE) - uses_streamlit == set()


def test_the_pages_are_not_imported_by_anything_else():
    for folder in ("merp", "screens"):
        for p in (ROOT / folder).glob("*.py"):
            assert "views" not in _imports(p), p


def test_the_queries_package_is_plain_logic_too():
    files = list((ROOT / "merp" / "queries").glob("*.py"))
    assert len(files) >= 8
    for p in files:
        bad = _imports(p) & {"streamlit", "screens", "views"}
        assert not bad, (p.name, bad)
