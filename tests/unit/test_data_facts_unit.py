"""The facts that gate the top bar's panels (units/data_facts) over a fake
session: the watch and the key keep their names; a new assembly publishes
the tree's facts and the stratigraphic ranks the reader holds; an older
plugin or an unreadable channel leaves the ranks out, never the rest."""
from types import SimpleNamespace

import pytest

from fesviz.engine import repo_query
from fesviz.units.data_facts import DataFacts
from tests.unit.fake_session import Journal, core_of
from tests.unit.test_data_facts import _tree


def make_data_facts(core):
    """The unit under test as boot makes it."""
    return DataFacts(core)


@pytest.fixture
def session(monkeypatch):
    journal = Journal()
    reader = SimpleNamespace(ranks=["rank 1", "rank 2"])

    def object_uuids(source, kind, cache_tag=None):
        journal.note("object_uuids", source, kind, cache_tag)
        if isinstance(reader.ranks, Exception):
            raise reader.ranks
        return list(reader.ranks)

    monkeypatch.setattr(repo_query, "object_uuids", object_uuids)
    monkeypatch.setattr(repo_query, "tag", lambda source: f"tag of {source}")
    core = core_of(journal, tree=_tree(), active_data_source=SimpleNamespace(get_source=lambda: "the reader"))
    make_data_facts(core)
    return SimpleNamespace(core=core, state=core.state, journal=journal, reader=reader)


def test_the_watch_and_the_key_keep_their_names(session):
    assert [keys for keys, _function in session.state.watched] == [("assembly_xml",)]
    assert DataFacts.owned_keys == {"ui_data_facts": {}}
    assert list(session.journal) == [("state", "ui_data_facts", {})]


def test_a_new_assembly_publishes_the_tree_s_facts_and_the_ranks(session):
    session.state.moved("assembly_xml")
    assert session.journal[-2:] == [
        ("object_uuids", "the reader", repo_query.TYPE_STRATI_RANK, "tag of the reader"),
        ("state", "ui_data_facts", {"properties": 2, "wells": 1, "logs": 1, "grid_properties": 1, "strati": 2})]


@pytest.mark.parametrize("failure, said", [
    (repo_query.ChannelMissing("no channel"), "no query channel, stratigraphy unknown"),
    (RuntimeError("the store hung up"), "stratigraphic ranks unread: the store hung up")])
def test_ranks_the_reader_cannot_give_are_left_out_never_the_rest(session, capsys, failure, said):
    session.reader.ranks = failure
    session.state.moved("assembly_xml")
    assert session.state.ui_data_facts == {"properties": 2, "wells": 1, "logs": 1, "grid_properties": 1}
    assert said in capsys.readouterr().out
