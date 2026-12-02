"""What the cards and panels say about a tree node: its title on
screen, its rep, its blocks and their columns, the note when it
cannot be read, the arrays a card lists, the grid a card targets, the
active array's label; and `_say`, the one-line message to the reader.
"""
from fesviz.engine.tree import _GRID_GEOMETRY_KINDS
from fesviz.engine import node_facts
from fesviz.engine import repo_query
from fesviz.engine import row_object
from fesviz.engine import blocks as engine_blocks


def register(core, *, blocks, _derived_array_name, _is_property_path):
    """Wire the section's controllers and watchers; hands back what
    the rest of the app still calls (_block_column, _blocks_for_rep, _display_title, _geometry_columns, _node_blocks, _node_title, _property_label, _property_or_note, _push_active_array_label, _push_card_arrays, _push_grid_targets, _rep_path_of, _say, _set_tool_target, _ticked_arrays, _cell_points).
    `blocks` is the session's engine/blocks.Blocks, made in app/boot."""
    # the reads of the session's blocks (engine/blocks), under the names the
    # rest of the app calls
    _rep_path_of = blocks.rep_path_of
    _blocks_for_rep = blocks.of_rep
    _rep_card_arrays = blocks.card_arrays
    _node_blocks = blocks.of_view_node
    _ticked_arrays = blocks.ticked
    _geometry_columns = engine_blocks.geometry_columns
    _cell_points = engine_blocks.cell_points
    _block_column = engine_blocks.block_column
    # the shared services (app/core/context.Core)
    state = core.state
    ctx = core.ctx
    tree = core.tree
    active_data_source = core.active_data_source
    notifier = core.notifier
    eyes = core.eyes
    activation = core.activation

    def _display_title(path, fallback=""):
        """The name to SHOW for a node: a grid's geometry leaf by its grid
        folder (engine/node_facts.display_title)."""
        return node_facts.display_title(tree, path, fallback)

    def _property_label(path):
        """THE name of a property on screen — the colour bar, the Colormap
        card, a card's title bar: property_values.display_label (RESQML
        title, component read, unit). "" when the tree knows no title."""
        from fesviz.engine import property_values
        return property_values.display_label(state, tree, path)

    def _push_active_array_label(vid):
        """The Attributes card's "Colored by": the display name of the array
        colouring this view's active rep (the same text as the colour bar),
        "" when it is solid-coloured."""
        path = getattr(state, f"active_path__{vid}", "") or ""
        rep_path = _rep_path_of(path) if path else ""
        active = ""
        scene = (getattr(ctx, "blockscope_scenes", None) or {}).get(vid)
        if node_facts.is_derived(path):
            # a formula colours its grid's block while its eye is open:
            # named as its colour bar is then, nothing otherwise
            if path in eyes.get(vid):
                active = _derived_array_name(path)
        elif scene is not None and rep_path:
            sel = rep_path
            entry = scene.block_state.get(sel)
            if entry is not None:
                active = entry.label or entry.color_array or ""
        act_b = dict(state.ui_active_array_by_view or {})
        if act_b.get(vid, "") != active:
            act_b[vid] = active
            state.ui_active_array_by_view = act_b

    def _set_tool_target(vid, key, text):
        """What a tool card of `vid` acts on, named in its title bar
        ("Slicers · Geogrid"): `ui_tool_target__<vid>[tool key]`. With two
        grids loaded, a card that cuts "the active grid" without naming it
        cuts one at random as far as the reader can tell."""
        var = f"ui_tool_target__{vid}"
        cur = dict(getattr(state, var, None) or {})
        if cur.get(key, "") == (text or ""):
            return
        cur[key] = text or ""
        state[var] = cur

    def _push_grid_targets(vid):
        # each grid-scoped card names the representation it acts on
        # (app/scene/activation): the Slicers an IJK grid, the Thresholds
        # any isolatable one — an unstructured grid, a sub-representation
        # (04-verification D14)
        for tool in ("slicers", "thresholds"):
            # the Geometry slicer cuts the whole scene when no object is
            # picked or active (app/features/geometry_slicer, 29/10)
            pick = getattr(ctx, "geometry_target", None) if tool == "slicers" else None
            grid_path = pick(vid) if pick is not None else activation.target_of(vid, tool)
            if grid_path == "@scene":
                _set_tool_target(vid, tool, "Whole scene")
                continue
            _set_tool_target(vid, tool, _display_title(grid_path) if grid_path else "")
        # and the objects each slicer card can take, for its list (28/10)
        var = f"ui_tool_targets__{vid}"
        lists = {tool: [{"value": p, "label": _display_title(p) or p}
                        for p in activation.targets(vid, tool)]
                 for tool in ("slicers", "thresholds")}
        if (getattr(state, var, None) or {}) != lists:
            state[var] = lists
        _tell_slicers(vid)

    def _tell_slicers(vid):
        """The cards that list an object's properties (the Property slicer,
        app/features/property_slicer) read them again: a property ticked,
        another object active or picked."""
        for listener in getattr(ctx, "slicer_listeners", None) or ():
            listener(vid)

    def _say(text):
        """The session-wide snackbar — what no panel is there to carry (a
        gesture whose effect landed somewhere else, a refusal at the level
        of the application) — app/core/notifier."""
        notifier.say(text)

    def _property_or_note(path, what):
        """True when `path` carries values; otherwise say through the
        snackbar why nothing opened. Every door reaches the panels through
        the controllers, so the refusal belongs there and not in a menu."""
        if _is_property_path(path):
            return True
        _say(
            f"{_refused_node_name(path)} is not a property — {what} needs one.")
        return False

    def _refused_node_name(path):
        """The node a refusal names, in the tree's own words: the properties
        folder and the geometry leaf of a grid are named as such, with their
        grid. `_display_title` alone would call both by the grid, and answer
        a click on the "properties" row with "Geogrid is not a property"."""
        nid = tree.find_node_id(path) if path else None
        if nid is None:
            return (path or "").rsplit("/", 1)[-1] or "That node"
        kind = tree.find_type(nid) or ""
        grid = _display_title(path, "")
        if kind == "PropertiesFolder":
            return (f"The properties folder of {grid}" if grid
                    else "The properties folder")
        if "/_propsfolder_" in (path or "") and kind in _GRID_GEOMETRY_KINDS:
            return f"The geometry of {grid}" if grid else "The geometry"
        return tree.find_title(nid) or grid or "That node"

    def _node_title(path):
        """The node's own title — a property's name (engine/node_facts).
        `_display_title` is for a grid's geometry leaf: it names any path
        under a properties folder by the grid."""
        return node_facts.title_of(tree, path)

    # XML of a tree node (Attributes card), read through the reader's query
    # channel. Cached per uuid, and cleared when the assembly tag changes (a
    # new file or dataspace).
    _xml_cache = {}


    def _node_xml_pretty(path):
        """The node's XML as fesapi holds it — through the reader's query
        channel, so it is the same over EPC and ETP, and a partial node
        renders its `<PartialObject>` marker instead of a blank card."""
        if not path:
            return ""
        # the object the row leads to: itself, the grid of a grid folder,
        # the TimeSeries of a series row, the completion of a perforation;
        # a realization group has none and the card shows no XML part.
        # NOT lower-cased: fesapi's lookup is an exact map find (the C++
        # case-folds itself); the zip fallback folds on its own side
        uuid = row_object.uuid_of(path.rsplit("/", 1)[-1])
        if not uuid:
            return ""
        src = active_data_source.get_source()
        try:
            t = repo_query.tag(src)
        except Exception:
            t = 0
        # one cache per assembly tag: a second dataspace or a new file must
        # not serve the previous session's XML for the same uuid
        if _xml_cache.get("__tag__") != t:
            _xml_cache.clear()
            _xml_cache["__tag__"] = t
        if uuid in _xml_cache:
            return _xml_cache[uuid]
        try:
            text = repo_query.object_xml(src, uuid, cache_tag=t)
        except repo_query.ChannelMissing:
            text = ""
        except Exception as exc:
            print("[fespp] object xml error:", exc, flush=True)
            text = ""
        _xml_cache[uuid] = text
        return text

    def _push_card_arrays(vid, path):
        """The properties THIS view's Thresholds card offers: the arrays of
        the active node's rep that are ticked in the tree. Called when the
        active node changes and when a property is ticked or unticked."""
        arrays = _rep_card_arrays(_rep_path_of(path) if path else "")
        buckets = dict(state.ui_color_arrays_by_view or {})
        if buckets.get(vid) != arrays:
            buckets[vid] = arrays
            state.ui_color_arrays_by_view = buckets
        _tell_slicers(vid)

    # ------------------------------------------------------------------
    return (_block_column, _blocks_for_rep, _display_title, _geometry_columns, _node_blocks, _node_title, _property_label, _property_or_note, _push_active_array_label, _push_card_arrays, _push_grid_targets, _rep_path_of, _say, _set_tool_target, _ticked_arrays, _cell_points, _rep_card_arrays)
