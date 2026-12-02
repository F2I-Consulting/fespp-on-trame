"""A formula seen in 3D (units/formulas) over a fake session: what the eye
pass, the session's rows, the Values view and the close of a view call keep
their names; a formula is computed once on its grid, its array attached to
the blocks by its ASCII name, on its cells or on its points; what cannot be
computed or drawn says why under the view; the formulas no live view's eye
shows any more are forgotten, a closing view counted out; new data forgets
them all."""
from types import SimpleNamespace

import numpy as np
import pytest

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine import derived_props
from fesviz.engine import property_values
from fesviz.units.formulas import Formulas

GRID = "/data/_gridfolder_1/_grid_1"
PORO2 = derived_props.path_for(GRID, "Poro²")
NTG = derived_props.path_for(GRID, "ntg_x")


class _Dataset:
    """A block of the grid: its cells and points counted."""

    def __init__(self, cells, points):
        self.cells, self.points = cells, points

    def GetNumberOfCells(self):
        return self.cells

    def GetNumberOfPoints(self):
        return self.points


def _session(monkeypatch, values=None, blocks=((3, 8),), live=("view_1", "view_2"), error=""):
    """The formulas of a session whose grid GRID has `blocks` ((cells,
    points) each) and whose formulas read `values`; `live`: the 3D views
    open."""
    told = []
    reads = []

    def values_for(state, tree, source_registry, path, rep_path):
        reads.append((path, rep_path))
        return values

    monkeypatch.setattr(property_values, "values_for", values_for)
    monkeypatch.setattr(property_values, "last_error", lambda: error)
    monkeypatch.setattr(per_view_state, "is_live", lambda view_id: view_id in live)
    eyes = {}
    registered = []
    derived = SimpleNamespace(put=lambda *args: told.append(("put",) + args[:2] + (list(args[2]), args[3])),
                              drop=lambda *args: told.append(("drop",) + args))
    core = SimpleNamespace(
        state=SimpleNamespace(change=lambda *keys: registered.append(keys)),
        controller=SimpleNamespace(set=lambda name: registered.append(name)), tree=None, lifecycle=Lifecycle(),
        multi_view=lambda: None, source_registry="sources",
        ctx=SimpleNamespace(blockscope_scenes={"view_1": object(), "view_2": object(), "view_3": object()}),
        active_data_source=SimpleNamespace(derived=derived),
        eyes=SimpleNamespace(get=lambda view_id: list(eyes.get(view_id, ()))))
    unit = Formulas(core, blocks_for_rep=lambda rep_path: [(_Dataset(*block), 7) for block in blocks]
                    if rep_path == GRID else [],
                    nav_note=lambda view_id, text: told.append(("note", view_id, text)))
    return SimpleNamespace(unit=unit, core=core, told=told, reads=reads, eyes=eyes, registered=registered)


def test_the_unit_follows_new_data_only(monkeypatch):
    session = _session(monkeypatch)
    assert session.registered == []
    assert session.core.lifecycle.subscribers("new_data") == ["_new_data_formulas"]
    assert [event for event in ("view_closed", "session_rows", "view_cuts", "active_moved")
            if session.core.lifecycle.subscribers(event)] == []
    for name in ("derived_array_name", "derived_forget", "derived_gc", "derived_resolved", "live_view_ids"):
        assert callable(getattr(session.unit, name))


def test_a_formula_is_named_with_its_sign(monkeypatch):
    session = _session(monkeypatch)
    assert session.unit.derived_array_name(PORO2) == "ƒ Poro²"
    assert session.unit.derived_array_name(f"{derived_props.PREFIX}{GRID}#") == "ƒ derived"


def test_a_formula_is_computed_once_and_attached_to_its_cells(monkeypatch):
    session = _session(monkeypatch, values=[0.1, 0.2, 0.3])
    assert session.unit.derived_resolved("view_1", PORO2) == ("CELLS", "derived__Poro")
    assert session.unit.derived_resolved("view_2", PORO2, just_opened=True) == ("CELLS", "derived__Poro")
    assert session.reads == [(PORO2, GRID)], "computed once"
    assert session.told == [("put", "derived__Poro", GRID, [0.1, 0.2, 0.3], "CELLS"),
                            ("note", "view_2", "ƒ Poro² colors its grid (computed in this session)")]
    values, association, name = session.unit.derived_values[PORO2]
    assert isinstance(values, np.ndarray) and (association, name) == ("CELLS", "derived__Poro")


def test_a_formula_on_the_points_colours_the_points(monkeypatch):
    session = _session(monkeypatch, values=[[1, 2], [3, 4]], blocks=((3, 2), (0, 2)))
    assert session.unit.derived_resolved("view_1", NTG) == ("POINTS", "derived__ntg_x")
    assert session.told == [("put", "derived__ntg_x", GRID, [1.0, 2.0, 3.0, 4.0], "POINTS")]


@pytest.mark.parametrize("values, blocks, error, says", [
    (None, ((3, 8),), "no values read", "ƒ Poro² cannot be computed now: no values read"),
    ([1.0, 2.0, 3.0], (), "", "ƒ Poro² cannot be computed now"),
    ([1.0] * 5, ((3, 8),), "", "ƒ Poro²: 5 values for 3 cells — not drawn"),
])
def test_what_cannot_be_drawn_says_why(monkeypatch, values, blocks, error, says):
    session = _session(monkeypatch, values=values, blocks=blocks, error=error)
    assert session.unit.derived_resolved("view_1", PORO2, just_opened=True) is None
    assert session.told == [("note", "view_1", says)]
    assert session.unit.derived_values == {}


def test_a_path_that_names_no_grid_is_not_computed(monkeypatch):
    session = _session(monkeypatch, values=[1.0])
    assert session.unit.derived_resolved("view_1", "/data/_grid_1/poro") is None
    assert session.reads == [] and session.told == []


def test_what_no_live_view_shows_is_forgotten(monkeypatch):
    session = _session(monkeypatch, values=[1.0, 2.0, 3.0], live=("view_1", "view_2"))
    for path in (PORO2, NTG):
        session.unit.derived_resolved("view_1", path)
    session.told.clear()
    session.eyes.update({"view_1": [PORO2, GRID], "view_3": [NTG]})
    assert session.unit.live_view_ids() == ["view_1", "view_2"]
    session.unit.derived_gc()
    assert session.told == [("drop", "derived__ntg_x", GRID)], "view_3 is not live"
    session.unit.derived_gc(closing="view_1")
    assert session.told[1:] == [("drop", "derived__Poro", GRID)]
    assert session.unit.derived_values == {}
    session.unit.derived_forget(PORO2)
    assert len(session.told) == 2, "a formula forgotten twice drops its array once"


def test_new_data_forgets_every_formula(monkeypatch):
    session = _session(monkeypatch, values=[1.0, 2.0, 3.0])
    for path in (PORO2, NTG):
        session.unit.derived_resolved("view_1", path)
    session.told.clear()
    session.core.lifecycle.emit("new_data")
    assert session.told == [("drop", "derived__Poro", GRID), ("drop", "derived__ntg_x", GRID)]
    session.unit.derived_resolved("view_1", PORO2)
    assert len(session.reads) == 3, "computed again on the new cells"
