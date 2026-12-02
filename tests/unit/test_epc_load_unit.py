"""An EPC loaded from the Import data door (units/epc_load) over a fake
session: its calls, its watch and its keys keep their names; the tree is
read again after a file; a file read says what the reader skipped; a file
the reader refuses, or a collector that raises, is a failure said in red; a
lattice grid the tree holds already is not read again; a load error pulses
the red snackbar open."""
import sys
import types
import zipfile
from types import SimpleNamespace

import pytest

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.engine import etp
from fesviz.units import epc_load as epc_load_module
from fesviz.units.epc_load import EpcLoad
from tests.unit.test_colormap_unit import Journal
from tests.unit.test_osdu_etp_unit import Controller, Messages, State

GRID = "44444444-4444-4444-4444-444444444444"
OTHER_GRID = "55555555-5555-5555-5555-555555555555"


def make_epc_load(core, *, publish_globe_offer, refresh_assembly_xml):
    """The unit under test as boot makes it."""
    return EpcLoad(core, publish_globe_offer=publish_globe_offer, refresh_assembly_xml=refresh_assembly_xml)


#: the modules whose VTK capture the session fakes
MODULES = (epc_load_module,)


class Collector:
    """The EPC collector: `add_file` reads a file as `reads` scripts it —
    (what it answers, the reader's words), or an exception it raises."""

    def __init__(self, journal, messages, state):
        self.journal, self.messages, self.state = journal, messages, state
        self.reads = (True, ())

    def add_file(self, path):
        self.journal.note("add_file", path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
        if isinstance(self.reads, Exception):
            raise self.reads
        answer, words = self.reads
        self.messages.say(*words, level="error")
        if not answer:
            # the collector writes the reason itself when it raised inside
            self.state.load_error = "The reader stopped on model.epc."
        return answer


class Tree:
    """The assembly mirror: the uuids of the objects it holds."""

    def __init__(self, uuids):
        self.uuids = set(uuids)

    def find_node_id_by_uuid(self, uuid):
        return 7 if uuid in self.uuids else None


@pytest.fixture
def session(monkeypatch, tmp_path):
    journal = Journal()
    messages = Messages()
    for module in MODULES:
        monkeypatch.setattr(module, "capture_vtk_messages", messages.capture)
    temp_dir = types.ModuleType("fesviz.engine.io.temp_dir")
    temp_dir.temp_dir = str(tmp_path)
    monkeypatch.setitem(sys.modules, "fesviz.engine.io.temp_dir", temp_dir)
    monkeypatch.setattr(etp, "update_data_information",
                        lambda *sources: journal.note("update_data_information", *sources))
    state = State(journal, vtk_log_messages=[])
    collector = Collector(journal, messages, state)
    core = SimpleNamespace(state=state, controller=Controller(journal), ctx=SimpleNamespace(), tree=Tree([GRID]),
                           lifecycle=Lifecycle(), multi_view=lambda: None, collector=collector,
                           etp_connector="the ETP connector", active_data_source="the active source")
    make_epc_load(core, publish_globe_offer=lambda: journal.note("publish_globe_offer"),
                  refresh_assembly_xml=lambda: journal.note("refresh_assembly_xml"))
    journal.clear()
    return SimpleNamespace(journal=journal, state=state, core=core, collector=collector, folder=tmp_path)


def epc(session, name, parts):
    """An EPC archive `name` holding `parts` ({part name: its bytes})."""
    path = session.folder / name
    with zipfile.ZipFile(path, "w") as archive:
        for part, content in parts.items():
            archive.writestr(part, content)
    return str(path)


def load(session, path):
    return session.core.controller.load_epc_file(path)


def test_its_calls_its_watch_and_its_keys_keep_their_names(session):
    assert EpcLoad.controllers == ("update_data_information", "load_epc_file")
    assert [keys for keys, _function in session.state.watched] == [("load_error",)]
    assert EpcLoad.owned_keys == {"load_error": "", "load_error_visible": False}
    assert session.state.load_error == "" and session.state.load_error_visible is False


def test_the_tree_is_read_again_after_a_file(session):
    session.core.controller.update_data_information()
    assert list(session.journal) == [
        ("update_data_information", "the ETP connector", session.collector, session.core.tree, "the active source"),
        ("refresh_assembly_xml",), ("publish_globe_offer",), ("controller", "stratigraphy_on_demand", ())]


def test_a_file_read_says_what_the_reader_skipped(session):
    path = epc(session, "model.epc", {"[Content_Types].xml": b"<Types/>"})
    session.collector.reads = (True, ["Skipping grid G1: no geometry"])
    report = load(session, path)
    assert report == {"name": "model.epc", "failure": "",
                      "note": "Read model.epc with 1 object skipped by the reader — see Data health."}
    assert ("state", "file_loaded", True) in session.journal
    session.collector.reads = (True, ())
    assert load(session, path) == {"name": "model.epc", "failure": "", "note": ""}


def test_a_file_the_reader_refuses_is_a_failure_said_in_red(session):
    path = epc(session, "model.epc", {"[Content_Types].xml": b"<Types/>"})
    session.collector.reads = (False, ["FESAPI error loading 'model.epc': Cannot unzip the archive"])
    report = load(session, path)
    assert report["failure"] == ("model.epc is not an EPC archive — export the model to .epc again or pick"
                                 " another file.")
    assert session.state.load_error == report["failure"]
    # no word of the reader: what the collector wrote
    session.collector.reads = (False, ())
    assert load(session, path)["failure"] == "The reader stopped on model.epc."


def test_a_collector_that_raises_is_a_failure(session):
    path = epc(session, "model.epc", {"[Content_Types].xml": b"<Types/>"})
    session.collector.reads = RuntimeError("out of memory")
    assert load(session, path) == {"name": "model.epc", "failure": "Failed to read model.epc: out of memory",
                                   "note": ""}
    assert session.state.load_error == "Failed to read model.epc: out of memory"


def test_a_lattice_grid_the_tree_holds_is_not_read_again(session):
    lattice = b"<IjkGrid><Point3dLatticeArray/></IjkGrid>"
    held = epc(session, "model.epc", {f"obj_IjkGridRepresentation_{GRID}.xml": lattice})
    assert load(session, held) == {"name": "model.epc", "failure": "", "note": ""}
    assert not [entry for entry in session.journal if entry[0] == "add_file"]
    # another grid, a grid that is no lattice, a file that is no archive: read
    for name, parts in (("other.epc", {f"obj_IjkGridRepresentation_{OTHER_GRID}.xml": lattice}),
                        ("explicit.epc", {f"obj_IjkGridRepresentation_{GRID}.xml": b"<IjkGrid/>"})):
        load(session, epc(session, name, parts))
    junk = session.folder / "junk.epc"
    junk.write_bytes(b"not a zip")
    load(session, str(junk))
    assert [entry[1] for entry in session.journal if entry[0] == "add_file"] == ["other.epc", "explicit.epc",
                                                                                  "junk.epc"]


def test_a_load_error_pulses_the_red_snackbar_open(session):
    (_keys, on_load_error), = session.state.watched
    on_load_error(load_error="Failed to read model.epc.", file_loaded=False)
    assert list(session.journal) == [("state", "load_error_visible", False), ("state", "load_error_visible", True)]
    session.journal.clear()
    on_load_error(load_error="")
    on_load_error()
    assert list(session.journal) == []
