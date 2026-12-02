"""Every tree card alike, whatever view holds it: one first width (card_dock.TREE_WIDTH), wide enough for the
dock to keep the buttons that dock it to an edge, and the log view's Well tree with the 3D view's Select menu and
Well tab."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VIEWS = ROOT / "fespp_on_trame" / "app" / "views"


def _tree_width():
    text = (VIEWS / "widgets" / "card_dock.py").read_text(encoding="utf-8")
    return int(re.search(r"(?m)^TREE_WIDTH = (\d+)$", text).group(1))


def test_the_tree_width_keeps_the_docks_edge_buttons():
    js = (ROOT / "widgets" / "dock" / "vue-components" / "src" / "components" / "FpDockHeader.js").read_text(
        encoding="utf-8")
    narrow = int(re.search(r"const NARROW = (\d+);", js).group(1))
    assert _tree_width() >= narrow


def test_every_view_opens_its_tree_cards_at_the_one_width():
    for name in ("tools_config.py", "welllog_panel.py", "compare_view_panel.py", "reconcile_panel.py"):
        text = (VIEWS / name).read_text(encoding="utf-8")
        assert "TREE_WIDTH" in text, name
        assert not re.search(r"card_spec\([^)]*width=3\d\d", text), name


def test_the_log_views_well_tree_is_the_3d_views():
    text = (VIEWS / "widgets" / "welllog_tree.py").read_text(encoding="utf-8")
    assert "bulk_select=False" not in text
    assert 'tree_families.tab_of("tree_well")' in text
