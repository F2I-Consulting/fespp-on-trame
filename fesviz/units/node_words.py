"""What the cards and panels say about a tree node: its title on screen, a
property's name, the array colouring a view's active node, what a tool card
acts on and the objects it can take, the arrays a card lists, the note when a
node carries no values; and `say`, the one-line message to the reader."""
from fesviz.engine import node_facts
from fesviz.engine import property_values
from fesviz.engine.tree import _GRID_GEOMETRY_KINDS
from fesviz.units.base import Unit


class NodeWords(Unit):
    """What the cards and panels say about a tree node, for every unit that
    names one: the title bar of the tool cards (`ui_tool_target__<vid>`,
    app/views/view_panel) and the objects their list offers
    (`ui_tool_targets__<vid>`, units/slicer_card).

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the tree, the notifier, the eyes and the active nodes. The rest is
    named:

    - `blocks`: the datasets and arrays of the session's nodes (engine/blocks.Blocks, made in app/boot);
    - `derived_array_name(path)`: a formula's name on screen, "ƒ name" (units/formulas);
    - `is_property_path(path)`: whether a node carries values (app/features/stepped_read).
    """

    # per view: what each tool card acts on, and the objects its list offers
    owned_keys = {"ui_tool_target__": None, "ui_tool_targets__": None}

    def __init__(self, core, *, blocks, derived_array_name, is_property_path):
        self.notifier = core.notifier
        self.eyes = core.eyes
        self.activation = core.activation
        self.blocks = blocks
        self.derived_array_name = derived_array_name
        self.is_property_path = is_property_path
        super().__init__(core)

    # ---- the names ---------------------------------------------------------------

    def display_title(self, path, fallback=""):
        """The name to SHOW for a node: a grid's geometry leaf by its grid
        folder (engine/node_facts.display_title)."""
        return node_facts.display_title(self.tree, path, fallback)

    def node_title(self, path):
        """The node's own title — a property's name (engine/node_facts).
        `display_title` is for a grid's geometry leaf: it names any path
        under a properties folder by the grid."""
        return node_facts.title_of(self.tree, path)

    def property_label(self, path):
        """THE name of a property on screen — the colour bar, the Colormap
        card, a card's title bar: property_values.display_label (RESQML
        title, component read, unit). "" when the tree knows no title."""
        return property_values.display_label(self.state, self.tree, path)

    # ---- what the cards show ---------------------------------------------------------

    def push_array_label(self, view_id):
        """The Attributes card's "Colored by": the display name of the array
        colouring this view's active rep (the same text as the colour bar),
        "" when it is solid-coloured."""
        path = getattr(self.state, f"active_path__{view_id}", "") or ""
        rep_path = self.blocks.rep_path_of(path) if path else ""
        active = ""
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        if node_facts.is_derived(path):
            # a formula colours its grid's block while its eye is open:
            # named as its colour bar is then, nothing otherwise
            if path in self.eyes.get(view_id):
                active = self.derived_array_name(path)
        elif scene is not None and rep_path:
            entry = scene.block_state.get(rep_path)
            if entry is not None:
                active = entry.label or entry.color_array or ""
        active_by_view = dict(self.state.ui_active_array_by_view or {})
        if active_by_view.get(view_id, "") != active:
            active_by_view[view_id] = active
            self.state.ui_active_array_by_view = active_by_view

    def set_tool_target(self, view_id, key, text):
        """What a tool card of `view_id` acts on, named in its title bar
        ("Slicers · Geogrid"): `ui_tool_target__<vid>[tool key]`. With two
        grids loaded, a card that cuts "the active grid" without naming it
        cuts one at random as far as the reader can tell."""
        name = f"ui_tool_target__{view_id}"
        targets = dict(getattr(self.state, name, None) or {})
        if targets.get(key, "") == (text or ""):
            return
        targets[key] = text or ""
        self.state[name] = targets

    def push_grid_targets(self, view_id):
        """Each grid-scoped card names the representation it acts on
        (app/scene/activation): the Slicers an IJK grid, the Thresholds any
        isolatable one — an unstructured grid, a sub-representation
        (04-verification D14) —, and the objects each card can take."""
        for tool in ("slicers", "thresholds"):
            # the Geometry slicer cuts the whole scene when no object is
            # picked or active (units/geometry_slicer, 29/10)
            pick = getattr(self.ctx, "geometry_target", None) if tool == "slicers" else None
            grid_path = pick(view_id) if pick is not None else self.activation.target_of(view_id, tool)
            if grid_path == "@scene":
                self.set_tool_target(view_id, tool, "Whole scene")
                continue
            self.set_tool_target(view_id, tool, self.display_title(grid_path) if grid_path else "")
        # and the objects each slicer card can take, for its list (28/10)
        name = f"ui_tool_targets__{view_id}"
        lists = {tool: [{"value": path, "label": self.display_title(path) or path}
                        for path in self.activation.targets(view_id, tool)]
                 for tool in ("slicers", "thresholds")}
        if (getattr(self.state, name, None) or {}) != lists:
            self.state[name] = lists
        self._tell_slicers(view_id)

    def push_card_arrays(self, view_id, path):
        """The properties THIS view's Thresholds card offers: the arrays of
        the active node's rep that are ticked in the tree. Called when the
        active node changes and when a property is ticked or unticked."""
        arrays = self.blocks.card_arrays(self.blocks.rep_path_of(path) if path else "")
        arrays_by_view = dict(self.state.ui_color_arrays_by_view or {})
        if arrays_by_view.get(view_id) != arrays:
            arrays_by_view[view_id] = arrays
            self.state.ui_color_arrays_by_view = arrays_by_view
        self._tell_slicers(view_id)

    def _tell_slicers(self, view_id):
        """The cards that list an object's properties (the Property slicer,
        units/property_slicer) read them again: a property ticked, another
        object active or picked."""
        for listener in getattr(self.ctx, "slicer_listeners", None) or ():
            listener(view_id)

    # ---- what the reader is told -------------------------------------------------------

    def say(self, text):
        """The session-wide snackbar — what no panel is there to carry (a
        gesture whose effect landed somewhere else, a refusal at the level
        of the application) — app/core/notifier."""
        self.notifier.say(text)

    def property_or_note(self, path, what):
        """True when `path` carries values; otherwise say through the
        snackbar why nothing opened. Every door reaches the panels through
        the controllers, so the refusal belongs there and not in a menu."""
        if self.is_property_path(path):
            return True
        self.say(f"{self._refused_node_name(path)} is not a property — {what} needs one.")
        return False

    def _refused_node_name(self, path):
        """The node a refusal names, in the tree's own words: the properties
        folder and the geometry leaf of a grid are named as such, with their
        grid. `display_title` alone would call both by the grid, and answer
        a click on the "properties" row with "Geogrid is not a property"."""
        node_id = self.tree.find_node_id(path) if path else None
        if node_id is None:
            return (path or "").rsplit("/", 1)[-1] or "That node"
        kind = self.tree.find_type(node_id) or ""
        grid = self.display_title(path, "")
        if kind == "PropertiesFolder":
            return f"The properties folder of {grid}" if grid else "The properties folder"
        if "/_propsfolder_" in (path or "") and kind in _GRID_GEOMETRY_KINDS:
            return f"The geometry of {grid}" if grid else "The geometry"
        return self.tree.find_title(node_id) or grid or "That node"
