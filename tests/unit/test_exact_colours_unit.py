"""Exact colours and the Colormap card's doors (units/exact_colours) over a
fake session: the calls keep their names; the title bar's toggle puts a live
view in pure ambient before its next frame, each representation once until
the mode flips, a refusal said and tried again, a closed view forgotten; a
Legends row activates the property painting its table and opens the card,
the colour bar opens it on its own table; the card's rescales — the data's
range unpinned, around zero (the diverging preset first, a log scale and a
zero range refused with their reason), over every time step with the time
put back, over every realization, both."""
from types import SimpleNamespace

from fesviz.app.core.lifecycle import Lifecycle
from fesviz.app.views import per_view_state
from fesviz.units import exact_colours as exact_colours_unit
from fesviz.units.exact_colours import ExactColours
from tests.unit.test_colormap_unit import Controller, Journal, Scheduler, State

# the arrays of the reader: their range at each time step
ARRAYS = {"PORO": {0.0: (0.1, 0.3), 1.0: (0.05, 0.25), 2.0: (0.2, 0.4)},
          "PORO_real_1": {0.0: (0.0, 0.2), 1.0: (0.0, 0.5), 2.0: (0.1, 0.2)},
          "PORO_real_2": {0.0: (0.3, 0.6), 1.0: (0.3, 0.6), 2.0: (0.3, 0.6)},
          "PORO2": {0.0: (-9.0, 9.0), 1.0: (-9.0, 9.0), 2.0: (-9.0, 9.0)}}


class Element:
    """A property of a representation proxy: one element."""

    def __init__(self, journal, owner, name, value):
        self.journal, self.owner, self.name, self.value = journal, owner, name, value

    def GetElement(self, index):
        return self.value

    def SetElement(self, index, value):
        self.journal.note(self.owner, "set", self.name, value)
        self.value = value


class Representation:
    """A display of a view (vtkSMProxy): its lighting, `lit` False for one
    that takes no light (a well's labels), `refuse` for one ParaView refuses."""

    def __init__(self, journal, name, lit=True, refuse=False):
        self.journal, self.name, self.refuse = journal, name, refuse
        self.lighting = ({key: Element(journal, name, key, value) for key, value in
                          (("Ambient", 0.0), ("Diffuse", 1.0), ("Specular", 0.0))} if lit else {})

    def GetGlobalIDAsString(self):
        return self.name

    def GetProperty(self, name):
        if self.refuse and name == "Diffuse":
            raise RuntimeError("no such property")
        return self.lighting.get(name)

    def UpdateVTKObjects(self):
        self.journal.note(self.name, "UpdateVTKObjects")


class View:
    """A view proxy whose representations the toggle walks."""

    def __init__(self, representations):
        self.representations = representations
        self.SMProxy = SimpleNamespace(GetProperty=lambda name: SimpleNamespace(
            GetNumberOfProxies=lambda: len(self.representations),
            GetProxy=lambda index: self.representations[index]) if name == "Representations" else None)


class Colormap:
    """The Colormap card (units/colormap) as the rescales and the legends
    use it: the table it edits, the data's range, every edit noted."""

    def __init__(self, journal, reader):
        self.journal, self.reader = journal, reader
        self.edited, self.log_scale = ("PORO", "CELLS", "/data/_G/_PORO", None), False

    def target(self, view_id):
        return self.edited

    def data_range(self, name, assoc):
        found = ARRAYS.get(name, {}).get(self.reader.time)
        self.journal.note("data_range", name, assoc, self.reader.time)
        return found

    def apply_range(self, view_id, low, high, pin=True, note=""):
        self.journal.note("apply_range", view_id, low, high, pin, note)

    def done(self, view_id, note=""):
        self.journal.note("done", view_id, note)

    def tables_of(self, view_id, name):
        return SimpleNamespace(UseLogScale=1 if self.log_scale else 0), None

    def table_path(self, view_id, table):
        return table.get("property", "")

    def cmap_preset(self, preset, view_id):
        self.journal.note("cmap_preset", preset, view_id)


class Reader:
    """The reader stepped through time: its arrays' ranges at the step it is at."""

    def __init__(self, journal):
        self.journal, self.time = journal, 1.0

    def UpdatePipeline(self, time):
        self.journal.note("UpdatePipeline", time)
        self.time = time

    def GetDataInformation(self):
        arrays = [SimpleNamespace(GetName=lambda name=name: name,
                                  GetComponentRange=lambda component, name=name: ARRAYS[name].get(self.time))
                  for name in ARRAYS]
        cells = SimpleNamespace(GetNumberOfArrays=lambda: len(arrays), GetArrayInformation=lambda index: arrays[index])
        return SimpleNamespace(GetCellDataInformation=lambda: cells, GetPointDataInformation=lambda: None)


def _session(monkeypatch, steps=(0.0, 1.0, 2.0)):
    """Exact colours of the views view_1 (a grid, a wells' label that takes
    no light) and view_2 (a grid), view_3 closed; view_1's Legends card
    lists the tables of PORO and GR, its bar PORO's."""
    journal = Journal()
    reader = Reader(journal)
    views = {view_id: View([Representation(journal, f"{view_id}:grid"), Representation(journal, f"{view_id}:labels",
                                                                                       lit=False)])
             for view_id in ("view_1", "view_2", "view_3")}
    monkeypatch.setattr(per_view_state, "_LIVE", {"view_1", "view_2"})
    monkeypatch.setattr(exact_colours_unit, "pvsimple", SimpleNamespace(
        GetTimeKeeper=lambda: SimpleNamespace(TimestepValues=list(steps), Time=reader.time)))
    scene = SimpleNamespace(legend_tables=lambda: ([{"key": "PORO", "property": "/data/_G/_PORO"},
                                                    {"key": "GR", "property": ""}], "PORO", set()))
    state = State(journal, ui_colormap_presets=["Viridis", "Cool to Warm"])
    core = SimpleNamespace(state=state, controller=Controller(), ctx=SimpleNamespace(blockscope_scenes={
                               "view_1": scene}),
                           tree=None, lifecycle=Lifecycle(), multi_view=lambda: SimpleNamespace(get_pv_view=views.get),
                           active_data_source=SimpleNamespace(get_source=lambda: reader), scheduler=Scheduler(journal),
                           activation=SimpleNamespace(activate=lambda view_id, path: journal.note("activate", view_id,
                                                                                                  path)),
                           cards=SimpleNamespace(open=lambda view_id, key: journal.note("open_card", view_id, key)))
    colormap = Colormap(journal, reader)
    unit = ExactColours(core, colormap=colormap, say=lambda text: journal.note("say", text))
    journal.clear()
    return SimpleNamespace(unit=unit, core=core, call=core.controller, state=state, journal=journal, views=views,
                           colormap=colormap, reader=reader)


def _lit(session, view_id):
    """The writes on the representations of `view_id`."""
    return [entry for entry in session.journal if str(entry[0]).startswith(view_id + ":")]


def _edits(session):
    """What the Colormap card was asked."""
    return [entry for entry in session.journal if entry[0] in ("apply_range", "done", "cmap_preset")]


def test_the_calls_keep_their_names_and_nothing_is_written_as_it_is_made(monkeypatch):
    session = _session(monkeypatch)
    assert sorted(vars(session.call)) == ["cmap_rescale", "legend_open", "legend_pick", "set_flat_colors"]
    assert len(session.core.lifecycle.subscribers("view_closed")) == 1
    assert len(session.core.scheduler.listeners) == 1 and session.state.watched == [] and session.journal == []


def test_the_toggle_puts_a_live_view_in_exact_colours_before_its_next_frame(monkeypatch):
    session = _session(monkeypatch)
    session.call.set_flat_colors("view_1", 1)
    assert session.state.ui_flat_colors__view_1 is True
    assert _lit(session, "view_1") == [("view_1:grid", "set", "Ambient", 1.0), ("view_1:grid", "set", "Diffuse", 0.0),
                                       ("view_1:grid", "set", "Specular", 0.0),
                                       ("view_1:grid", "UpdateVTKObjects")]
    session.call.set_flat_colors("view_3", True)
    assert session.state["ui_flat_colors__view_3"] is None and _lit(session, "view_3") == [], "a closed view"


def test_a_representation_is_lit_once_until_the_mode_flips(monkeypatch):
    session = _session(monkeypatch)
    session.call.set_flat_colors("view_1", True)
    session.journal.clear()
    grid = session.views["view_1"].representations[0]
    grid.lighting["Ambient"].value = 0.0          # behind its back: left as it is, done
    session.core.scheduler.mark_dirty("view_1")
    session.core.scheduler.flush()
    assert _lit(session, "view_1") == []
    session.views["view_1"].representations.append(Representation(session.journal, "view_1:isolate"))
    session.call.set_flat_colors("view_1", False)
    assert _lit(session, "view_1") == [("view_1:grid", "set", "Ambient", 0.0), ("view_1:grid", "set", "Diffuse", 1.0),
                                       ("view_1:grid", "set", "Specular", 0.0), ("view_1:grid", "UpdateVTKObjects")]


def test_a_refusal_is_said_and_tried_again_and_a_closed_view_is_forgotten(monkeypatch, capsys):
    session = _session(monkeypatch)
    session.views["view_2"].representations.append(Representation(session.journal, "view_2:tube", refuse=True))
    session.call.set_flat_colors("view_2", True)
    session.core.scheduler.mark_dirty("view_2")
    session.core.scheduler.flush()
    assert capsys.readouterr().out.count("[fespp] exact colors (view_2): no such property") == 2
    session.journal.clear()
    session.views["view_2"].representations[0].lighting["Ambient"].value = 0.0
    session.core.lifecycle.emit("view_closed", vid="view_2")
    session.core.scheduler.mark_dirty("view_2")
    session.core.scheduler.flush()
    assert _lit(session, "view_2")[:2] == [("view_2:grid", "set", "Ambient", 1.0),
                                           ("view_2:grid", "set", "Diffuse", 0.0)], "forgotten: done again"


def test_a_legend_row_activates_the_property_painting_its_table(monkeypatch):
    session = _session(monkeypatch)
    session.call.legend_pick("PORO", "view_1")
    session.call.legend_pick("PORO", "view_1", open_card=True)
    session.call.legend_pick("GR", "view_1")
    session.call.legend_pick("PORO", "view_2")
    session.call.legend_pick("", "view_1")
    assert session.journal == [("activate", "view_1", "/data/_G/_PORO"), ("activate", "view_1", "/data/_G/_PORO"),
                               ("open_card", "view_1", "colormap"), ("say", "That legend no longer colors this view.")]


def test_a_click_on_the_bar_opens_the_card_on_its_table(monkeypatch):
    session = _session(monkeypatch)
    session.call.legend_open("view_1")
    session.call.legend_open("view_2")
    assert session.journal == [("activate", "view_1", "/data/_G/_PORO"), ("open_card", "view_1", "colormap")]


def test_the_data_rescale_is_unpinned_and_the_symmetric_one_is_around_zero(monkeypatch):
    session = _session(monkeypatch)
    session.call.cmap_rescale("data", "view_1")
    session.call.cmap_rescale("symmetric", "view_1")
    assert _edits(session) == [("apply_range", "view_1", 0.05, 0.25, False, ""),
                               ("apply_range", "view_1", -0.25, 0.25, True, "")]
    session.colormap.edited = ("ZERO", "CELLS", "", None)
    ARRAYS["ZERO"] = {1.0: (0.0, 0.0)}
    try:
        session.call.cmap_rescale("symmetric", "view_1")
    finally:
        del ARRAYS["ZERO"]
    session.colormap.edited = ("GONE", "CELLS", "", None)
    session.call.cmap_rescale("symmetric", "view_1")
    session.colormap.log_scale = True
    session.call.cmap_rescale("symmetric", "view_1")
    assert _edits(session)[2:] == [
        ("done", "view_1", "every value is 0: no symmetric range to apply"),
        ("done", "view_1", "the data range of GONE could not be read: no symmetric range applied"),
        ("done", "view_1", "log scale: no range symmetric around 0 — untick Log first")]


def test_the_diverging_rescale_applies_the_preset_or_says_this_paraview_lacks_it(monkeypatch):
    session = _session(monkeypatch)
    session.call.cmap_rescale("diverging", "view_1")
    session.state.ui_colormap_presets = ["Viridis"]
    session.call.cmap_rescale("diverging", "view_1")
    session.colormap.edited = ("GONE", "CELLS", "", None)
    session.call.cmap_rescale("diverging", "view_1")
    lacks = "'Cool to Warm' is not among this ParaView's presets: the symmetric range is applied alone"
    assert _edits(session) == [("cmap_preset", "Cool to Warm", "view_1"),
                               ("apply_range", "view_1", -0.25, 0.25, True, ""),
                               ("apply_range", "view_1", -0.25, 0.25, True, lacks),
                               ("done", "view_1", lacks + "; the data range of GONE could not be read: no symmetric"
                                                          " range applied")]


def test_the_time_rescale_unions_every_step_and_puts_the_time_back(monkeypatch):
    session = _session(monkeypatch)
    session.call.cmap_rescale("time", "view_1")
    assert [entry for entry in session.journal if entry[0] in ("UpdatePipeline", "apply_range")] == [
        ("UpdatePipeline", 0.0), ("UpdatePipeline", 1.0), ("UpdatePipeline", 2.0), ("UpdatePipeline", 1.0),
        ("apply_range", "view_1", 0.05, 0.4, True, "")]
    session = _session(monkeypatch, steps=())
    session.call.cmap_rescale("time", "view_1")
    assert _edits(session) == [("apply_range", "view_1", 0.05, 0.25, True, "")], "no steps: the step shown"
    monkeypatch.setattr(exact_colours_unit, "pvsimple", SimpleNamespace(GetTimeKeeper=lambda: 1 / 0))
    session.journal.clear()
    session.call.cmap_rescale("time", "view_1")
    assert _edits(session) == []


def test_the_realizations_rescale_unions_every_realization_and_all_every_step_too(monkeypatch):
    session = _session(monkeypatch)
    session.colormap.edited = ("PORO_real_1", "CELLS", "", None)
    session.call.cmap_rescale("mr", "view_1")
    assert _edits(session) == [("apply_range", "view_1", 0.0, 0.6, True, "")], "PORO2 is another property"
    session.journal.clear()
    session.call.cmap_rescale("all", "view_1")
    assert _edits(session) == [("apply_range", "view_1", 0.0, 0.6, True, "")]
    assert [entry[1] for entry in session.journal if entry[0] == "UpdatePipeline"] == [0.0, 1.0, 2.0, 1.0]


def test_nothing_coloured_or_an_unknown_rescale_does_nothing(monkeypatch):
    session = _session(monkeypatch)
    session.call.cmap_rescale("sideways", "view_1")
    session.colormap.edited = None
    session.call.cmap_rescale("data", "view_1")
    assert session.journal == []
