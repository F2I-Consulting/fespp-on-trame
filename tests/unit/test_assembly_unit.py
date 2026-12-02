"""The trees' assembly (units/assembly) over a fake reader: a refresh is new
data first, then the XML the tree widgets build the trees from — without the
seismic features the repository holds —, the families it holds, whether
anything is read, and `assembly_rev` moved; a reader with no assembly
publishes nothing; a lazy read moves `lazy_rev` alone, its XML published
again unless asked not to."""
import sys
from types import ModuleType, SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import tree_hidden
from fesviz.units.assembly import Assembly

GRID_AND_SEISMIC = '<root><g type="IjkGrid"/><s type="TriangulatedSet" feature="f-seis"/></root>'
SURFACE = '<root><s type="TriangulatedSet"/></root>'


class _State(SimpleNamespace):
    """A trame state: names read and written at once, each write kept."""

    def __init__(self):
        super().__init__(written=[])

    def __setattr__(self, key, value):
        if key != "written":
            self.written.append(key)
        super().__setattr__(key, value)


class _DataAssembly:
    """A vtkDataAssembly: its children under the root, its XML."""

    def __init__(self, xml, children=2, counted=True):
        self.xml, self.children, self.counted = xml, children, counted

    def GetRootNode(self):
        return 0

    def GetNumberOfChildren(self, node):
        if not self.counted:
            raise RuntimeError("not counted")
        return self.children

    def SerializeToXML(self, indent):
        return self.xml


@pytest.fixture
def world(monkeypatch):
    vtk_core = ModuleType("paraview.vtk.vtkCommonCore")
    vtk_core.vtkIndent = lambda: "  "
    monkeypatch.setitem(sys.modules, "paraview.vtk", ModuleType("paraview.vtk"))
    monkeypatch.setitem(sys.modules, "paraview.vtk.vtkCommonCore", vtk_core)
    monkeypatch.setattr(tree_hidden, "seismic_features", lambda source: {"f-seis"})
    monkeypatch.delenv("FESPP_DEBUG_ASSEMBLY", raising=False)
    reader = SimpleNamespace(assembly=_DataAssembly(GRID_AND_SEISMIC))
    source = SimpleNamespace(GetClientSideObject=lambda: SimpleNamespace(
        GetOutput=lambda: SimpleNamespace(GetDataAssembly=lambda: reader.assembly)))
    state, events = _State(), []
    lifecycle = Lifecycle()
    lifecycle.on("new_data", lambda: events.append(("new_data", state.assembly_xml)))
    core = SimpleNamespace(state=state, controller=SimpleNamespace(), ctx=SimpleNamespace(), lifecycle=lifecycle,
                           tree=SimpleNamespace(_data_assembly=None), multi_view=lambda: None,
                           active_data_source=SimpleNamespace(get_source=lambda: source))
    return SimpleNamespace(unit=Assembly(core), state=state, events=events, reader=reader, tree=core.tree)


def test_its_keys_are_set_as_it_is_made(world):
    assert {key: getattr(world.state, key) for key in world.state.written} == {
        "assembly_xml": "", "assembly_rev": 0, "lazy_rev": 0, "ui_has_data": False, "ui_tree_families": []}


def test_a_refresh_is_new_data_then_the_trees_payload(world):
    world.unit.refresh_xml()
    assert world.events == [("new_data", "")]
    assert world.state.assembly_xml == '<root><g type="IjkGrid" /></root>'
    assert world.state.ui_tree_families == ["Reservoir"]
    assert world.state.ui_has_data is True and world.state.assembly_rev == 1
    world.reader.assembly = _DataAssembly(SURFACE, children=0)
    world.unit.refresh_xml()
    assert world.state.assembly_xml == SURFACE and world.state.ui_tree_families == ["Surface"]
    assert world.state.ui_has_data is False and world.state.assembly_rev == 2


def test_an_assembly_that_cannot_be_counted_holds_data(world):
    world.reader.assembly = _DataAssembly(SURFACE, counted=False)
    world.unit.refresh_xml()
    assert world.state.ui_has_data is True and world.state.assembly_rev == 1


def test_a_reader_with_no_assembly_publishes_nothing_but_new_data(world):
    world.reader.assembly = None
    world.state.written.clear()
    world.unit.refresh_xml()
    assert world.events == [("new_data", "")] and world.state.written == []


def test_the_families_are_written_when_they_change_only(world):
    world.unit.publish(SURFACE)
    world.unit.publish(SURFACE.replace("root", "top"))
    assert world.state.written.count("ui_tree_families") == 2   # its seed, then Surface once
    assert world.state.ui_tree_families == ["Surface"]


def test_a_lazy_read_moves_lazy_rev_alone(world):
    world.tree._data_assembly = _DataAssembly(GRID_AND_SEISMIC)
    world.unit.publish_lazy_read()
    assert world.state.assembly_xml == '<root><g type="IjkGrid" /></root>'
    assert (world.state.lazy_rev, world.state.assembly_rev, world.events) == (1, 0, [])
    world.tree._data_assembly = _DataAssembly(SURFACE)
    world.unit.publish_lazy_read(xml=False)
    assert world.state.assembly_xml == '<root><g type="IjkGrid" /></root>' and world.state.lazy_rev == 2
