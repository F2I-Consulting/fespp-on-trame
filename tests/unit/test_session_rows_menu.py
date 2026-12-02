"""A row the session made (an extract, a computed property) has no XML of its own: the data tree's menu does not
offer "Info" on it — the entry is marked `file`, and the widget's menu filter leaves a `file` entry off a session
row."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_info_is_an_entry_of_the_files_rows_only():
    text = (ROOT / "fespp_on_trame" / "app" / "views" / "widgets" / "data_tree.py").read_text(encoding="utf-8")
    assert '{"key": "xml", "label": "Info", "file": True}' in text


def test_the_widget_keeps_a_file_entry_off_a_session_row():
    vue = (ROOT / "widgets" / "tree" / "vue-components" / "src" / "DataExplorerTree.vue").read_text(encoding="utf-8")
    assert re.search(r"&&\s*\(!a\.file\s*\|\|\s*!node\.session\)", vue)
    built = (ROOT / "widgets" / "tree" / "trame_fespp_tree" / "module" / "serve" / "trame_fespp_tree.umd.js")
    assert "file" in built.read_text(encoding="utf-8") and ".session" in built.read_text(encoding="utf-8")
