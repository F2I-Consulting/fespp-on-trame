"""The Legends card's server side (units/legends) over a fake session: before
each frame a view lists every table colouring it, by family then title — a
continuous table's swatch sampled from the table itself, a table painted by
code its codes — under the family and the objects it paints; the row of the
bar says so; the Colormap card is projected again first; nothing is written
when nothing moved; a view closed or without a scene is left alone; a scene
that fails is said."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import EVENTS, Lifecycle
from fesviz.app.views import per_view_state
from fesviz.engine.tree import Tree
from fesviz.units.legends import Legends
from tests.unit.fake_assembly import FakeDataAssembly
from tests.unit.test_colormap_unit import Controller, Journal, Lut, Scene, Scheduler, State, painted_by_code


def _tree():
    """A grid G holding PORO and FACIES; wellbores A and B, each a frame
    holding a log GR: the tree and {name: path}."""
    assembly = FakeDataAssembly()
    grid = assembly.add_node_with_attrs("_G", 0, title="G", type="IjkGrid")
    paths = {"G": assembly.GetNodePath(grid)}
    for name in ("PORO", "FACIES"):
        paths[name] = assembly.GetNodePath(assembly.add_node_with_attrs(f"_{name}", grid, title=name,
                                                                        type="ContinuousProperty"))
    for well in ("A", "B"):
        wellbore = assembly.add_node_with_attrs(f"_{well}", 0, title=well, type="Wellbore")
        frame = assembly.add_node_with_attrs(f"_frame{well}", wellbore, title="LOG", type="Frame")
        paths[f"GR{well}"] = assembly.GetNodePath(assembly.add_node_with_attrs(f"_GR{well}", frame, title="GR",
                                                                               type="ContinuousProperty"))
    return Tree(assembly), paths


def _session(monkeypatch):
    """The Legends card of view_1, coloured by PORO on G (the bar's table),
    by FACIES painted by code, and by one table GR on both wells' logs;
    view_2 is open with no scene, view_3 is closed."""
    journal = Journal()
    tree, paths = _tree()
    scene = Scene(journal, "view_1", {})
    poro, gr, facies = Lut(journal, "PORO", 0.0, 0.4), Lut(journal, "GR", 20.0, 150.0), Lut(journal, "FACIES")
    painted_by_code(facies, {1.0: "sand", 2.0: "shale"})
    scene.tables = [{"key": "GR", "title": "GR", "lut": gr, "selectors": [paths["GRA"], paths["GRB"]]},
                    {"key": "PORO", "title": "Porosity", "lut": poro, "selectors": [paths["G"]]},
                    {"key": "FACIES", "title": "Facies", "lut": facies, "selectors": ["an eyed block"]}]
    scene.focus = "PORO"
    third = Scene(journal, "view_3", {})
    third.tables = list(scene.tables)
    monkeypatch.setattr(per_view_state, "_LIVE", {"view_1", "view_2"})
    state = State(journal)
    extracts = {}
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(
                               blockscope_scenes={"view_1": scene, "view_3": third}),
                           tree=tree, lifecycle=Lifecycle(), multi_view=lambda: None, scheduler=Scheduler(journal),
                           selection=SimpleNamespace(extracts=extracts))
    eyed = {"view_1": {"an eyed block": paths["FACIES"]}}
    journal.clear()
    unit = Legends(core, eye_driven_colors=eyed,
                   push_if_moved=lambda view_id: journal.note("push_if_moved", view_id))
    return SimpleNamespace(unit=unit, core=core, state=state, journal=journal, scene=scene, paths=paths,
                           extracts=extracts, eyed=eyed, luts={"PORO": poro, "GR": gr, "FACIES": facies})


def _frame(session, *view_ids):
    """A frame of `view_ids` drawn: the scheduler's flush."""
    for view_id in view_ids:
        session.core.scheduler.mark_dirty(view_id)
    session.core.scheduler.flush()
    return (session.state["ui_legends__view_1"] or {}).get("tables", [])


def _rows(rows):
    return {row["key"]: row for row in rows}


def test_it_follows_the_frames_and_writes_nothing_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert vars(session.core.controller) == {} and session.state.watched == []
    assert not any(session.core.lifecycle.subscribers(event) for event in EVENTS)
    assert len(session.core.scheduler.listeners) == 1 and session.journal == []


def test_a_frame_lists_every_table_colouring_the_view_by_family_then_title(monkeypatch):
    session = _session(monkeypatch)
    rows = _frame(session, "view_1")
    assert [(row["key"], row["family"]) for row in rows] == [("FACIES", "grid"), ("PORO", "grid"), ("GR", "well")]
    porosity = _rows(rows)["PORO"]
    assert (porosity["title"], porosity["lo"], porosity["hi"], porosity["log"]) == ("Porosity", "0", "0.4", False)
    assert porosity["owners"] == ["G"] and porosity["codes"] == []
    assert session.state.ui_legends__view_1["bar"] == 0.4


def test_a_continuous_table_s_swatch_is_sampled_from_the_table_itself(monkeypatch):
    session = _session(monkeypatch)
    stops = _rows(_frame(session, "view_1"))["PORO"]["stops"]
    assert len(stops) == 16 and stops[0] == "#0000ff" and stops[-1] == "#ff0000"
    assert stops[7] == "#eeeeff" and stops[8] == "#ffeeee"


def test_a_log_scale_is_sampled_in_log_space(monkeypatch):
    session = _session(monkeypatch)
    session.luts["GR"].UseLogScale = 1
    gamma = _rows(_frame(session, "view_1"))["GR"]
    assert gamma["log"] is True and gamma["stops"][0] == "#0000ff" and gamma["stops"][-1] == "#ff0000"
    # its ninth stop at 58.6 (89.3 on a linear scale): still on the blue side of 85
    assert gamma["stops"][8] == "#9797ff"


def test_a_table_painted_by_code_lists_its_codes(monkeypatch):
    session = _session(monkeypatch)
    facies = _rows(_frame(session, "view_1"))["FACIES"]
    assert [(code["code"], code["label"], code["color"]) for code in facies["codes"]] == [
        (1.0, "sand", "#808080"), (2.0, "shale", "#808080")]
    assert (facies["stops"], facies["lo"], facies["owners"]) == ([], "", ["G"]), "named by the property its eye paints"


def test_a_table_names_every_object_it_paints_and_an_extract_by_its_own_name(monkeypatch):
    session = _session(monkeypatch)
    assert _rows(_frame(session, "view_1"))["GR"]["owners"] == ["A", "B"]
    session.extracts["view_1"] = [{"selector": session.paths["G"], "title": "Extract 1", "visible": True},
                                  {"selector": session.paths["G"], "title": "Extract 2", "visible": False}]
    assert _rows(_frame(session, "view_1"))["PORO"]["owners"] == ["Extract 1"]


def test_the_row_of_the_bar_says_whether_the_bar_is_on(monkeypatch):
    session = _session(monkeypatch)
    rows = _rows(_frame(session, "view_1"))
    assert (rows["PORO"]["bar"], rows["PORO"]["bar_off"], rows["GR"]["bar"]) == (True, False, False)
    session.scene.bars_off.add("PORO")
    rows = _rows(_frame(session, "view_1"))
    assert (rows["PORO"]["bar"], rows["PORO"]["bar_off"]) == (False, True)


def test_the_colormap_card_is_projected_again_first_and_nothing_unchanged_is_written(monkeypatch):
    session = _session(monkeypatch)
    _frame(session, "view_1")
    assert [entry for entry in session.journal if entry[0] in ("view_1", "push_if_moved")] == [
        ("view_1", "end_bar_gesture"), ("push_if_moved", "view_1")]
    _frame(session, "view_1")
    assert len([entry for entry in session.journal if entry[:2] == ("state", "ui_legends__view_1")]) == 1
    session.scene.focus = "GR"
    _frame(session, "view_1")
    assert len([entry for entry in session.journal if entry[:2] == ("state", "ui_legends__view_1")]) == 2


def test_a_view_closed_or_without_a_scene_is_left_alone(monkeypatch):
    session = _session(monkeypatch)
    _frame(session, "view_2", "view_3")
    assert [entry for entry in session.journal if entry[0] not in ("mark_dirty", "flush")] == []


def test_a_scene_that_fails_is_said_and_the_other_views_still_listed(monkeypatch, capsys):
    session = _session(monkeypatch)
    broken = Scene(session.journal, "view_0", {})
    broken.legend_tables = lambda: 1 / 0
    session.core.ctx.blockscope_scenes["view_0"] = broken
    monkeypatch.setattr(per_view_state, "_LIVE", {"view_0", "view_1"})
    rows = _frame(session, "view_0", "view_1")
    assert "[fespp] legends error (view_0): division by zero" in capsys.readouterr().out
    assert len(rows) == 3
