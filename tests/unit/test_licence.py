"""The application's licence said the same everywhere: LICENSE (the AGPL v3 text), NOTICE, setup.cfg, the
About dialog (its licence and its source link) and each widget's metadata; widgets/dock keeps Kitware's MIT."""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPDX = "AGPL-3.0-or-later"


def _about_constants():
    """LICENCE and SOURCE_URL of app/views/about.py, read without importing trame."""
    tree = ast.parse((ROOT / "fespp_on_trame" / "app" / "views" / "about.py").read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("LICENCE", "SOURCE_URL"):
                found[node.targets[0].id] = ast.literal_eval(node.value)
    return found


def test_license_file_is_the_agpl_v3_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    head = text.lstrip().splitlines()[:2]
    assert head[0].strip() == "GNU AFFERO GENERAL PUBLIC LICENSE"
    assert head[1].strip() == "Version 3, 19 November 2007"
    assert "END OF TERMS AND CONDITIONS" in text


def test_notice_names_the_licence_and_the_source():
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert f"SPDX-License-Identifier: {SPDX}" in notice
    assert "GNU Affero General Public License" in notice
    assert _about_constants()["SOURCE_URL"] in notice
    assert "Apache License" not in notice


def test_about_dialog_says_the_licence_and_links_the_source():
    about = _about_constants()
    assert SPDX in about["LICENCE"]
    assert about["SOURCE_URL"].startswith("https://github.com/F2I-Consulting/")
    source = (ROOT / "fespp_on_trame" / "app" / "views" / "about.py").read_text(encoding="utf-8")
    assert "Apache License 2.0" not in source


def test_setup_cfg_declares_the_agpl():
    cfg = (ROOT / "setup.cfg").read_text(encoding="utf-8")
    assert re.search(rf"(?m)^license = {re.escape(SPDX)}$", cfg)
    assert "GNU Affero General Public License v3 or later (AGPLv3+)" in cfg
    assert "Proprietary" not in cfg


def test_every_widget_declares_the_agpl_but_the_dock():
    wrong = []
    for d in sorted(p for p in (ROOT / "widgets").iterdir() if p.is_dir() and p.name != "_shared"):
        py, pj = d / "pyproject.toml", d / "vue-components" / "package.json"
        if d.name == "dock":
            assert (d / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
            continue
        if py.is_file() and not re.search(rf'(?m)^license = "{re.escape(SPDX)}"', py.read_text(encoding="utf-8")):
            wrong.append(str(py.relative_to(ROOT)))
        if pj.is_file() and json.loads(pj.read_text(encoding="utf-8")).get("license") != SPDX:
            wrong.append(str(pj.relative_to(ROOT)))
    assert not wrong, f"a widget without the licence {SPDX}: {wrong}"
