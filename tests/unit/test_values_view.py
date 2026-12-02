"""The Values view's server side (units/values) over a fake session: what the
widget calls and the state it follows keep their names, a node not read is
offered to be read and its page keeps the Hide NaN asked, a read asked from
the view pages its node once it is read; and the table's rules that need no
session (the filter's default column, a part's grid cells, the log view's
depth)."""
from types import SimpleNamespace

import numpy as np

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import blocks as bl
from fesviz.engine.tree import Tree
from fesviz.units import values as vu
from tests.unit.fake_assembly import FakeDataAssembly


class _Controller:
    """A trame controller as a unit uses it: `set(name)` binds a function,
    read back as an attribute."""

    def set(self, name):
        def bind(fn):
            setattr(self, name, fn)
            return fn
        return bind


class _State(SimpleNamespace):
    """A trame state: names read and written at once; `change` keeps who
    watches which keys, in order."""

    def change(self, *keys):
        def bind(fn):
            self.watchers.append((keys, fn.__name__))
            return fn
        return bind


def _view(read=None):
    """A Values view reading a grid, A, whose blocks are not read. `read`:
    the panel read the view may ask for (None: none)."""
    asm = FakeDataAssembly()
    grid = asm.add_node_with_attrs("_grid", 0, label="IjkGrid_A", title="A", type="IjkGrid", typeCode="2")
    path = asm.GetNodePath(grid)
    state = _State(watchers=[], ui_node_values_by_view={}, ui_active_node_by_view={},
                   ui_loaded_array_paths=[], ui_loaded_rep_paths=[])
    core = SimpleNamespace(
        state=state, controller=_Controller(), tree=Tree(asm), source_registry=None, active_data_source=None,
        ctx=SimpleNamespace(assembly_index=SimpleNamespace(datasets=lambda p: [])),
        activation=SimpleNamespace(values_path=lambda vid: path),
        eyes=None, selection=SimpleNamespace(cells={}, extracts={}), lifecycle=Lifecycle(), multi_view=lambda: None)
    blocks = bl.Blocks(core, is_property_path=lambda p: False, real_idx_for=lambda vid, p: None)
    view = vu.Values(core, blocks=blocks, derived_array_name=lambda p: "ƒ", derived_values={},
                     eye_driven_colors={}, is_property_path=lambda p: False,
                     real_idx_for=lambda vid, p: None, refresh_values=lambda vid: None,
                     panel_tick_read=read)
    return view, core, path


def test_the_widget_s_calls_and_the_state_followed_keep_their_names():
    _unit, core, _path = _view()
    assert sorted(vars(core.controller)) == [
        "node_values", "node_values_csv", "values_extract", "values_hover", "values_node_moved",
        "values_read", "welllog_cursor", "welllog_pick"]
    # a read asks again the pages shown first, the page of a node read from the view last
    assert core.state.watchers == [
        (("ui_loaded_array_paths", "ui_loaded_rep_paths"), "_values_follow_loads"),
        (("ui_loaded_array_paths", "ui_loaded_rep_paths"), "_read_from_the_card"),
        (("ui_active_node_by_view", "fespp_last_render_panel_id"), "_values_view_title")]
    assert core.lifecycle.subscribers("session_rows") == ["_values_follow_extracts"]


def test_a_node_not_read_is_offered_to_be_read():
    view, core, path = _view(read=lambda paths, on_cancel: None)
    view.values_node_moved("view_1")
    assert core.state.ui_node_values_by_view == {
        "view_1": {"error": "A is not read yet.", "read": path, "read_title": "A"}}


def test_without_a_panel_read_the_page_says_why_alone():
    view, core, _path = _view()
    view.node_values({"offset": 0}, "view_1")
    assert core.state.ui_node_values_by_view == {"view_1": {"error": bl.NOT_READ, "hide_nan": True}}


def test_an_error_page_keeps_the_hide_nan_asked():
    view, core, _path = _view(read=lambda paths, on_cancel: None)
    view.node_values({"offset": 0, "hide_nan": False}, "view_1")
    page = core.state.ui_node_values_by_view["view_1"]
    assert page["error"] == "A is not read yet." and page["hide_nan"] is False


def test_the_csv_of_a_node_not_read_is_its_error_under_the_request_s_number():
    view, core, _path = _view(read=lambda paths, on_cancel: None)
    view.node_values_csv({"offset": 0, "n": 7}, "view_1")
    assert core.state.ui_node_values_csv_by_view == {"view_1": {"error": "A is not read yet.", "n": 7}}


def test_a_node_read_from_the_view_is_paged_once_it_is_read():
    asked, reads = [], []
    view, core, path = _view(read=lambda paths, on_cancel: reads.append(paths))
    core.controller.node_values = lambda req, vid: asked.append((req, vid))
    view.values_read(path, "view_1")
    assert reads == [[path]] and view.reading == {"view_1": path}
    view._read_from_the_card()
    assert asked == [], "still loading"
    core.state.ui_loaded_rep_paths = [path]
    view._read_from_the_card()
    assert asked == [({"offset": 0, "hide_nan": None}, "view_1")] and view.reading == {}


def test_a_read_refused_is_forgotten():
    cancels = []
    view, _core, path = _view(read=lambda paths, on_cancel: cancels.append(on_cancel))
    view.values_read(path, "view_1")
    cancels[0]()
    assert view.reading == {}


def test_nothing_is_read_from_a_view_without_a_panel_read():
    view, _core, path = _view()
    view.values_read(path, "view_1")
    assert view.reading == {}


def test_a_filter_row_on_no_column_reads_the_table_s_first_property():
    t = {"names": ["I", "J", "K", "PORO"], "fcol": 3}
    conds, said = vu._conditions(t, {"filters": [], "filter": "", "min": 0.1, "max": None})
    assert conds == [(3, 0.1, None, "and")]
    assert said == [{"column": "PORO", "min": 0.1, "max": None, "op": "and"}]


def test_a_row_of_a_part_is_read_on_the_grid_cell_it_lies_in():
    assert vu._row_cells({"cell_of": None}, [0, 2]) == [0, 2]
    assert vu._row_cells({"cell_of": np.array([5, -1])}, [0, 1, 9]) == [5, -1, -1]


def test_the_log_view_s_pointer_stands_at_its_measured_depth():
    hit = {"depths": [{"ref": "TVD", "value": 1.0}, {"ref": "md", "value": 1700}]}
    assert vu._hit_md(hit) == 1700.0
    assert vu._hit_md({}) is None and vu._hit_md(None) is None
