"""An object's own look in a 3D view (the PO, 03/11): its solid colour —
what it is drawn in when no property paints it, the colour its tree chip
wears — and two opacities of the whole object: the one it is drawn at in
that colour, the one it is drawn at while a property paints it (the
colormap's opacities are per colour). Shown and set in the Colormap card,
on the view's active node; the tree's colour chip opens that card on its
object.

The colour is the session's (`solid_color_by_rep`, "#rrggbbaa", the chips
read it), drawn in every view; the opacities are the view's
(PdcScene.BlockEntry.solid_opacity and .opacity, the one in use projected as
BlockOpacities).

State:   ``ui_object_look__<vid>`` = {path, label, node ("geometry" |
         "property": what the active node is — the card shows the colour
         and the opacity on a geometry, the opacity and the colormap on a
         property), color ("#rrggbb"), painted (a property paints it: the
         colour shows where it does not), opacity (of the solid colour on a
         geometry, under a property on a property)} | {}.
Gestures: ``controller.object_color(hex, vid)``, ``controller.object_opacity(value, vid)``.
Hooks:   ``ctx.object_look_publish(vid)``.
"""
from fesviz.engine import data_facts, node_facts
from fesviz.units.base import Unit


class ObjectLook(Unit):
    """The server side of the active object's own look in the Colormap card
    of a 3D view (the widget `fesviz_colormap`, mounted by
    app/views/tools_config): its solid colour and its two opacities.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree and the render scheduler. The rest is
    named:

    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers).

    The Colormap card, a session and the assistant call it through `ctx`:
    `object_look_publish`, `object_set_color`, `object_set_opacity`,
    `object_opacities`."""

    controllers = ("object_color", "object_opacity")
    # per view: the active object's own colour and opacity, as the card shows them
    owned_keys = {"ui_object_look__": None}

    def __init__(self, core, *, rep_path_of):
        self.scheduler = core.scheduler
        self.rep_path_of = rep_path_of
        super().__init__(core)
        # the colours set in this session, {rep_path: "#rrggbb"}: what a session file keeps
        self.state.ui_object_colors = {}
        self.ctx.object_look_publish = self.publish_look
        self.ctx.object_set_color = self.set_color
        self.ctx.object_set_opacity = self.set_opacity
        self.ctx.object_opacities = self.opacities

    # ---- what the active node draws -----------------------------------------------------

    def _kind(self, path):
        """The tree's kind of the node `path` ("" for none)."""
        return node_facts.kind_of(self.tree, path) if path else ""

    def _scenes(self):
        """{view: its scene} of the views drawn (engine/blockscope)."""
        return getattr(self.ctx, "blockscope_scenes", None) or {}

    def _drawn(self, scene, rep_path, path):
        """What the view draws for the active node `path` of the
        representation `rep_path`: `rep_path` itself — or, a log frame
        drawing nothing of its own, the channel `path` is, else the one
        channel its eye shows ("" when none)."""
        if self._kind(rep_path) not in data_facts.LOG_PARENTS:
            return rep_path
        if path != rep_path:
            return path
        entries = scene.block_state.items() if scene is not None else ()
        return next((selector for selector, entry in entries
                     if entry.visible and selector.startswith(rep_path + "/")), "")

    def _target(self, view_id):
        """(path, its scene entry) of what the active node of `view_id`
        draws, a loaded representation (`_drawn`); ("", None) otherwise."""
        path = getattr(self.state, f"active_path__{view_id}", None) or ""
        rep_path = self.rep_path_of(path) if path else ""
        if not rep_path or rep_path not in (getattr(self.state, "ui_loaded_rep_paths", None) or ()):
            return "", None
        scene = self._scenes().get(view_id)
        rep_path = self._drawn(scene, rep_path, path)
        return rep_path, (scene.block_state.get(rep_path) if rep_path and scene is not None else None)

    def _node_kind(self, view_id):
        """"property" when the active node of `view_id` shows values — a
        property, or a log frame, drawn through its channel alone — else
        "geometry" (the representation, its geometry node)."""
        kind = self._kind(getattr(self.state, f"active_path__{view_id}", None) or "")
        return "property" if node_facts.is_property_kind(kind) or kind in data_facts.LOG_PARENTS else "geometry"

    def publish_look(self, view_id):
        """The card's look of the active object of `view_id`
        (`ui_object_look__<view>`), written when it moved."""
        view_id = str(view_id)
        rep_path, entry = self._target(view_id)
        look = {}
        if rep_path:
            node_id = self.tree.find_node_id(rep_path)
            color = str((getattr(self.state, "solid_color_by_rep", None) or {}).get(rep_path) or "#cccccc")[:7]
            kind = self._node_kind(view_id)
            label = (self.tree.find_rep_title(node_id) if node_id is not None else "") or rep_path.rsplit("/", 1)[-1]
            look = {"path": rep_path, "label": label, "node": kind, "color": color,
                    "painted": bool(entry is not None and entry.color_array), "opacity": _opacity_of(entry, kind)}
        if look != (getattr(self.state, f"ui_object_look__{view_id}", None) or {}):
            self.state[f"ui_object_look__{view_id}"] = look

    # ---- the colour and the opacities -----------------------------------------------------

    def set_color(self, rep_path, color):
        """`rep_path` drawn in `color` ("#rrggbb") where no property paints
        it, in every view; its tree chip follows. False when refused."""
        color = str(color or "")
        if not rep_path or len(color) < 7 or not color.startswith("#"):
            print(f"[fespp] object colour: refused {color!r} on {rep_path!r}", flush=True)
            return False
        colors = dict(getattr(self.state, "solid_color_by_rep", None) or {})
        alpha = str(colors.get(rep_path) or "")[7:9] or "ff"
        colors[rep_path] = color[:7] + alpha
        self.state.solid_color_by_rep = colors
        changed = dict(getattr(self.state, "ui_object_colors", None) or {})
        changed[rep_path] = color[:7]
        self.state.ui_object_colors = changed
        rgb = tuple(int(color[at:at + 2], 16) / 255.0 for at in (1, 3, 5))
        for view_id, scene in list(self._scenes().items()):
            entry = scene.block_state.get(rep_path) if scene is not None else None
            if entry is not None:
                entry.solid_rgb = rgb
                scene.reconcile()
                self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()
        print(f"[fespp] journal object colour: {rep_path} {color[:7]}", flush=True)
        return True

    def set_opacity(self, view_id, rep_path, value, solid=False):
        """The whole of `rep_path` at `value` (0..1) in view `view_id`, in
        its solid colour or (`solid` False) under a property. False when
        refused (nothing drawn there)."""
        try:
            opacity = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            print(f"[fespp] object opacity ({view_id}): refused {value!r}", flush=True)
            return False
        scene = self._scenes().get(str(view_id))
        entry = scene.ensure_entry(rep_path) if scene is not None and rep_path else None
        if entry is None:
            print(f"[fespp] object opacity ({view_id}): no object drawn to set it on", flush=True)
            return False
        setattr(entry, "solid_opacity" if solid else "opacity", opacity)
        scene.reconcile()
        self.scheduler.mark_dirty(str(view_id))
        self.scheduler.flush()
        return True

    def opacities(self, view_id, solid=False):
        """{rep_path: opacity} of the objects of `view_id` not wholly opaque, in
        their solid colour or under a property: what a session keeps of the
        view."""
        scene = self._scenes().get(str(view_id))
        if scene is None:
            return {}
        attribute = "solid_opacity" if solid else "opacity"
        return {selector: float(getattr(entry, attribute)) for selector, entry in scene.block_state.items()
                if getattr(entry, attribute) is not None and getattr(entry, attribute) < 0.999}

    # ---- what the card calls --------------------------------------------------------------

    def object_color(self, color, view_id):
        """The card's colour of the active object of `view_id`."""
        view_id = str(view_id or "")
        rep_path, _entry = self._target(view_id)
        if self.set_color(rep_path, color):
            self.publish_look(view_id)

    def object_opacity(self, value, view_id):
        """The card's opacity of the active object of `view_id`: of its solid
        colour on a geometry node, under the property on a property node."""
        view_id = str(view_id or "")
        rep_path, _entry = self._target(view_id)
        if self.set_opacity(view_id, rep_path, value, solid=self._node_kind(view_id) != "property"):
            self.publish_look(view_id)


def _opacity_of(entry, kind):
    """The opacity the card shows of a scene entry: under a property on a
    property node, of the solid colour on a geometry; 1 with no entry."""
    if entry is None:
        return 1.0
    opacity = entry.opacity if kind == "property" else entry.solid_opacity
    return float(opacity) if opacity is not None else 1.0
