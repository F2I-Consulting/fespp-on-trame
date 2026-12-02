"""A widget's state keys belong to its unit (fesviz/units): the unit writes
them, every other module may only read them. The app then knows a widget by
its signature alone, and unplugging a widget is removing its unit.

Writes are read from the source: `state.<key> = ...` (the state under any
name, `s.<key> = ...`), `state["<key>"] = ...`, `state[f"<family>{...}"] = ...`
for a per-view family, or its name held in a variable first (`name =
f"<family>{...}"`, then `state[name] = ...`), and `"<key>": ...` in a dict
literal (an initial value, a state.update)."""
import importlib
import inspect
import pathlib
import pkgutil
import re

import pytest

import fesviz
import fesviz.units
from fesviz.units.base import Unit

ROOT = pathlib.Path(fesviz.__file__).resolve().parent

#: {key: [module, ...]} — writes outside the owner, waiting for their unit;
#: this list may only shrink
KNOWN_ELSEWHERE = {
    # "Add to Well Log view" sends a wellbore to the log; a session restored gives its wells back
    "ui_welllog_wells": ["app/session_host.py", "units/view_doors.py"],
    # "Add to Well Log view": the well's other logs read stay out of the log
    "welllog_dropped__": ["units/view_doors.py"],
    # the pick line: the notifier's readout; a tree row's Unselect and a selection let go say "(no cell selected)"
    "ui_pick_info__": ["app/core/notifier.py", "units/rep_highlight.py", "units/selection_state.py"],
    # "a pick to centre on": the right-click and the double-click pick too; new data, a tree row's
    # Unselect and a selection let go drop it
    "ui_nav_has_pick__": ["units/load_reactions.py", "units/rep_highlight.py",
                          "units/selection_state.py", "units/view_menu.py"],
    # the Statistics view's session door gives a document's selection back under new uids
    "ui_compare_items": ["units/statistics_tree.py"],
    # "Stats", the tree's "Set as baseline", the widget's tab and a document show a kind's tab
    "ui_compare_tab": ["units/statistics_tree.py"],
    # the reader closes the Statistics view's note band
    "ui_compare_note": ["units/statistics_tree.py"],
    # the mouse's readout: the per-view wiring reads each sample of the pointer into it
    "ui_cursor_pos__": ["units/view_wiring/__init__.py"],
    # the samples lit on a log bring every log view's graph to their depth
    "welllog_focus__": ["units/values_highlights.py"],
    # a session restored lays each view's tree out again
    "ui_tree_layout__": ["app/session_host.py"],
    # a session restored, and a view whose camera another one copies, take its projection
    "ui_nav_parallel__": ["app/session_host.py", "app/views/view_manager.py"],
    # a Globe view made: the per-view wiring asks again which Earth imagery the machine can afford
    "ui_globe_texture": ["units/view_wiring/__init__.py"],
    "ui_globe_texture_note": ["units/view_wiring/__init__.py"],
    # a 3D view made takes the exaggeration a document set while no view was open
    "ui_scale_z__": ["units/view_wiring/__init__.py"],
    # the OSDU tab's Load and Disconnect (the explorer) say how a load or the server went
    "etp_connected": ["units/osdu_explorer/__init__.py"],
    "etp_connecting": ["units/osdu_explorer/__init__.py"],
    "etp_status": ["units/osdu_explorer/__init__.py"],
    # the store's dataspace names: read at the connection (engine/etp), emptied by the Disconnect
    "etp_dataspaces": ["engine/etp.py", "units/osdu_explorer/__init__.py"],
    # the red snackbar's text: what a read, a load's checks, the upload and sample doors and a session's
    # document or file could not do
    "load_error": ["app/session_host.py", "engine/io/sample_open.py", "engine/io/upload_endpoint.py",
                   "engine/sources/collector.py", "engine/vtk_log.py", "units/load_reactions.py",
                   "units/session_api.py"],
    # the session's selection: a render the reader cannot draw unticks its object; a session's
    # document names it (its payload, not the state)
    "selected_paths": ["app/session_host.py", "engine/session_query.py", "engine/vtk_log.py"],
    # the page's wait: a file read through the upload door and every load put it up and take it down;
    # the velocity model's card names it as the key that moved (not a write)
    "ui_loading": ["engine/io/upload_endpoint.py", "units/load_reactions.py", "units/time_depth/models.py"],
    # what the wait says: a file read through the upload door, a load
    "view_loading_message": ["engine/io/upload_endpoint.py", "units/load_reactions.py"],
    # a session restored gives each Stratigraphy view its rank and its marked unit back; a closed view's
    # mark goes with it
    "ui_strati_selected_by_view": ["app/session_host.py"],
    "ui_strati_titles": ["app/session_host.py", "units/panels.py"],
    # a session restored gives the Log ↔ Grid table its own logs and what its tree took out back
    "ui_reconcile_logs": ["app/session_host.py"],
    "ui_reconcile_dropped": ["app/session_host.py"],
}


def _units():
    """{Unit subclass: its module's file} of every unit module."""
    found = {}
    for info in pkgutil.iter_modules(fesviz.units.__path__):
        if info.name.startswith("_") or info.name == "base":
            continue
        module = importlib.import_module(f"fesviz.units.{info.name}")
        for _name, member in inspect.getmembers(module, inspect.isclass):
            if issubclass(member, Unit) and member is not Unit and member.__module__ == module.__name__:
                found[member] = pathlib.Path(module.__file__).resolve()
    return found


def _write_patterns(key):
    quoted = re.escape(key)
    if key.endswith("__"):
        return [re.compile(r"state\[\s*f[\"']" + quoted + r"\{[^\]]*\]\s*=(?!=)"),
                re.compile(r"\b(\w+)\s*=\s*f[\"']" + quoted + r"\{.*?\w\[\s*\1\s*\]\s*=(?!=)", re.S)]
    return [re.compile(r"\." + quoted + r"\s*=(?!=)"),
            re.compile(r"state\[\s*[\"']" + quoted + r"[\"']\s*\]\s*=(?!=)"),
            re.compile(r"[\"']" + quoted + r"[\"']\s*:")]


def _writers(key, owner_file):
    patterns = _write_patterns(key)
    out = []
    for path in ROOT.rglob("*.py"):
        if path.resolve() == owner_file:
            continue
        text = path.read_text(encoding="utf-8")
        if any(p.search(text) for p in patterns):
            out.append(path.relative_to(ROOT).as_posix())
    return sorted(out)


UNITS = _units()


def test_there_are_units():
    assert UNITS, "no unit found in fesviz/units"


@pytest.mark.parametrize("unit", list(UNITS), ids=lambda u: u.__name__)
def test_a_widgets_keys_are_written_by_its_unit_only(unit):
    over = {}
    for key in unit.owned_keys:
        others = [m for m in _writers(key, UNITS[unit]) if m not in KNOWN_ELSEWHERE.get(key, ())]
        if others:
            over[key] = others
    assert not over, (f"{unit.__name__}'s keys are written elsewhere — let the unit write them, or pass"
                      f" through an event: {over}")


def test_the_known_exceptions_only_shrink():
    """An exception that no longer writes leaves the list."""
    owners = {key: file for unit, file in UNITS.items() for key in unit.owned_keys}
    stale = {key: [m for m in modules if m not in _writers(key, owners.get(key))]
             for key, modules in KNOWN_ELSEWHERE.items()}
    assert not {k: v for k, v in stale.items() if v}, f"remove from KNOWN_ELSEWHERE: {stale}"
