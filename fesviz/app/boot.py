"""Engine boot: stand up the ParaView engine and make the application's units.

`boot_engine` loads the FESPP plugins, builds the engine objects (tree, EPC
collector, ETP connector, source and scene registries, selector), seeds the
state, registers the HTTP routes and gathers them in the typed context
`core` (app/core/context); then it makes the units (fesviz/units) domain by
domain, each kept in the registry `units` under its name.

A unit's controllers, watchers and app events register as it is made, and
the watchers of one key run in that order: the units are made in one fixed
order, never one moved across another. A unit takes one made before it
directly (`units.colormap.push_if_moved`), one made after it through a late
lambda on the registry (`lambda *a, **k: units.statistics.refresh_compare(*a, **k)`).
Unplugging a widget is deleting its unit's line and its uses."""
import functools
import importlib
import os
import sys
from pathlib import Path

from paraview import simple as pvsimple

from fesviz.engine.tree import Tree
from fesviz.engine.sources.collector import Collector
from fesviz.engine.sources.etp_connector import ETPConnector
from fesviz.engine.sources.source_registry import SourceRegistry
from fesviz.engine.selector import Selector
from fesviz.engine import node_kinds
from fesviz.engine import node_facts
from fesviz.engine import derived_props
from fesviz.engine import compare_dispatch, stats_supports, view_axes
from fesviz.engine.state_defaults import init_state_defaults
from fesviz.engine.vtk_log import setup_stderr_tee
from fesviz.engine.plugins import resolve_esg_plugin
from fesviz.app.views import per_view_state
from fesviz.engine.wire.render_scheduler import RenderScheduler
from fesviz.engine.wire.state_batcher import StateBatcher


class Units:
    """The units of the application by name, as boot makes them."""


def boot_engine(server, *, fespp_plugin_path):
    """Stand up the engine, make every unit and return the ParaView render view."""
    view = _plugins_and_view(Path(fespp_plugin_path))
    units = Units()
    core = _make_core(server, view, units)
    data_units(core, units)
    selection_units(core, units)
    values_units(core, units)
    view_units(core, units)
    card_units(core, units)
    analysis_units(core, units)
    time_depth_units(core, units)
    navigation_units(core, units)
    statistics_units(core, units)
    reaction_units(core, units)
    _scenario(core, view)
    return view


# ---- the engine ---------------------------------------------------------------------

def _plugins_and_view(plugin_path):
    """Load the FESPP plugins and give the first render view."""
    pvsimple.LoadPlugin(str(plugin_path))
    # ExplicitStructuredGrid carries the IJK crop filters. It is looked up
    # under the ParaView install (engine/plugins); the fallback is its place
    # beside a FESPP plugin installed in ParaView's own plugin folder, named
    # with the platform's suffix for a loadable module.
    esg = None
    try:
        esg = resolve_esg_plugin(str(
            plugin_path.parents[1] / "ExplicitStructuredGrid"
            / ("ExplicitStructuredGrid" + (".dll" if sys.platform == "win32" else ".so"))))
        pvsimple.LoadPlugin(esg)
    except Exception as exc:
        # without it every IJK slice fails later, far from the cause
        print(f"[fespp] ExplicitStructuredGrid plugin not loaded ({esg}): {exc}", file=sys.stderr, flush=True)
    # Leaf representations instead of ParaView's heavy composite ones on every
    # Show/GetRepresentation (see engine/sources/leaf_rep): a composite
    # representation allocates about a hundred vtkTextMappers per
    # (representation, view), which exhausts memory on a mass load, and
    # sooner with split views. Must run before the first Show.
    from fesviz.engine.sources import leaf_rep
    leaf_rep.install()
    view = pvsimple.GetActiveViewOrCreate("RenderView")
    # Not `view.Visible = 1`: in ParaView 6.1 `Visible` is the XML label of
    # CameraOrientationWidgetVisibility, which would put the camera
    # orientation widget (the X/Y/Z spheres) in the top right of this first
    # view only. Every view carries the classic orientation axes instead,
    # bottom left, named after the data's CRS (view_manager,
    # `_apply_axes_labels`).
    view.OrientationAxesVisibility = 1
    setup_stderr_tee()
    return view


def _make_core(server, view, units):
    """The engine objects, the state's defaults, the HTTP routes and the
    scene's single owners in the typed context every unit takes
    (app/core/context), each stashed on `server.context` for the per-view
    widgets to reach; the scene reaches two units made later through
    `units`."""
    state, ctx = server.state, server.context
    tree, collector, etp_connector = Tree(None), Collector(), ETPConnector()
    # The registries chain the per-rep pipelines on whichever source is
    # ACTIVE (EPC collector, or the ETP store once connected), never on the
    # collector alone: a selector built under ETP on a collector-chained
    # extractor crashes in the server-manager assembly domain (see
    # ActiveSource).
    from fesviz.engine.sources.source_registry import ActiveSource
    active_data_source = ActiveSource(collector, etp_connector)
    source_registry = SourceRegistry(active_data_source, tree)
    # each render view's colour tables and clone (engine/view_resources),
    # made with the view and released with it
    from fesviz.engine.view_resources import ViewResourcesRegistry
    view_resources = ViewResourcesRegistry(active_data_source)
    ctx.source_registry = source_registry
    init_state_defaults(state)
    _routes(server)
    selector = _selector(tree, collector)
    ctx.view_resources = view_resources
    ctx.tree = tree
    ctx.collector = collector
    ctx.etp_connector = etp_connector
    ctx.selector = selector
    ctx.render_view = view
    # the session door reads each object's Citation through it (app/session_host)
    ctx.active_data_source = active_data_source
    scheduler, batcher, lifecycle, notifier = _plumbing(server, active_data_source)
    # ONE derived-property store (engine/derived_props): RECIPES, not data
    derived_store = derived_props.DerivedStore(server)
    derived_props.set_store(derived_store)
    ctx.derived_store = derived_store
    activation, cards, eyes, selection, panel_trees, displays = _scene(state, ctx, tree, units)
    from fesviz.app.core.context import Core
    core = Core(
        server=server, state=state, controller=server.controller, ctx=ctx, tree=tree, collector=collector,
        etp_connector=etp_connector, active_data_source=active_data_source, source_registry=source_registry,
        view_resources=view_resources, selector=selector, scheduler=scheduler, batcher=batcher,
        lifecycle=lifecycle, notifier=notifier, eyes=eyes, activation=activation, cards=cards,
        displays=displays, selection=selection, panel_trees=panel_trees, derived_store=derived_store,
        multi_view=lambda: getattr(ctx, "multi_view", None))
    # the session's documents are wired with the page, beside the Session
    # door (units/session_api, made by fesviz/__main__): the core they take
    ctx.core = core
    return core


def _routes(server):
    """The HTTP routes beside the page — the uploads, the public samples,
    the session's documents, the exports, the ETP diagnostics — and what
    runs once the server is bound to its port. Before server.start(): the
    aiohttp patches must be in place when trame builds its application."""
    # importing temp_dir creates the session temp dir (+ cleanup hooks),
    # where the uploads and the debug dumps go
    importlib.import_module("fesviz.engine.io.temp_dir")
    from fesviz.engine.io.upload_endpoint import register_upload_route, resolve_upload_session_id
    register_upload_route(server)
    # the public samples the Import data dialog offers, fetched and read the same way (engine/io/sample_open)
    from fesviz.engine.io import sample_open
    sample_open.register(server)
    # the document routes beside it (/apply, /state: engine/io/session_endpoint)
    from fesviz.engine.io import session_endpoint
    session_endpoint.register(server)
    # /export?file=: what the session wrote for the reader (the velocity model's EPC)
    from fesviz.engine.io import export_endpoint
    export_endpoint.register(server)
    server.state.upload_session_id = ""
    # GET /debug/etp dumps the live ETP and pipeline state, only under
    # FESPP_DEBUG_ROUTES=1: the route has no authentication
    from fesviz.engine.io.etp_debug_endpoint import register_debug_routes
    register_debug_routes(server)
    # In a container (wslink launcher) the client must POST to
    # /api/{sid}/upload: Apache's FallbackResource swallows a bare /upload
    # and answers index.html with a 200, so the upload is silently lost and
    # the tree stays empty. The sid is read from proxy-mapping.txt once the
    # port is known.
    server.controller.add("on_server_ready")(functools.partial(resolve_upload_session_id, server))
    # a frozen view says where the server was in the session log (the loop held over 1.5 s, its stack)
    from fesviz.engine import loop_watch
    server.controller.add("on_server_ready")(loop_watch.start)
    # trame's image push climbs to 60 images a second while a view moves, not 30
    from fesviz.app.views import frames
    server.controller.add("on_server_ready")(frames.push_rate)


def _selector(tree, collector):
    """The tree's selection as FESPP selectors, the collector reading only
    what they name (its ExplicitSelection)."""
    try:
        from paraview.servermanager import vtkSMPropertyHelper
        collector_proxy = collector.get_source().SMProxy
        if collector_proxy is not None and collector_proxy.GetProperty("ExplicitSelection") is not None:
            vtkSMPropertyHelper(collector_proxy, "ExplicitSelection").Set(1)
            collector_proxy.UpdateVTKObjects()
    except Exception:
        pass
    return Selector(tree)


def _plumbing(server, active_data_source):
    """The render and state plumbing, the assembly index, the app's events
    and its one way to tell the reader: (scheduler, batcher, lifecycle,
    notifier)."""
    state, ctx = server.state, server.context
    # one render per dirty view, debounced continuous controls (layer S of
    # doc/dev/TARGET_ARCHITECTURE.md)
    scheduler = RenderScheduler(lambda: getattr(server.context, "multi_view", None))
    ctx.render_scheduler = scheduler
    # load_generation stamps every debounced callback; a new data load
    # increments it so stale callbacks no-op at fire time.
    ctx.load_generation = 0
    batcher = StateBatcher(server, generation=lambda: server.context.load_generation)
    ctx.state_batcher = batcher
    from fesviz.engine.blockscope.assembly_index import AssemblyIndex
    ctx.assembly_index = AssemblyIndex(active_data_source.output_collection)
    ctx.blockscope_scenes = {}  # view_id -> PdcScene
    # the application's events (app/core/lifecycle): a view closing, new
    # data — each family subscribes its own clean-up where it keeps its state
    from fesviz.app.core.lifecycle import Lifecycle
    lifecycle = Lifecycle()
    ctx.lifecycle = lifecycle
    # one way to tell the reader something (app/core/notifier)
    from fesviz.app.core.notifier import Notifier
    notifier = Notifier(state)
    ctx.notifier = notifier
    lifecycle.on("new_data", compare_dispatch.forget_reads)
    state.change("ui_loaded_rep_paths")(stats_supports.keep_read_locators)
    # data_load.run() invokes these engine lifecycle hooks; trame raises on an
    # unregistered controller call, so they are registered as no-ops.
    server.controller.on_data_loaded = lambda *a, **k: None
    server.controller.on_active_proxy_change = lambda *a, **k: None
    return scheduler, batcher, lifecycle, notifier


def _scene(state, ctx, tree, units):
    """The scene's single owners (app/scene): (activation, cards, eyes,
    selection, panel_trees, displays)."""
    # ONE writer of the active nodes, ONE rule for the card targets
    from fesviz.app.scene.activation import Activation
    activation = Activation(
        state, rep_path_of=lambda *a, **k: units.blocks.rep_path_of(*a, **k),
        qualifies=functools.partial(node_facts.card_qualifies, tree),
        loaded=lambda: list(state.ui_loaded_rep_paths or []),
        views=lambda: [view_id for view_id in list(getattr(ctx, "blockscope_scenes", None) or {})
                       if per_view_state.is_live(view_id)],
        kind_of=lambda path: node_facts.kind_of(tree, path),
        title_of=lambda path: node_facts.display_title(tree, path, ""))
    ctx.activation = activation
    # ONE writer of the open cards
    from fesviz.app.scene.cards import Cards
    from fesviz.app.views.tools_config import MODE_TOOLS
    cards = Cards(state, MODE_TOOLS)
    ctx.cards = cards
    # ONE writer of the eye sets: the explicit callers apply, the state
    # watcher of each view's tree runs only a set no pass has left
    from fesviz.app.scene.eyes import Eyes
    eyes = Eyes(state, lambda view_id, paths: units.eye_pass.run(view_id, paths),
                is_live=per_view_state.is_live, skip_echoes=True)
    ctx.eyes = eyes
    # the cells selected in the 3D views and the selection extracts, per view
    from fesviz.app.scene.selection import Selection
    selection = Selection()
    ctx.selection = selection
    # the panels whose tree follows the one grammar — checkbox = loaded,
    # common to every view; eye = in THIS view
    from fesviz.app.scene.panel_trees import PanelTrees
    panel_trees = PanelTrees()
    ctx.panel_trees = panel_trees
    # every display a view draws outside its composite, walked by the
    # vertical exaggeration, Represent By and the closing of a view
    from fesviz.app.scene.displays import Displays
    displays = Displays()
    ctx.displays = displays
    return activation, cards, eyes, selection, panel_trees, displays


def _seed_app_state(state):
    """The app-wide keys no unit owns, each set when the session has none.
    The `*_by_view` buckets are keyed by view id; the per-view keys
    (visible_paths__<vid>, active_path__<vid>, ...) are seeded as each view
    is made (app/views/per_view_state)."""
    seed = {
        "ui_open_tools_by_view": {},
        "ui_node_xml_by_view": {},
        "ui_color_arrays_by_view": {},
        "ui_active_array_by_view": {},
        "ui_active_colormap_by_view": {},
        "fespp_active_panel_id": "",
        "ui_crossplot_panels": [],   # the panel ids of the open cross-plots
        "ui_calc_panels": [],        # the (singleton) calculator panel id
        "ui_derived_props": [],      # DerivedStore.publish mirror
        "context_action": None,  # {action, path, n} from any render tree's menu
        # what a session file may keep of an OSDU / ETP connection — the
        # server and the dataspaces read, NEVER the token (it stays in the
        # credentials of units/osdu_etp, in memory, for the reconnect)
        "ui_etp_endpoint": {},
        "ui_etp_loaded_dataspaces": [],
        # Snackbars: amber for selection semantics (red for load errors:
        # units/epc_load).
        "empty_color_snackbar_visible": False,
        "empty_color_snackbar_text": "",
    }
    for key, initial in seed.items():
        if getattr(state, key, None) is None:
            setattr(state, key, initial)


def _scenario(core, view):
    """The headless harness's scenario, run once the server is ready when
    FESPP_SCENARIO names one. Its driver lives with the tests
    (tests/visual/runner/scenario.py): test-visual.ps1 injects it and names
    it in FESPP_SCENARIO_RUNNER — the product does not ship it."""
    scenario_path = os.environ.get("FESPP_SCENARIO")
    if not scenario_path:
        return
    runner_path = os.environ.get("FESPP_SCENARIO_RUNNER") or ""
    if not os.path.isfile(runner_path):
        print(f"[fespp] FESPP_SCENARIO is set but FESPP_SCENARIO_RUNNER"
              f" ({runner_path!r}) names no scenario driver: nothing runs", flush=True)
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location("fespp_scenario", runner_path)
    runner = importlib.util.module_from_spec(spec)
    sys.modules["fespp_scenario"] = runner
    spec.loader.exec_module(runner)
    core.controller.add("on_server_ready")(
        lambda **_state: runner.schedule(core.server, core.state, core.controller, core.tree, view, scenario_path))


# ---- the units, domain by domain, in the order they are made ---------------------------

def data_units(core, units):
    """The data: the assembly the trees are built from, the Import data door
    (an EPC, the OSDU tab and its dataspace explorer), the ticks of every
    tree and their stepped read, the blocks a node is read from and what the
    cards say of a node."""
    from fesviz.units.assembly import Assembly
    units.assembly = Assembly(core)
    # the app-wide keys after the assembly's: the first flush runs watchers in the order their keys were first set
    _seed_app_state(core.state)
    from fesviz.units.epc_load import EpcLoad
    units.epc_load = EpcLoad(core, publish_globe_offer=lambda *a, **k: units.globe.publish_availability(*a, **k),
                             refresh_assembly_xml=units.assembly.refresh_xml)
    from fesviz.units.osdu_etp import OsduEtp
    units.osdu_etp = OsduEtp(core, list_dataspaces=lambda *a, **k: units.dataspace_explorer.list_dataspaces(*a, **k),
                             say=lambda *a, **k: units.node_words.say(*a, **k))
    # the stepped read's state: the dataspace explorer reads it too
    progressive = {"gen": 0, "stop": False, "stepping": False, "expired": False, "lost": False,
                   "disconnected": False, "per_object": {}}
    from fesviz.units.osdu_explorer import OsduExplorer
    units.dataspace_explorer = OsduExplorer(
        core, osdu_etp=units.osdu_etp, progress=lambda *a, **k: units.stepped_read.progress(*a, **k),
        progressive=progressive, publish_lazy_read=units.assembly.publish_lazy_read)
    from fesviz.units.tick_question import TickQuestion
    units.tick_question = TickQuestion(
        core, is_object_path=lambda *a, **k: units.stepped_read.is_object_path(*a, **k), panel_reads=set(),
        prev_selected={"paths": []}, say=lambda *a, **k: units.node_words.say(*a, **k),
        set_selectors=lambda *a, **k: units.stepped_read.set_selectors(*a, **k))
    from fesviz.units.stepped_read import SteppedRead
    units.stepped_read = SteppedRead(
        core, apply_selection=units.tick_question.apply_selection,
        frame_first=lambda *a, **k: units.globe.frame_first(*a, **k), osdu_etp=units.osdu_etp,
        progressive=progressive, say=lambda *a, **k: units.node_words.say(*a, **k),
        set_selection=units.tick_question.set_selection)
    from fesviz.engine.blocks import Blocks
    units.blocks = Blocks(core, is_property_path=units.stepped_read.is_property_path,
                          real_idx_for=functools.partial(view_axes.real_for, core.state, core.tree))
    from fesviz.units.node_words import NodeWords
    units.node_words = NodeWords(
        core, blocks=units.blocks, derived_array_name=lambda *a, **k: units.formulas.derived_array_name(*a, **k),
        is_property_path=units.stepped_read.is_property_path)


def selection_units(core, units):
    """The cells picked and selected in the 3D views: a view's selection
    state, the heavy recomputes behind a view's bar, the formulas seen in
    3D, the session's own rows and the selection extracts, the picking and
    the cursor's readout; the XML explorer."""
    from fesviz.units.selection_state import SelectionState
    units.selection_state = SelectionState(
        core, publish_cell_counts=lambda *a, **k: units.session_rows.publish_cell_counts(*a, **k))
    from fesviz.units.heavy import Heavy
    units.heavy = Heavy(core)
    from fesviz.units.formulas import Formulas
    units.formulas = Formulas(core, blocks_for_rep=units.blocks.of_rep,
                              nav_note=lambda *a, **k: units.navigation.nav_note(*a, **k))
    from fesviz.units.session_rows import SessionRows
    units.session_rows = SessionRows(
        core, derived_forget=units.formulas.derived_forget, derived_values=units.formulas.derived_values,
        live_view_ids=units.formulas.live_view_ids, path_for_flat_index=units.selection_state.path_for_flat_index,
        pv_view_of=lambda *a, **k: units.navigation.pv_view_of(*a, **k), rep_path_of=units.blocks.rep_path_of)
    from fesviz.units.extracts import Extracts
    units.extracts = Extracts(
        core, derived_fanout=lambda *a, **k: units.calculator.derived_fanout(*a, **k),
        derived_forget=units.formulas.derived_forget, display_title=units.node_words.display_title,
        extract_cells=lambda *a, **k: units.picking.extract_cells(*a, **k),
        globe_scene=lambda *a, **k: units.globe.scene_of(*a, **k), live_view_ids=units.formulas.live_view_ids,
        nav_note=lambda *a, **k: units.navigation.nav_note(*a, **k),
        push_array_label=units.node_words.push_array_label,
        pv_view_of=lambda *a, **k: units.navigation.pv_view_of(*a, **k),
        refresh_calculator=lambda *a, **k: units.calculator.refresh_calculator(*a, **k),
        refresh_values=units.selection_state.refresh_values, rep_path_of=units.blocks.rep_path_of,
        session_rows=units.session_rows)
    from fesviz.units.picking import Picking
    units.picking = Picking(
        core, unhighlight_extracts=units.selection_state.unhighlight_extracts,
        clear_selection_of=units.selection_state.clear_selection_of,
        colormap_array_path=lambda *a, **k: units.colormap.array_path(*a, **k),
        display_title=units.node_words.display_title,
        drop_block_highlight=lambda *a, **k: units.rep_highlight.drop_block_highlight(*a, **k),
        globe_scene=lambda *a, **k: units.globe.scene_of(*a, **k), leaf_dataset=units.selection_state.leaf_dataset,
        locator_for=lambda *a, **k: units.cursor.locator_for(*a, **k),
        own_selection=units.selection_state.own_selection,
        path_for_flat_index=units.selection_state.path_for_flat_index,
        collection_flats=units.session_rows.collection_flats, pick_region=units.selection_state.pick_region,
        publish_cell_counts=units.session_rows.publish_cell_counts,
        refresh_values=units.selection_state.refresh_values, rep_path_of=units.blocks.rep_path_of,
        selection_ids=units.selection_state.selection_ids)
    from fesviz.units.cursor import Cursor
    units.cursor = Cursor(
        core, cell_ijk=units.picking.cell_ijk, cell_value_text=units.picking.cell_value_text,
        display_title=units.node_words.display_title, display_xy=units.selection_state.display_xy,
        globe_scene=lambda *a, **k: units.globe.scene_of(*a, **k), rep_path_of=units.blocks.rep_path_of,
        wellbore_title=units.picking.wellbore_title)
    from fesviz.units.xml_explorer import XmlExplorer
    units.xml_explorer = XmlExplorer(core)


def values_units(core, units):
    """The Values view: what lights cells in a view (its rows, "highlight
    where", the wells' cells), its table and its Map; an object's solid
    colour and opacity, in the Colormap card."""
    from fesviz.units.values_highlights import ValuesHighlights
    units.values_highlights = ValuesHighlights(
        core, blocks=units.blocks, clear_selection_of=units.selection_state.clear_selection_of,
        derived_array_name=units.formulas.derived_array_name,
        drop_block_highlight=lambda *a, **k: units.rep_highlight.drop_block_highlight(*a, **k),
        is_property_path=units.stepped_read.is_property_path, own_selection=units.selection_state.own_selection,
        publish_cell_counts=units.session_rows.publish_cell_counts, real_idx_for=units.blocks.real_idx_for,
        say_took=lambda *a, **k: units.property_slicer.say_took(*a, **k))
    from fesviz.units.values import Values
    # the first to read the colours the eyes drove, per view: the eye pass and the cards share its dict
    units.values = Values(
        core, blocks=units.blocks, derived_array_name=units.formulas.derived_array_name,
        derived_values=units.formulas.derived_values, eye_driven_colors={},
        is_property_path=units.stepped_read.is_property_path, real_idx_for=units.blocks.real_idx_for,
        refresh_values=units.selection_state.refresh_values, panel_tick_read=units.stepped_read.panel_tick_read,
        extract_cells=units.picking.extract_cells)
    from fesviz.units.values_map import ValuesMap
    units.values_map = ValuesMap(core, blocks=units.blocks)
    from fesviz.units.object_look import ObjectLook
    units.object_look = ObjectLook(core, rep_path_of=units.blocks.rep_path_of)


def view_units(core, units):
    """The views: the frames they push, the eye pass of a view, the Globe
    views and the per-view wiring (wire_view, the scene, the toolbar and the
    cards)."""
    from fesviz.units.frame_push import FramePush
    units.frame_push = FramePush(core)
    from fesviz.units.eye_pass import EyePass
    units.eye_pass = EyePass(
        core, codes_mask_sync=lambda *a, **k: units.slicers.codes_mask_sync(*a, **k),
        derived_array_name=units.formulas.derived_array_name, derived_gc=units.formulas.derived_gc,
        derived_rep_paths=lambda rep_path: node_facts.derived_rep_paths(
            core.tree, rep_path, core.state.ui_loaded_rep_paths),
        derived_resolved=units.formulas.derived_resolved, extract_colour=units.session_rows.extract_colour,
        eye_driven_colors=units.values.eye_driven_colors,
        frame_first=lambda *a, **k: units.globe.frame_first(*a, **k),
        globe_refresh_marks=lambda *a, **k: units.globe.refresh_marks(*a, **k),
        globe_scene=lambda *a, **k: units.globe.scene_of(*a, **k),
        loaded_content=lambda *a, **k: units.globe.loaded_content(*a, **k),
        property_label=units.node_words.property_label,
        publish_session_rows=units.session_rows.publish_session_rows,
        push_array_label=units.node_words.push_array_label,
        push_colormap_state=lambda *a, **k: units.colormap.push_colormap_state(*a, **k),
        push_timereal_state=lambda *a, **k: units.time_realization.push_timereal_state(*a, **k),
        real_idx_for=units.blocks.real_idx_for, refresh_values=units.selection_state.refresh_values,
        rep_path_of=units.blocks.rep_path_of, settle_isolate=lambda *a, **k: units.slicers.settle_isolate(*a, **k),
        sync_isolate_colour=lambda *a, **k: units.slicers.sync_isolate_colour(*a, **k),
        sync_panel_tree_eyes=lambda *a, **k: units.statistics_tree.sync_panel_tree_eyes(*a, **k))
    from fesviz.units.globe import Globe
    units.globe = Globe(core)
    from fesviz.units.view_wiring import ViewWiring
    units.view_wiring = ViewWiring(
        core, apply_cmap_nodes=lambda *a, **k: units.colormap.apply_cmap_nodes(*a, **k),
        axes_grid_titles=lambda *a, **k: units.navigation.axes_grid_titles(*a, **k),
        cursor_mode_off=lambda *a, **k: units.title_bar.cursor_mode_off(*a, **k),
        cursor_pos=units.cursor.cursor_pos, defer=units.heavy.defer, detect_crs=units.globe.detect_crs,
        push_array_label=units.node_words.push_array_label, push_card_arrays=units.node_words.push_card_arrays,
        push_colormap_state=lambda *a, **k: units.colormap.push_colormap_state(*a, **k),
        push_globe_state=units.globe.push_state,
        push_slicer_state=lambda *a, **k: units.slicers.push_slicer_state(*a, **k),
        push_threshold_note=lambda *a, **k: units.property_slicer.push_threshold_note(*a, **k),
        push_threshold_state=lambda *a, **k: units.property_slicer.push_threshold_state(*a, **k),
        push_volumetrics=lambda *a, **k: units.volumetrics.push_volumetrics(*a, **k),
        pv_view_of=lambda *a, **k: units.navigation.pv_view_of(*a, **k), rep_path_of=units.blocks.rep_path_of,
        selection_off=units.selection_state.selection_off,
        slicer_grid=lambda *a, **k: units.slicers.slicer_grid(*a, **k),
        threshold_isolate=lambda *a, **k: units.slicers.threshold_isolate(*a, **k))


def card_units(core, units):
    """The cards of a 3D view: the Colormap card, the title bar's hand and
    mouse, the Legends card and the exact colours; the slicers (a grid cut
    in one view) and their one card and player — the Geometry, Property and
    Time & Realizations slicers —; what a property is; depth or time."""
    from fesviz.units.colormap import Colormap
    units.colormap = Colormap(
        core, codes_mask_sync=lambda *a, **k: units.slicers.codes_mask_sync(*a, **k),
        eye_driven_colors=units.values.eye_driven_colors,
        hide_nan_grids=lambda *a, **k: units.slicers.hide_nan_grids(*a, **k),
        hide_nan_set=lambda *a, **k: units.slicers.hide_nan_set(*a, **k),
        is_property_path=units.stepped_read.is_property_path, property_label=units.node_words.property_label,
        push_array_label=units.node_words.push_array_label, real_idx_for=units.blocks.real_idx_for,
        refresh_compare=lambda *a, **k: units.statistics.refresh_compare(*a, **k),
        refresh_crossplot=lambda *a, **k: units.crossplot.refresh_crossplot(*a, **k),
        refresh_welllog=lambda *a, **k: units.welllog.refresh_welllog(*a, **k),
        rep_path_of=units.blocks.rep_path_of, set_tool_target=units.node_words.set_tool_target)
    from fesviz.units.title_bar import TitleBar
    units.title_bar = TitleBar(core, selection_off=units.selection_state.selection_off)
    from fesviz.units.legends import Legends
    units.legends = Legends(core, eye_driven_colors=units.values.eye_driven_colors,
                            push_if_moved=units.colormap.push_if_moved)
    from fesviz.units.exact_colours import ExactColours
    units.exact_colours = ExactColours(core, colormap=units.colormap, say=units.node_words.say)
    from fesviz.units.slicers import Slicers
    units.slicers = Slicers(core, isolatable=node_kinds.ISOLATABLE_KINDS, globe_scene=units.globe.scene_of,
                            push_grid_targets=units.node_words.push_grid_targets, slicer_armed=set(),
                            occupancy=units.session_rows.occupancy)
    from fesviz.units.slicer_player import SlicerPlayer
    units.slicer_player = SlicerPlayer(core, steps_of=lambda *a, **k: units.slicer_card.steps_of(*a, **k),
                                       play_step=lambda *a, **k: units.slicer_card.play_step(*a, **k))
    from fesviz.units.slicer_card import SlicerCard
    units.slicer_card = SlicerCard(core, player=units.slicer_player, rep_path_of=units.blocks.rep_path_of,
                                   rep_card_arrays=units.blocks.card_arrays)
    from fesviz.units.geometry_slicer import GeometrySlicer
    units.geometry_slicer = GeometrySlicer(
        core, card=units.slicer_card, blocks_for_rep=units.blocks.of_rep,
        ensure_isolate=units.slicers.ensure_isolate, push_slicer_state=units.slicers.push_slicer_state,
        rep_bounds=lambda *a, **k: units.navigation.rep_bounds(*a, **k), settle_isolate=units.slicers.settle_isolate)
    from fesviz.units.property_slicer import PropertySlicer
    units.property_slicer = PropertySlicer(
        core, card=units.slicer_card, axes_grid_scale=lambda *a, **k: units.navigation.axes_grid_scale(*a, **k),
        display_title=units.node_words.display_title, ensure_isolate=units.slicers.ensure_isolate,
        nav_blocked=lambda *a, **k: units.navigation.nav_blocked(*a, **k), occupancy=units.session_rows.occupancy,
        push_grid_targets=units.node_words.push_grid_targets,
        pv_view_of=lambda *a, **k: units.navigation.pv_view_of(*a, **k), rep_card_arrays=units.blocks.card_arrays,
        rep_path_of=units.blocks.rep_path_of, settle_isolate=units.slicers.settle_isolate,
        threshold_isolate=units.slicers.threshold_isolate, threshold_target=units.slicers.threshold_target)
    from fesviz.units.time_realization import TimeRealization
    units.time_realization = TimeRealization(
        core, card=units.slicer_card, drop_player=units.slicer_player.drop,
        refresh_player=units.slicer_player.refresh, eye_driven_colors=units.values.eye_driven_colors,
        on_eye_changed=units.eye_pass.on_eye_changed, push_colormap_state=units.colormap.push_colormap_state)
    from fesviz.units.property_types import PropertyTypes
    units.property_types = PropertyTypes(core)
    from fesviz.units.view_domain import ViewDomain
    units.view_domain = ViewDomain(core, detect_crs=units.globe.detect_crs,
                                   publish_lazy_read=units.assembly.publish_lazy_read,
                                   occupancy=units.session_rows.occupancy, ask=units.tick_question.ask)


def analysis_units(core, units):
    """The doors of the views and the views they open: the Log ↔ Grid view,
    the data health, the well log and its curves from a grid, the
    volumetrics and the Statistics view's cross-plot; the cards that follow
    the ticks; a representation lit whole from a right-click."""
    from fesviz.units.view_doors import ViewDoors
    units.view_doors = ViewDoors(core, panel_tick_read=units.stepped_read.panel_tick_read,
                                 refresh_welllog=lambda *a, **k: units.welllog.refresh_welllog(*a, **k),
                                 xml_open_from_path=units.xml_explorer.open_from_path)
    from fesviz.units.reconcile import Reconcile
    units.reconcile = Reconcile(core, defer=units.heavy.defer, display_title=units.node_words.display_title,
                                is_property_path=units.stepped_read.is_property_path,
                                panel_tick_read=units.stepped_read.panel_tick_read, say=units.node_words.say,
                                wellbore_of=lambda *a, **k: units.welllog.wellbore_of(*a, **k))
    from fesviz.units.data_health import DataHealth
    units.data_health = DataHealth(core, any_usable_crs=units.globe.any_usable_crs, defer=units.heavy.defer,
                                   display_title=units.node_words.display_title,
                                   node_title=units.node_words.node_title)
    from fesviz.units.ticked_cards import TickedCards
    units.ticked_cards = TickedCards(core, push_card_arrays=units.node_words.push_card_arrays,
                                     refresh_values=units.selection_state.refresh_values)
    from fesviz.units.welllog import WellLog
    units.welllog = WellLog(core, defer=units.heavy.defer, display_title=units.node_words.display_title,
                            panel_tick_read=units.stepped_read.panel_tick_read, say=units.node_words.say)
    from fesviz.units.log_sample import LogSample
    units.log_sample = LogSample(core, refresh_welllog=units.welllog.refresh_welllog)
    from fesviz.units.volumetrics import Volumetrics
    units.volumetrics = Volumetrics(core, display_title=units.node_words.display_title,
                                    globe_scene=units.globe.scene_of,
                                    pv_view_of=lambda *a, **k: units.navigation.pv_view_of(*a, **k),
                                    set_tool_target=units.node_words.set_tool_target,
                                    volumetrics_rep=units.view_wiring.volumetrics_rep)
    from fesviz.units.rep_highlight import RepHighlight
    units.rep_highlight = RepHighlight(
        core, clear_selection_of=units.selection_state.clear_selection_of,
        nav_note=lambda *a, **k: units.navigation.nav_note(*a, **k),
        own_selection=units.selection_state.own_selection,
        path_for_flat_index=units.selection_state.path_for_flat_index,
        publish_cell_counts=units.session_rows.publish_cell_counts,
        refresh_values=units.selection_state.refresh_values, rep_path_of=units.blocks.rep_path_of,
        row_of_rep=units.session_rows.row_of_rep, unhighlight_extracts=units.selection_state.unhighlight_extracts)
    from fesviz.units.crossplot import Crossplot
    units.crossplot = Crossplot(core, blocks_for_rep=units.blocks.of_rep, busy_flags=units.heavy.busy_flags,
                                defer=units.heavy.defer, record_selection=units.values_highlights.record_selection,
                                select_ids=units.values_highlights.select_ids)


def time_depth_units(core, units):
    """The time-depth law, edited in the Stratigraphy view and kept with the
    session, and the velocity model (its tree, its columns drawn in the
    views); the wells in a 3D view; the stratigraphic column; the facts that
    gate the top bar's panels."""
    from fesviz.units.time_depth import TimeDepthLaw
    from fesviz.engine import geo
    units.time_depth_law = TimeDepthLaw(
        core, data_bounds=lambda *a, **k: units.navigation.ticked_bounds(*a, **k), ask=units.tick_question.ask,
        defer=units.heavy.defer, axes=lambda: geo.axes_grid_titles(units.globe.detect_crs("depth", codeless=True)))
    from fesviz.units.time_depth_tree import TimeDepthTree
    units.time_depth_tree = TimeDepthTree(core)
    from fesviz.units.time_depth_pins import TimeDepthPins
    units.time_depth_pins = TimeDepthPins(core)
    from fesviz.units.log_tracks import LogTracks
    units.log_tracks = LogTracks(core)
    from fesviz.units.stratigraphy import Stratigraphy
    units.stratigraphy = Stratigraphy(core, defer=units.heavy.defer, etp_on=units.globe.etp_on)
    from fesviz.units.data_facts import DataFacts
    units.data_facts = DataFacts(core)


def navigation_units(core, units):
    """3D navigation: the Navigation card and the camera moves; the 3D
    view's right-click menu, the same actions as the tree's."""
    from fesviz.units.navigation import Navigation
    units.navigation = Navigation(core, blocks=units.blocks, leaf_dataset=units.selection_state.leaf_dataset)
    from fesviz.units.view_menu import ViewMenu
    units.view_menu = ViewMenu(
        core, colormap_array_path=units.colormap.array_path, display_title=units.node_words.display_title,
        globe_scene=units.globe.scene_of, ids_to_source=units.picking.ids_to_source,
        is_property_path=units.stepped_read.is_property_path, nav_note=units.navigation.nav_note,
        nothing_under=units.picking.nothing_under, path_for_flat_index=units.selection_state.path_for_flat_index,
        pick_region=units.selection_state.pick_region, pv_view_of=units.navigation.pv_view_of,
        rep_path_of=units.blocks.rep_path_of, selection_ids=units.selection_state.selection_ids,
        surface_fallback=units.picking.surface_fallback, xml_open_from_path=units.xml_explorer.open_from_path)


def statistics_units(core, units):
    """The derived-property calculator, its panel and its recipes; the
    Statistics view (its selection, kind tabs, matrix and charts) and its
    docked tree card, the eyes of the panels' trees."""
    from fesviz.units.calculator import Calculator
    units.calculator = Calculator(
        core, defer=units.heavy.defer, node_title=units.node_words.node_title,
        property_or_note=units.node_words.property_or_note,
        rebuild_compare_tree=lambda *a, **k: units.statistics.rebuild_compare_tree(*a, **k),
        refresh_crossplots=units.crossplot.refresh_all, say=units.node_words.say)
    from fesviz.units.statistics import Statistics
    units.statistics = Statistics(
        core, apply_selection=units.tick_question.apply_selection,
        compare_add=lambda *a, **k: units.statistics_tree.compare_add(*a, **k), defer=units.heavy.defer,
        drop_crossplot=units.crossplot.drop_crossplot, drop_xplot_figures=units.crossplot.drop_figures,
        drop_tick_question=units.tick_question.drop_tick_question, property_label=units.node_words.property_label,
        property_or_note=units.node_words.property_or_note, refresh_crossplot=units.crossplot.refresh_crossplot,
        register_crossplot=units.crossplot.register_crossplot,
        sync_compare_eyes=lambda *a, **k: units.statistics_tree.sync_compare_eyes(*a, **k))
    from fesviz.units.statistics_tree import StatisticsTree
    units.statistics_tree = StatisticsTree(core, statistics=units.statistics, ask_tick=units.tick_question.ask_tick,
                                           tree_tick=units.tick_question.tree_tick)


def reaction_units(core, units):
    """What a closing panel and a load set off, view by view; the trees'
    right-click menu."""
    from fesviz.units.panels import Panels
    units.panels = Panels(
        core, calc_keys=units.calculator.panel_keys, clear_selection_of=units.selection_state.clear_selection_of,
        close_compare_view=units.statistics.close_compare_view, crossplot_watched=units.crossplot.watched_keys,
        derived_gc=units.formulas.derived_gc, drop_block_highlight=units.rep_highlight.drop_block_highlight,
        forget_wiring=units.view_wiring.forget_wiring, slicer_armed=units.slicers.slicer_armed,
        volumetrics_by_view=units.volumetrics.by_view, xml_open_from_path=units.xml_explorer.open_from_path)
    from fesviz.units.load_reactions import LoadReactions
    units.load_reactions = LoadReactions(
        core, globe=units.globe, panel_reads=units.tick_question.panel_reads,
        progressive=units.stepped_read.progressive, push_slicer_state=units.slicers.push_slicer_state,
        push_threshold_state=units.property_slicer.push_threshold_state, rep_path_of=units.blocks.rep_path_of,
        view=core.ctx.render_view)
