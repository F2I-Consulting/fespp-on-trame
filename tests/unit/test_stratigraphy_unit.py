"""The stratigraphic column (units/stratigraphy) over a fake session: its
calls and keys keep their names; a load makes the column stale and reads it
only when a view draws it — the Stratigraphy view, or the Well log view with
wells; the read runs behind the bars of those views, saying so while the
column is stale; what the reader holds is read once, a view's rank gone from
the file let go; an empty column says why; an older plugin or a failure is
said; each view chooses its rank and marks its unit."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from fesviz.engine import repo_query
from fesviz.engine import stratigraphy
from fesviz.units import stratigraphy as stratigraphy_module
from fesviz.units.stratigraphy import Stratigraphy
from tests.unit.fake_session import Journal, Views, core_of

STUBS = ("1 stratigraphic column rank(s) are reference stubs here: their objects are not loaded,"
         " or fesapi could not read a reference in them (see the log).")


def make_stratigraphy(core, **lent):
    """The unit under test as boot makes it."""
    return Stratigraphy(core, **lent)


class Reader:
    """What the reader's query channel answers: its tag, the rank uuids (or
    what it raises) and the columns built from them."""

    def __init__(self, journal):
        self.journal, self.tag, self.ranks = journal, "tag 1", ["R1", "R2"]
        self.columns = ([{"uuid": "R1", "title": "Rank 1"}, {"uuid": "R2", "title": "Rank 2"}], ())

    def object_uuids(self, source, kind, cache_tag=None):
        self.journal.note("object_uuids", source, cache_tag)
        if isinstance(self.ranks, Exception):
            raise self.ranks
        return list(self.ranks)

    def build(self, source, ranks, cache_tag=None):
        self.journal.note("build_columns", list(ranks), cache_tag)
        if isinstance(self.columns, Exception):
            raise self.columns
        return self.columns


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    reader = Reader(journal)
    monkeypatch.setattr(repo_query, "tag", lambda source: reader.tag)
    monkeypatch.setattr(repo_query, "object_uuids", reader.object_uuids)
    monkeypatch.setattr(stratigraphy, "build_columns_from_source", reader.build)

    @contextmanager
    def capture(state):
        journal.note("capture")
        yield []

    monkeypatch.setattr(stratigraphy_module, "capture_vtk_messages", capture)
    views = Views(journal, view_1="render")
    core = core_of(journal, views, active_data_source=SimpleNamespace(get_source=lambda: "the reader"))
    etp = SimpleNamespace(on=False)
    make_stratigraphy(core, defer=lambda name, work, views=None: (journal.note("defer", name, views), work()),
                      etp_on=lambda: etp.on)
    journal.clear()
    return SimpleNamespace(core=core, call=core.controller, state=core.state, journal=journal, views=views,
                           reader=reader, etp=etp)


def _reads(session):
    return [entry for entry in session.journal if entry[0] == "build_columns"]


def _open_column(session):
    session.views.kinds["strati_1"] = "stratigraphy"


def test_its_calls_and_keys_keep_their_names(session):
    assert sorted(name for name in vars(session.call) if not name.startswith("_")) == sorted(
        ["stratigraphy_on_demand", "ensure_stratigraphy", "refresh_stratigraphy", "strati_select", "strati_pick"])
    assert Stratigraphy.owned_keys == {"ui_strati_columns": [], "ui_strati_note": "",
                                       "ui_strati_selected_by_view": {}, "ui_strati_titles": {}}
    assert session.state.watched == [] and session.state.ui_strati_titles == {}


def test_a_load_reads_the_column_only_when_a_view_draws_it(session):
    session.state.ui_strati_columns = ["a stale column"]
    session.call.stratigraphy_on_demand()
    assert _reads(session) == [] and session.journal[-2:] == [("state", "ui_strati_columns", []),
                                                             ("state", "ui_strati_note", "")]
    session.views.kinds["log_1"] = "welllog"
    session.call.stratigraphy_on_demand()
    assert _reads(session) == []
    session.state.ui_welllog_wells = ["/data/_w"]
    session.call.stratigraphy_on_demand()
    assert _reads(session) == [("build_columns", ["R1", "R2"], "tag 1")]


def test_the_read_runs_behind_the_bars_of_the_views_that_draw_it_saying_so(session):
    _open_column(session)
    session.views.kinds["log_1"] = "welllog"
    session.call.refresh_stratigraphy()
    assert session.journal[:3] == [("state", "ui_strati_note", "Reading the stratigraphic column…"),
                                   ("defer", "stratigraphy", ["strati_1", "log_1"]), ("capture",)]
    assert session.state.ui_strati_columns[0]["title"] == "Rank 1" and session.state.ui_strati_note == ""
    session.journal.clear()
    session.call.refresh_stratigraphy()
    assert session.journal[0] == ("defer", "stratigraphy", ["strati_1", "log_1"])


def test_what_the_reader_holds_is_read_once_and_a_rank_gone_is_let_go(session):
    session.state.ui_strati_selected_by_view = {"strati_1": "R2", "strati_2": "R9"}
    session.call.refresh_stratigraphy()
    assert session.state.ui_strati_selected_by_view == {"strati_1": "R2"}
    session.call.refresh_stratigraphy()
    session.call.ensure_stratigraphy()
    assert len(_reads(session)) == 1
    session.etp.on = True
    session.call.ensure_stratigraphy()
    session.call.refresh_stratigraphy()
    assert len(_reads(session)) == 2


@pytest.mark.parametrize("ranks, columns, note", [
    ([], ([], ()), "No stratigraphic column in the loaded data."),
    (["R1"], ([], ()), "The stratigraphic column ranks carry no unit."),
    (["R1"], ([], ("R1",)), STUBS)])
def test_an_empty_column_says_why(session, ranks, columns, note):
    session.reader.ranks, session.reader.columns = ranks, columns
    session.call.refresh_stratigraphy()
    assert (session.state.ui_strati_columns, session.state.ui_strati_note) == ([], note)
    assert len(_reads(session)) == (1 if ranks else 0)


def test_an_older_plugin_is_said_and_read_once(session):
    session.reader.ranks = repo_query.ChannelMissing("no channel")
    session.call.refresh_stratigraphy()
    assert session.state.ui_strati_note.startswith("This FESPP build has no object query channel")
    session.call.ensure_stratigraphy()
    assert [entry[0] for entry in session.journal].count("object_uuids") == 1


def test_a_failure_is_said_and_the_column_read_again_next_time(session, capsys):
    session.state.ui_strati_columns = ["a stale column"]
    session.reader.columns = RuntimeError("a rank without units")
    session.call.refresh_stratigraphy()
    assert (session.state.ui_strati_columns, session.state.ui_strati_note) == (
        [], "The stratigraphic column could not be read (see the log).")
    assert "stratigraphy error: a rank without units" in capsys.readouterr().out
    session.call.ensure_stratigraphy()
    assert len(_reads(session)) == 2


def test_each_view_chooses_its_rank_and_marks_its_unit(session):
    session.call.strati_select("R2", "strati_1")
    session.call.strati_select(None, 7)
    assert session.state.ui_strati_selected_by_view == {"strati_1": "R2", "7": ""}
    session.call.strati_pick("Hugin Fm.", "strati_1")
    session.call.strati_pick("Draupne Fm.", None)
    assert session.state.ui_strati_titles == {"strati_1": "Hugin Fm.", "": "Draupne Fm."}
    session.call.strati_pick("Hugin Fm.", "strati_1")
    assert session.state.ui_strati_titles == {"strati_1": "", "": "Draupne Fm."}


def test_a_views_lookup_that_fails_wants_no_column(session, capsys):
    def broken(kind):
        raise RuntimeError("the dock is gone")

    session.views.panel_ids_of_kind = broken
    session.call.stratigraphy_on_demand()
    assert "stratigraphy: view lookup failed: the dock is gone" in capsys.readouterr().out
    assert _reads(session) == [] and session.state.ui_strati_columns == []
