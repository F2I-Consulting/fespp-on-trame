"""Exact colours, the shading toggle of a 3D view's title bar — with the
Legends card's rows and the view's colour bar opening the Colormap card on
their table, and that card's rescales over the data, around zero, over the
time steps and over the realizations.

Shading lights a coloured surface: the same value reads darker on a face
turned away from the light, i.e. another colour than the legend says.
"Exact colours" puts every representation of the view in pure ambient
(Ambient 1, Diffuse 0, Specular 0): what is drawn is the table's colour.
Shaded (ParaView's 0 / 1 / 0) by default — the relief of faults and horizons
reads through it."""
import re
from functools import partial

from paraview import simple as pvsimple

from fesviz.app.views import per_view_state
from fesviz.engine.utils.color_palette import DIVERGING_PRESET
from fesviz.units.base import Unit

#: (Ambient, Diffuse, Specular) of a representation in exact colours (True) or shaded (False)
LIGHTING = {True: (1.0, 0.0, 0.0), False: (0.0, 1.0, 0.0)}


class ExactColours(Unit):
    """The server side of the exact colours switch of a 3D view's title bar
    (the widget `fesviz_title3dview`, mounted by app/views/render_panel), of
    the rows of the Legends card and the click on the view's colour bar
    (app/views/view_panel), and of the Colormap card's rescales
    (app/views/tools_config).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the sources, the render scheduler, the active
    nodes, the cards, the app's events and the multi-view. The rest is named:

    - `colormap`: the Colormap card, whose table the legends open and the rescales act on (units/colormap);
    - `say(text)`: a word in the session's snackbar (app/features/node_helpers).
    """

    # what the title bar, the Legends card, the colour bar and the Colormap card call
    controllers = ("set_flat_colors", "legend_pick", "legend_open", "cmap_rescale")
    events = (("view_closed", "_forget_lit"),)
    # per view: in exact colours (True) or shaded
    owned_keys = {"ui_flat_colors__": None}

    def __init__(self, core, *, colormap, say):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.cards = core.cards
        self.colormap = colormap
        self.say = say
        # view -> (the view's mode, the ids of the representations put in it)
        self.lit = {}
        super().__init__(core)
        self.scheduler.add_flush_listener(self._apply_flat_colors)

    # ---- exact colours ----------------------------------------------------------------

    def set_flat_colors(self, view_id, on):
        """The title bar's toggle: this view in exact colours (no shading)
        or shaded."""
        view_id = str(view_id or "")
        if not per_view_state.is_live(view_id):
            return
        self.state[f"ui_flat_colors__{view_id}"] = bool(on)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _apply_flat_colors(self, view_ids):
        """Before a view is drawn: every representation that takes light —
        the composite, the grid crops and thresholds, a well's labels have
        none — in the view's mode. A representation done once is left
        alone until the mode flips (a new one, an isolate's display after
        the toggle, is done when it appears), and the properties are read
        on the proxies themselves: listing a view's representations and
        reading two properties through paraview.simple's wrappers cost
        25 ms a draw with twelve wells shown, and a cut scene draws at
        every move of the hand (29/10)."""
        multi_view = self.multi_view()
        for view_id in view_ids:
            pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
            if pv_view is None or not per_view_state.is_live(view_id):
                continue
            flat = bool(getattr(self.state, f"ui_flat_colors__{view_id}", False))
            mode, done = self.lit.get(view_id) or (None, set())
            if mode != flat:
                done = set()
            seen = set()
            representations = pv_view.SMProxy.GetProperty("Representations")
            for index in range(representations.GetNumberOfProxies() if representations is not None else 0):
                representation = representations.GetProxy(index)
                if representation is None:
                    continue
                global_id = representation.GetGlobalIDAsString()
                seen.add(global_id)
                if global_id not in done and _light(representation, LIGHTING[flat], view_id):
                    done.add(global_id)
            self.lit[view_id] = (flat, done & seen)

    def _forget_lit(self, vid):
        """A closed view's representations go with it (`vid`: the name the
        event gives the view)."""
        self.lit.pop(vid, None)

    # ---- the legends' doors to the Colormap card --------------------------------------

    def _scene_of(self, view_id):
        """The view's scene (engine/blockscope), None before it exists."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def legend_pick(self, key, view_id, open_card=False):
        """A row of the Legends card: its table becomes the one the Colormap
        card edits — the view's active tree node moves to the property that
        paints it, as a click on that node would — and so the view's one
        bar (`_on_active` re-projects the card, open or not, and draws the
        view). `open_card`: the card opens on it."""
        view_id = str(view_id or "")
        scene = self._scene_of(view_id)
        if scene is None or not key:
            return
        table = next((table for table in scene.legend_tables()[0] if table["key"] == key), None)
        path = self.colormap.table_path(view_id, table) if table is not None else ""
        if not path:
            self.say("That legend no longer colors this view.")
            return
        self.activation.activate(view_id, path)
        if open_card:
            self.cards.open(view_id, "colormap")

    def legend_open(self, view_id):
        """A click on the view's colour bar: the Colormap card opens on its table."""
        view_id = str(view_id or "")
        scene = self._scene_of(view_id)
        if scene is not None:
            self.legend_pick(scene.legend_tables()[1], view_id, open_card=True)

    # ---- the Colormap card's rescales -------------------------------------------------

    def cmap_rescale(self, mode, view_id):
        """The Colormap card's table rescaled: "data" to the values shown
        (not pinned); "symmetric" or "diverging" around zero; "time" over
        every time step, "mr" over every realization, "all" over both."""
        target = self.colormap.target(view_id)
        if target is None:
            return
        name, assoc, _path, _scene = target
        if mode == "data":
            data_range = self.colormap.data_range(name, assoc)
            if data_range is not None:
                self.colormap.apply_range(view_id, data_range[0], data_range[1], pin=False)
            return
        if mode in ("symmetric", "diverging"):
            self._around_zero(mode, view_id, name, assoc)
            return
        if mode in ("time", "all"):
            # 'all' unions the realizations at every step too
            per_step = (partial(self._realizations_range, view_id, name, assoc) if mode == "all"
                        else partial(self.colormap.data_range, name, assoc))
            found = self._range_over_time(per_step)
        elif mode == "mr":
            found = self._realizations_range(view_id, name, assoc)
        else:
            return
        if found is not None and found[0] <= found[1] and found[0] != float("inf"):
            self.colormap.apply_range(view_id, found[0], found[1], pin=True)

    def _around_zero(self, mode, view_id, name, assoc):
        """[-m, +m] around zero, m the largest magnitude of the data: a
        difference then reads a rise and a drop on the same scale;
        "diverging" first applies the diverging preset."""
        note = ""
        lut, _pwf = self.colormap.tables_of(view_id, name)
        if lut is not None and int(getattr(lut, "UseLogScale", 0) or 0):
            # a log scale has no zero: the range would be rewritten
            # to a positive one behind the user's back
            self.colormap.done(view_id, note="log scale: no range symmetric around 0"
                                             " — untick Log first")
            return
        if mode == "diverging":
            note = self._diverging_preset(view_id)
        data_range = self.colormap.data_range(name, assoc)
        magnitude = max(abs(data_range[0]), abs(data_range[1])) if data_range is not None else 0.0
        if magnitude > 0:
            self.colormap.apply_range(view_id, -magnitude, magnitude, pin=True, note=note)
            return
        why = (f"the data range of {name} could not be read: no symmetric"
               " range applied" if data_range is None
               else "every value is 0: no symmetric range to apply")
        self.colormap.done(view_id, note=(note + "; " if note else "") + why)

    def _diverging_preset(self, view_id):
        """The diverging preset on the card's table; what the card says when
        this ParaView lacks it, "" otherwise."""
        presets = list(getattr(self.state, "ui_colormap_presets", None) or [])
        # the list is seeded when a Colormap card is first built;
        # before that the preset is simply tried
        if not presets or DIVERGING_PRESET in presets:
            self.colormap.cmap_preset(DIVERGING_PRESET, view_id)
            return ""
        return (f"'{DIVERGING_PRESET}' is not among this ParaView's"
                " presets: the symmetric range is applied alone")

    def _realizations_range(self, view_id, name, assoc):
        """(low, high) over every realization array of the property loaded
        on the source: '<base>' and '<base>_real_<n>' (FESPP names the
        realizations of an MR property that way — ParaView itself has no
        realization notion, so this is a plain array-name sweep); None when
        no such array has a range."""
        base = re.sub(r"_real_\d+$", "", name)
        low, high = float("inf"), float("-inf")
        try:
            information = self.active_data_source.get_source().GetDataInformation()
            arrays = (information.GetPointDataInformation() if assoc == "POINTS"
                      else information.GetCellDataInformation())
            for index in range(arrays.GetNumberOfArrays()):
                array = arrays.GetArrayInformation(index)
                array_name = array.GetName() if array is not None else ""
                if array_name == base or array_name.startswith(base + "_real_"):
                    found = array.GetComponentRange(-1)
                    if found is not None and found[0] <= found[1]:
                        low, high = min(low, found[0]), max(high, found[1])
        except Exception as exc:
            print(f"[fespp] cmap mr rescale error ({view_id}):", exc,
                  flush=True)
        return (low, high) if low <= high else None

    def _range_over_time(self, per_step):
        """(low, high) of `per_step()` over EVERY time step — the source is
        stepped through the time keeper's values and restored (as the stats
        do); one pipeline update per step. `per_step()` alone without time
        steps; None without a time keeper."""
        try:
            keeper = pvsimple.GetTimeKeeper()
            steps = list(keeper.TimestepValues or [])
            source = self.active_data_source.get_source()
            saved = float(keeper.Time)
        except Exception:
            return None
        if not steps:
            return per_step()
        low, high = float("inf"), float("-inf")
        try:
            for step in steps:
                source.UpdatePipeline(float(step))
                found = per_step()
                if found is not None:
                    low, high = min(low, found[0]), max(high, found[1])
        finally:
            try:
                source.UpdatePipeline(saved)
            except Exception:
                pass
        return low, high


def _light(representation, lighting, view_id):
    """`representation` of the view `view_id` lit as `lighting` ((ambient,
    diffuse, specular)): True once done — one that takes no light too —,
    False when ParaView refused (said)."""
    ambient = representation.GetProperty("Ambient")
    if ambient is None:
        return True
    try:
        diffuse, specular = representation.GetProperty("Diffuse"), representation.GetProperty("Specular")
        if ambient.GetElement(0) != lighting[0] or diffuse.GetElement(0) != lighting[1]:
            ambient.SetElement(0, lighting[0])
            diffuse.SetElement(0, lighting[1])
            if specular is not None:
                specular.SetElement(0, lighting[2])
            representation.UpdateVTKObjects()
        return True
    except Exception as exc:
        print(f"[fespp] exact colors ({view_id}):", exc, flush=True)
        return False
