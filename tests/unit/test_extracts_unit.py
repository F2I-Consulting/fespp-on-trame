"""The selection extracts (units/extracts) over a fake session: the tree's
and the session door's names are kept; no extract on the Earth, off the view
or without a highlighted cell, the reason said; "+" Keep extracts the
highlighted cells of the grid out of its block, Remove works from the extract
they were picked on, a point set's selection is kept as points; a failed
extract deletes its proxies and says why; a document's extracts come back
under new paths, named and hidden as saved; a session row's eye shows or
hides its extract, or toggles a formula's; the closed eye of a geometry puts
its extracts aside; the pencil names an extract; the × deletes an extract,
its grid back, or drops a formula from every view and the calculator."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.scene.selection import Selection
from fesviz.units import extracts as unit_module
from fesviz.units.extracts import Extracts
from tests.unit.test_colormap_unit import Journal, State
from tests.unit.test_view_doors_unit import Controller

GRID = "/data/_gridfolder_1/_grid_1"
POINTS = "/data/_pointsfolder_2/_points_2"
NTG = "derived://" + GRID + "#ntg"
# a node's own flats in the source, and in the block extracted of it
OWN = {GRID: [4, 5], POINTS: [6]}
BLOCK_FLATS = {GRID: [10, 11], POINTS: [12]}


class _Proxy:
    """A pipeline proxy or a display, its property sets noted."""

    def __init__(self, session, name, count=0):
        object.__setattr__(self, "session", session)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "count", count)

    def __setattr__(self, key, value):
        self.session.journal.note("set", self.name, key, value)

    def __repr__(self):
        return self.name

    def UpdatePipeline(self):
        self.session.journal.note("UpdatePipeline", self.name)

    def GetClientSideObject(self):
        return SimpleNamespace(GetOutputDataObject=lambda port: f"output of {self.name}")

    def GetDataInformation(self):
        return SimpleNamespace(GetNumberOfCells=lambda: self.count, GetNumberOfPoints=lambda: self.count + 100)


class _PvSimple:
    def __init__(self, session):
        self.session, self.failing = session, set()

    def _call(self, name, *args):
        if name in self.failing:
            raise RuntimeError(f"{name} refused")
        self.session.journal.note(name, *args)

    def ExtractBlock(self, **properties):
        self._call("ExtractBlock", sorted(properties.items()))
        return _Proxy(self.session, properties["registrationName"])

    def ExtractSelection(self, **properties):
        self._call("ExtractSelection", sorted((key, repr(value)) for key, value in properties.items()))
        return _Proxy(self.session, properties["registrationName"], self.session.count)

    def Show(self, proxy, view):
        self._call("Show", repr(proxy), view)
        return _Proxy(self.session, f"display of {proxy!r}")

    def Hide(self, proxy, view):
        self._call("Hide", repr(proxy), view)

    def Delete(self, proxy):
        self._call("Delete", repr(proxy))


def _session(monkeypatch, **values):
    """The extracts of a session whose 3D views are view_1 and view_2 (drawn
    in "pv view_1", "pv view_2"), globe_1 a Globe view, view_9 not drawn."""
    session = SimpleNamespace(journal=Journal(), count=3, displays={})
    journal = session.journal
    session.pvsimple = _PvSimple(session)
    monkeypatch.setattr(unit_module, "pvsimple", session.pvsimple)
    monkeypatch.setattr(unit_module, "servermanager", SimpleNamespace(
        _getPyProxy=lambda source: f"proxy of {source}",
        sources=SimpleNamespace(CompositeDataIDSelectionSource=lambda **properties: (
            journal.note("CompositeDataIDSelectionSource", sorted(properties.items())) or "id source"))))
    state = State(journal, **values)
    session.eyes = {"view_1": [NTG], "view_2": [GRID]}

    def noted(name):
        return lambda *args, **kwargs: journal.note(name, *args, *sorted(kwargs.items()))

    def add(view_id, key, kind, display, follows_style=False, close=None):
        session.displays[(view_id, key)] = close
        journal.note("display add", view_id, key, kind, repr(display), follows_style)
    session.selection = Selection()
    core = SimpleNamespace(
        state=state, controller=Controller(journal), tree=None, lifecycle=Lifecycle(), multi_view=lambda: None,
        ctx=SimpleNamespace(assembly_index=SimpleNamespace(
            flat_indices=lambda rep_path, subtree=False: list(OWN.get(rep_path, [])))),
        active_data_source=SimpleNamespace(get_display_source=lambda: "source"),
        eyes=SimpleNamespace(get=lambda view_id: list(session.eyes.get(view_id, [])), toggle=noted("eyes toggle"),
                             set=noted("eyes set")),
        displays=SimpleNamespace(add=add, remove=noted("display remove")),
        scheduler=SimpleNamespace(mark_dirty=noted("mark_dirty"), flush=noted("flush")),
        derived_store=SimpleNamespace(delete=noted("store delete"),
                                      publish=lambda state_: journal.note("store publish")),
        selection=session.selection)
    session.rows = SimpleNamespace(
        collection_flats=lambda output, rep_path: list(BLOCK_FLATS.get(rep_path, [])),
        extract_colour=lambda extract: journal.note("extract_colour", extract["id"]),
        extract_layout=noted("extract_layout"), publish_session_rows=noted("publish_session_rows"),
        row_of_rep=lambda rep_path: f"row of {rep_path}")
    session.held = {4: [1, 2, 3], 5: [7]}
    session.unit = Extracts(
        core, derived_fanout=noted("derived_fanout"), derived_forget=noted("derived_forget"),
        display_title=lambda path, fallback="": "Geogrid" if path == GRID else fallback,
        extract_cells=lambda extract: dict(session.held), globe_scene=lambda view_id: "globe" if view_id == "globe_1" else None,
        live_view_ids=lambda: ["view_1", "view_2"], nav_note=noted("nav_note"), push_array_label=noted("push_array_label"),
        pv_view_of=lambda view_id: None if view_id == "view_9" else f"pv {view_id}",
        refresh_calculator=noted("refresh_calculator"), refresh_values=noted("refresh_values"),
        rep_path_of=lambda row: GRID if row in (GRID, "row of " + GRID) else (POINTS if row == POINTS else None),
        session_rows=session.rows)
    session.call, session.state = core.controller, state
    return session


def _notes(session, *names):
    return [entry for entry in session.journal if entry[0] in names]


def _keep(session, view_id="view_1", cells=None, mode="keep", path=GRID):
    if cells is not None:
        session.selection.hold(view_id, cells)
    session.call.selection_extract({"path": path, "mode": mode}, view_id)
    return session.selection.extracts.get(view_id, [])


def test_the_tree_s_and_the_door_s_names(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == [
        "extracts_step_aside", "selection_extract", "session_restore_extracts", "session_row_eye",
        "session_row_remove", "session_row_rename", "session_view_extracts"]
    assert session.journal == [] and session.state.watched == []


def test_no_extract_on_the_earth_off_the_view_or_without_a_cell(monkeypatch):
    session = _session(monkeypatch)
    _keep(session, "globe_1", {4: [1]})
    _keep(session, "view_9", {4: [1]})
    _keep(session, "view_1", path="")
    _keep(session, "view_1", {9: [1]})
    assert session.journal == [
        ("nav_note", "globe_1", "No extract on the Earth: keep or remove cells in a 3D view"),
        ("nav_note", "view_9", "This grid is not drawn in this view"),
        ("nav_note", "view_1", "This grid is not drawn in this view"),
        ("nav_note", "view_1", "No cell of this grid is highlighted in this view")]
    assert _keep(session, "view_1", {4: [1]})[0]["id"] == "x1", "a refusal numbers nothing"


def test_keep_extracts_the_highlighted_cells_of_the_grid(monkeypatch):
    session = _session(monkeypatch, ui_rep_style__view_1="Wireframe", ui_scale_z__view_1=3.0)
    extract, = _keep(session, cells={4: [2, 1], 5: [3], 9: [5]})
    assert session.journal == [
        ("ExtractBlock", [("Input", "proxy of source"), ("registrationName", "selection_x1_block__view_1")]),
        ("set", "selection_x1_block__view_1", "Assembly", "Assembly"),
        ("set", "selection_x1_block__view_1", "Selectors", [GRID]), ("UpdatePipeline", "selection_x1_block__view_1"),
        ("CompositeDataIDSelectionSource", [("FieldType", "CELL"), ("IDs", [10, 0, 2, 10, 0, 1, 11, 0, 3]),
                                            ("InsideOut", 0)]),
        ("ExtractSelection", [("Input", "selection_x1_block__view_1"), ("Selection", "'id source'"),
                              ("registrationName", "'selection_x1__view_1'")]),
        ("UpdatePipeline", "selection_x1__view_1"), ("Show", "selection_x1__view_1", "pv view_1"),
        ("set", "display of selection_x1__view_1", "Representation", "Wireframe"),
        ("set", "display of selection_x1__view_1", "Scale", [1.0, 1.0, 3.0]),
        ("display add", "view_1", "extract:x1", "extract", "display of selection_x1__view_1", True),
        ("extract_colour", "x1"), ("extract_layout", "view_1", GRID, GRID), ("publish_session_rows", "view_1"),
        ("nav_note", "view_1", "Kept #1 · 3 cells")]
    assert (extract["path"], extract["row"], extract["mode"], extract["visible"], extract["title"]) == (
        "session://view_1/x1", "row of " + GRID, "keep", True, "Kept #1 · 3 cells")
    assert extract["info"] == ("Geogrid: the 3 highlighted cell(s) kept — made in this session, not in the file;"
                               " the grid comes back when this is hidden or deleted")
    assert session.call.session_view_extracts("view_1") == [{
        "path": "session://view_1/x1", "rep_path": GRID, "row": "row of " + GRID, "mode": "keep",
        "cells": [[0, [[1, 2]]], [1, [[3, 3]]]], "invert": False, "field": "CELL", "title": None, "visible": True}]
    assert session.selection.cells["view_1"] == {4: [2, 1], 5: [3], 9: [5]}, "the selection stays"


def test_remove_works_from_the_extract_the_cells_were_picked_on(monkeypatch):
    session = _session(monkeypatch)
    first, = _keep(session, cells={4: [1, 2, 3], 5: [7]})
    session.selection.hold("view_1", {4: [2]}, origin="x1")
    session.journal.clear()
    extracts = _keep(session, mode="remove")
    second = extracts[1]
    assert _notes(session, "CompositeDataIDSelectionSource") == [
        ("CompositeDataIDSelectionSource", [("FieldType", "CELL"), ("IDs", [10, 0, 1, 10, 0, 3, 11, 0, 7]),
                                            ("InsideOut", 0)])]
    assert second["title"] == "Removed #2 · 3 cells left (from #1)" and second["mode"] == "remove"
    assert second["info"].startswith("Geogrid: the 1 highlighted cell(s) taken out")
    assert first["visible"] is False and ("Hide", "selection_x1__view_1", "pv view_1") in session.journal
    # the extract's last cells taken out: nothing would be left
    session.held = {4: [2]}
    session.selection.hold("view_1", {4: [2]}, origin="x2")
    session.journal.clear()
    _keep(session, mode="remove")
    assert _notes(session, "nav_note") == [
        ("nav_note", "view_1", "The selection could not be extracted: nothing of the extract would be left")]


def test_a_point_set_s_selection_is_kept_as_points(monkeypatch):
    session = _session(monkeypatch)
    session.selection.hold("view_1", {6: [0, 5]}, points={6}, origin="x7")
    session.call.selection_extract({"path": POINTS, "mode": "remove"}, "view_1")
    extract, = session.selection.extracts["view_1"]
    assert _notes(session, "CompositeDataIDSelectionSource") == [
        ("CompositeDataIDSelectionSource", [("FieldType", "POINT"), ("IDs", [12, 0, 0, 12, 0, 5]), ("InsideOut", 1)])]
    assert extract["title"] == "Removed #1 · 103 points left"
    assert extract["info"].startswith(f"{POINTS.rsplit('/', 1)[-1]}: the 2 highlighted point(s) taken out")
    assert extract["spec"] == {"cells": [[0, [[0, 0], [5, 5]]]], "invert": True, "field": "POINT"}


def test_a_failed_extract_deletes_its_proxies_and_says_why(monkeypatch, capsys):
    session = _session(monkeypatch)
    BLOCK_FLATS[GRID] = [10]
    try:
        _keep(session, cells={4: [1]})
    finally:
        BLOCK_FLATS[GRID] = [10, 11]
    assert session.journal[-2:] == [
        ("Delete", "selection_x1_block__view_1"),
        ("nav_note", "view_1", "The selection could not be extracted:"
                               " the highlighted cells could not be matched to the grid's block")]
    session.journal.clear()
    session.pvsimple.failing.update({"Show", "Delete"})
    _keep(session)
    assert _notes(session, "nav_note") == [("nav_note", "view_1", "The selection could not be extracted: Show refused")]
    out = capsys.readouterr().out
    assert "[fespp] selection extract (view_1): Show refused" in out
    assert "[fespp] extract cleanup (view_1): Delete refused" in out and out.count("extract cleanup") == 2
    assert session.selection.extracts.get("view_1") is None
    session.pvsimple.failing.clear()
    assert _keep(session)[0]["id"] == "x3", "a failed extract keeps its number"


def test_a_document_s_extracts_come_back_under_new_paths(monkeypatch):
    session = _session(monkeypatch)
    _keep(session, cells={4: [1]})
    session.journal.clear()
    back = session.call.session_restore_extracts("view_1", [
        {"path": "session://view_1/x5", "row": "row of " + GRID, "mode": "keep", "cells": [[0, [[1, 3]]]],
         "title": "  My   block ", "visible": True},
        {"path": "session://view_1/x6", "rep_path": GRID, "mode": "remove", "cells": [[1, [[7, 7]]], [5, [[1, 1]]]],
         "invert": True, "visible": False},
        {"path": "session://view_1/x7", "rep_path": GRID, "cells": []}])
    assert back == {"session://view_1/x5": "session://view_1/x2", "session://view_1/x6": "session://view_1/x3"}
    assert _notes(session, "display remove", "Delete")[:3] == [
        ("display remove", "view_1", "extract:x1"), ("Delete", "selection_x1__view_1"),
        ("Delete", "selection_x1_block__view_1")]
    named, hidden = session.selection.extracts["view_1"]
    assert (named["title"], named.get("named"), hidden["visible"], hidden["title"]) == (
        "My block", True, False, "Removed #3 · 3 cells left")
    assert ("nav_note", "view_1", "Kept #2 · 3 cells") in session.journal, "the note says what was made"
    assert ("Hide", "selection_x3__view_1", "pv view_1") in session.journal
    saved = session.call.session_view_extracts("view_1")
    assert [(entry["title"], entry["invert"], entry["visible"]) for entry in saved] == [
        ("My block", False, True), (None, True, False)]


def test_a_session_row_s_eye_shows_or_hides_its_extract_or_a_formula(monkeypatch, capsys):
    session = _session(monkeypatch)
    extract, = _keep(session, cells={4: [1]})
    session.journal.clear()
    session.call.session_row_eye({"path": extract["path"]}, "view_1")
    session.call.session_row_eye({"path": extract["path"]}, "view_1")
    session.call.session_row_eye({"path": "session://view_1/x9"}, "view_1")
    assert session.journal == [
        ("Hide", "selection_x1__view_1", "pv view_1"), ("extract_layout", "view_1", GRID, GRID),
        ("publish_session_rows", "view_1"),
        ("Show", "selection_x1__view_1", "pv view_1"), ("extract_layout", "view_1", GRID, GRID),
        ("publish_session_rows", "view_1")]
    session.journal.clear()
    session.call.session_row_eye({"path": NTG}, 2)
    assert session.journal == [("eyes toggle", "2", NTG), ("publish_session_rows", "2"), ("refresh_values", "2"),
                               ("push_array_label", "2")]
    session.pvsimple.failing.add("Hide")
    session.call.session_row_eye({"path": extract["path"]}, "view_1")
    assert extract["visible"] is False and "[fespp] extract eye (view_1): Hide refused" in capsys.readouterr().out


def test_the_closed_eye_of_a_geometry_puts_its_extracts_aside(monkeypatch):
    session = _session(monkeypatch)
    _keep(session, cells={4: [1]})
    _keep(session, cells={4: [2]})
    session.selection.extracts["view_1"][0]["visible"] = False
    session.journal.clear()
    session.call.extracts_step_aside(GRID, "view_1")
    session.call.extracts_step_aside(GRID, "view_1")
    session.call.extracts_step_aside(POINTS, "view_1")
    assert session.journal == [("Hide", "selection_x2__view_1", "pv view_1"), ("extract_layout", "view_1", GRID, GRID),
                               ("publish_session_rows", "view_1")]


def test_the_pencil_names_an_extract(monkeypatch):
    session = _session(monkeypatch)
    extract, = _keep(session, cells={4: [1]})
    session.journal.clear()
    session.call.session_row_rename({"path": extract["path"], "title": "   "}, "view_1")
    session.call.session_row_rename({"path": extract["path"], "title": extract["title"]}, "view_1")
    session.call.session_row_rename({"path": "session://view_1/x9", "title": "Lost"}, "view_1")
    assert session.journal == [] and not extract.get("named")
    session.call.session_row_rename({"path": extract["path"], "name": "  Upper\n block " + "x" * 90}, "view_1")
    assert extract["title"] == ("Upper block " + "x" * 90)[:80] and extract["named"] is True
    assert session.journal == [("publish_session_rows", "view_1"), ("mark_dirty", "view_1"), ("flush",)]


def test_the_cross_deletes_an_extract_or_drops_a_formula(monkeypatch):
    session = _session(monkeypatch, ui_calc_panels=["calc_1", "calc_2"])
    extract, = _keep(session, cells={4: [1]})
    session.selection.hold("view_1", {4: [1]}, origin="x1")
    session.journal.clear()
    session.call.session_row_remove({"path": extract["path"]}, "view_1")
    assert session.journal == [
        ("display remove", "view_1", "extract:x1"), ("Hide", "selection_x1__view_1", "pv view_1"),
        ("Delete", "selection_x1__view_1"), ("Delete", "selection_x1_block__view_1"),
        ("extract_layout", "view_1", GRID, GRID), ("publish_session_rows", "view_1")]
    assert session.selection.extracts["view_1"] == [] and session.selection.origin.get("view_1") is None
    session.journal.clear()
    session.call.session_row_remove({"path": NTG}, "view_1")
    session.call.session_row_remove({"path": GRID}, "view_1")
    assert session.journal == [
        ("eyes set", "view_1", []), ("derived_forget", NTG), ("store delete", NTG), ("store publish",),
        ("refresh_calculator", "calc_1"), ("refresh_calculator", "calc_2"), ("derived_fanout", ("scrub_paths", [NTG]))]
    # the display's own close drops the extract without publishing
    _keep(session, cells={4: [1]})
    session.journal.clear()
    session.displays[("view_1", "extract:x2")]()
    assert session.journal == [("display remove", "view_1", "extract:x2"), ("Hide", "selection_x2__view_1", "pv view_1"),
                               ("Delete", "selection_x2__view_1"), ("Delete", "selection_x2_block__view_1")]
