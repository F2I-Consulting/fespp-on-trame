"""The time and the realizations a 3D view shows, and the Time &
Realizations card that asks for them as the shared slicer card (the PO,
29/10: "the TS / MR / vector player should go and take the slicer: a cut of
one point = the time step, the realization's index, the vector's
component"; units/slicer_card does the gestures, units/slicer_player the
play, looping or not — the same card as the Geometry and Property slicers).

The view's time is its own (view.ViewTime — this view alone, no TimeKeeper
write); the realization of each multi-realization property is per (view,
property), rendered through the '<name>_real_<idx>' array (engine/view_axes).
The controllers `time_index`, `time_speed`, `time_play` and
`set_realization` serve the assistant and a session read back, and the
state `ui_timereal__<vid>` the assistant.

The card's subjects are what the view can step through: the time step of
the whole view — the steps at which what the view colours by changes, not
every step of the session — the realization of each multi-realization
property the view colours by, the component of each vector property (its
magnitude being one more value). Each is a cut of one value in ONE Slice
box: the value is what the view shows, the player steps it. The boxes'
algebra means nothing here — a value shown is one value: the first cut of
the first Slice box is the one in force. A vector's component is set by the
Colormap card (`set_vector_component`, units/colormap).

State: `ui_timereal_card__<vid>`, `ui_timereal_player__<vid>` (units/slicer_card,
units/slicer_player); `ui_timereal__<vid>`."""
from paraview import simple as pvsimple

from fesviz.app.views import per_view_state
from fesviz.engine import realization_dispatch
from fesviz.engine import slicer_card as sc
from fesviz.engine import time_realization as time_steps
from fesviz.units.base import Unit

TIME = "time"
# the card's object: the view itself
VIEW = "@view"


class TimeRealization(Unit):
    """The server side of the Time & Realizations card of a 3D view (the
    widget `fesviz_timereal`, mounted by app/views/tools_config): the time
    step and the realizations the view shows, the vector components it
    colours by, as the card's subjects and their cuts.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the reader, the render scheduler, the
    active nodes, the app's events and the multi-view. The rest is named:

    - `card`: the shared slicer card, which hosts this card (units/slicer_card);
    - `drop_player(tool, view_id, why)`: a card's player forgotten in a view (units/slicer_player);
    - `refresh_player(tool, view_id)`: a card's player stepping through its row as it now is (units/slicer_player);
    - `eye_driven_colors`: {view: {selector: eyed property path}}, what the eyes coloured (a dict of app/boot);
    - `on_eye_changed(view_id, paths)`: the eye pass of a view run again (app/features/eye_pass);
    - `push_colormap_state(view_id)`: the Colormap card projected from its table (units/colormap).
    """

    # its card in a view's toolbar (units/slicer_card)
    tool = "timereal"
    # what the card, the assistant and the session call
    controllers = ("timereal_slicer", "time_index", "time_speed", "time_play", "set_realization")
    events = (("view_closed", "_forget_view"), ("new_data", "_forget_series_steps"),
              ("active_moved", "_active_moved"))

    def __init__(self, core, *, card, drop_player, refresh_player, eye_driven_colors, on_eye_changed,
                 push_colormap_state):
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.activation = core.activation
        self.card = card
        self.drop_player = drop_player
        self.refresh_player = refresh_player
        self.eye_driven_colors = eye_driven_colors
        self.on_eye_changed = on_eye_changed
        self.push_colormap_state = push_colormap_state
        # view -> its index into the time keeper's values
        self.time_indices = {}
        # view -> its play speed factor
        self.speeds = {}
        # view -> the asyncio task playing its time
        self.play_tasks = {}
        # (TimeSeries uuid, title, realization) -> its time indices, None unknown
        self.series_steps = {}
        # view -> its card
        self.held = {}
        # view -> {subject: the value the card last asked the view for}
        self.asked = {}
        # view -> the time steps the card last offered
        self.steps_seen = {}
        super().__init__(core)
        card.host(self)

    def _forget_view(self, vid):
        """A closed view's time step, card and player go, and its playback
        stops. (`vid`: the event's keyword, app/core/lifecycle.)"""
        self.time_indices.pop(vid, None)
        task = self.play_tasks.pop(vid, None)
        if task is not None and not task.done():
            task.cancel()
        self.held.pop(vid, None)
        self.asked.pop(vid, None)
        self.drop_player(self.tool, vid, "the view closed")
        self.steps_seen.pop(vid, None)

    def _forget_series_steps(self):
        """New data: the time steps of its series are read again."""
        self.series_steps.clear()

    def _active_moved(self, vid):
        """Another row lit: the card reads the property it now follows.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        self.push_timereal_state(vid)

    # ---- what the view shows -----------------------------------------------------------

    def push_timereal_state(self, view_id):
        """The view's time and realizations, `ui_timereal__<vid>`; the card
        follows them."""
        values = self._time_values()
        index = int(self.time_indices.get(view_id, 0) or 0)
        if values:
            index = max(0, min(index, len(values) - 1))
        time_value = values[index] if values else 0.0
        label = time_steps.label_for_time_value(self.tree, time_value) if values else ""
        shown = {"nb": len(values), "index": index, "value": time_value,
                 "label": label, "playing": view_id in self.play_tasks,
                 "speed": self.speeds.get(view_id, 1.0)}
        self.state[f"ui_timereal__{view_id}"] = {"time": shown, "specs": self._mr_specs(view_id)}
        self.follow(view_id)

    def apply_time(self, view_id, index):
        """The view shown at the time step `index` (clamped), the Colormap
        card's data range following it."""
        values = self._time_values()
        if not values:
            return
        index = max(0, min(int(index), len(values) - 1))
        self.time_indices[view_id] = index
        multi_view = self.multi_view()
        pv_view = multi_view.get_pv_view(view_id) if multi_view is not None else None
        if pv_view is not None:
            try:
                pv_view.ViewTime = values[index]
            except Exception as exc:
                print(f"[fespp] view time error ({view_id}):", exc, flush=True)
        # Contract: one fixed var every per-view scrub pokes (the Statistics view).
        try:
            self.state.ui_per_view_time_pulse = int(
                self.state.ui_per_view_time_pulse or 0) + 1
        except Exception:
            pass
        self.push_timereal_state(view_id)
        try:
            self.push_colormap_state(view_id)   # the data range follows the step
        except Exception:
            pass
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def _time_index_of(self, view_id):
        """The index of the time step the view shows."""
        return int(self.time_indices.get(view_id, 0) or 0)

    def _time_values(self):
        """The session's time steps."""
        try:
            return [float(value) for value in
                    (pvsimple.GetTimeKeeper().TimestepValues or [])]
        except Exception:
            return []

    def _followed(self, view_id):
        """The properties the card follows in the view (engine/time_realization.followed_paths)."""
        return time_steps.followed_paths(self.tree, self.activation.path(view_id),
                                         self.eye_driven_colors.get(view_id))

    def _steps(self, view_id):
        """The positions in the session's time steps at which what the view
        follows changes (`_followed`): the steps of those time series."""
        from fesviz.engine import element_type
        series = []
        for path in self._followed(view_id):
            if path.startswith("derived://"):
                from fesviz.engine import derived_props
                if derived_props.get_store().axis_caps(self.tree, path).get("is_ts"):
                    series.append(None)
                continue
            node_id = self.tree.find_node_id(path)
            if node_id is None or not element_type.for_kind(self.tree.find_type(node_id) or "").is_time_series():
                continue
            key = time_steps.series_of(self.tree, path,
                                       realization_dispatch.get_active_realization_for_view(self.state, view_id, path))
            series.append(self._steps_of_series(key) if key else None)
        return time_steps.step_positions(self._time_values(), series)

    def _steps_of_series(self, key):
        """The time indices of one series, read once from the XML of the
        properties designating its TimeSeries; None when they cannot be."""
        if key in self.series_steps:
            return self.series_steps[key]
        from fesviz.engine import repo_query
        uuid, title, realization = key
        steps = None
        try:
            source = self.active_data_source.get_source()
            related = repo_query.object_relations(source, uuid).get("source")
            members = time_steps.series_members(related, title)
            xmls = repo_query.object_xml(source, [member["uuid"] for member in members])
            steps = time_steps.series_steps(xmls, realization) or None
        except Exception as exc:
            print(f"[fespp] time steps of {title!r} not read ({exc!r}): every step kept", flush=True)
        self.series_steps[key] = steps
        print(f"[fespp] time steps of {title!r}: {steps}", flush=True)
        return steps

    def _mr_specs(self, view_id):
        """[{array_path, title, available_indices, current_idx}] of the
        multi-realization properties the card follows (`_followed`)."""
        specs, seen = [], set()
        for path in self._followed(view_id):
            if (not path or path in seen
                    or not realization_dispatch.is_multirealization_property(self.tree, path)):
                continue
            seen.add(path)
            available = realization_dispatch.available_realization_indices(self.tree, path)
            if not available:
                continue
            current = realization_dispatch.get_active_realization_for_view(self.state, view_id, path)
            if current is None or current not in available:
                current = available[0]
            specs.append({"array_path": path,
                          "title": self._title_of(path),
                          "available_indices": list(available),
                          "current_idx": int(current)})
        specs.sort(key=lambda spec: spec["title"])
        return specs

    def _title_of(self, path):
        """The title a property is shown by: its own, else its node's, else
        the end of its path."""
        node_id = self.tree.find_node_id(path)
        title = ""
        if node_id is not None:
            title = (self.tree.find_attribute_value(node_id, "propTitle")
                     or self.tree.find_title(node_id) or "")
        return title or path.rsplit("/", 1)[-1]

    # ---- what the assistant and the session ask ------------------------------------------

    def time_index(self, idx, view_id):
        """The view shown at the time step `idx`."""
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            print(f"[fespp] time index refused ({view_id}): {idx!r} is not"
                  " a whole number", flush=True)
            return
        self.apply_time(view_id, idx)

    def time_speed(self, speed, view_id):
        """The pace of the view's time playback."""
        try:
            self.speeds[view_id] = max(0.05, float(speed))
        except (TypeError, ValueError):
            print(f"[fespp] time speed refused ({view_id}): {speed!r} is not"
                  " a number", flush=True)
            return
        self.push_timereal_state(view_id)

    def time_play(self, on, view_id):
        """The view's time played step after step (`on`), or stopped."""
        task = self.play_tasks.pop(view_id, None)
        if task is not None:
            task.cancel()
        if not on:
            self.push_timereal_state(view_id)
            return
        from trame.app import asynchronous
        self.play_tasks[view_id] = asynchronous.create_task(self._playing(view_id))
        self.push_timereal_state(view_id)

    async def _playing(self, view_id):
        """The view's time steps one after the other, at its pace, until it
        is stopped, closed or left with fewer than two steps."""
        import asyncio
        try:
            while True:
                await asyncio.sleep(0.5 / self.speeds.get(view_id, 1.0))
                steps = self._steps(view_id)
                if len(steps) < 2 or not per_view_state.is_live(view_id):
                    break
                following = time_steps.next_position(steps, int(self.time_indices.get(view_id, 0)))
                with self.state:
                    self.apply_time(view_id, following)
        except asyncio.CancelledError:
            pass
        finally:
            # forget THIS task only: a play pressed twice has already put
            # the next one in the table, and popping it would leave a
            # playback nothing can stop (the cross-plot's loop does so too)
            if self.play_tasks.get(view_id) is asyncio.current_task():
                self.play_tasks.pop(view_id, None)

    def set_realization(self, payload, view_id):
        """`[path, index]`: the realization the view shows of the property
        `path`; the eye pass paints it again."""
        try:
            path, index = payload[0], int(payload[1])
        except (TypeError, ValueError, IndexError):
            return
        realization_dispatch.set_active_realization_for_view(self.state, view_id, path, index)
        # Re-run the eye reconcile: it resolves '<name>_real_<idx>' through
        # _real_idx_for and recolours the rep (+ derived BW) in this view.
        self.on_eye_changed(view_id, list(
            getattr(self.state, f"visible_paths__{view_id}", None) or []))

    # ---- the card ------------------------------------------------------------------------

    def timereal_slicer(self, edit, view_id):
        """One gesture of the Time & Realizations card (units/slicer_card)."""
        self.card.gesture(self.tool, edit, view_id)

    def context(self, view_id, _extra=()):
        """(VIEW, infos, note, addable) of the card in the view: its time
        step, the realizations and the vector components it can step
        through; ("", {}, "", []) when there are none (units/slicer_card)."""
        infos = {}
        values = self._time_values()
        # the steps at which what the view colours by changes, no other
        steps = self._steps(view_id) if values else []
        if steps:
            labels = {index: (time_steps.label_for_time_value(self.tree, values[index]) or str(values[index]))
                      for index in steps}
            infos[TIME] = time_info(steps, labels)
        for spec in self._mr_specs(view_id):
            available = [int(index) for index in spec["available_indices"]]
            infos[f"real:{spec['array_path']}"] = {
                "label": spec["title"], "kind": "Categorical", "extent": [min(available), max(available)],
                "values": available, "labels": {index: str(index) for index in available}}
        for path, title, count in self._vectors(view_id):
            infos[f"vec:{path}"] = {"label": f"{title} component", "kind": "Categorical",
                                    "extent": [-1, count - 1], "values": list(range(-1, count)),
                                    "labels": component_labels(count)}
        if not infos:
            return "", {}, "", []
        return VIEW, infos, "", []

    def _vectors(self, view_id):
        """[(array_path, title, components)] of the vector properties the
        card follows (`_followed`)."""
        vectors, seen = [], set()
        for path in self._followed(view_id):
            if not path or path in seen:
                continue
            seen.add(path)
            count = self._components(path)
            if count < 2:
                continue
            vectors.append((path, self._title_of(path), count))
        return vectors

    def _components(self, array_path):
        """The values per element of a property, read on the source's
        output as it stands (1: a scalar, or an array not read yet) — not
        through the proxy's data information, which brings the pipeline up
        to date: asked in the middle of a lazy ETP read, that hung the
        server (29/10, a log ticked on a cut scene of 25 objects)."""
        from fesviz.engine import stats_dispatch
        from fesviz.engine.blockscope.scene_crop import _leaves
        _type, _kind, name = stats_dispatch._resolve_vtk_name(self.tree, array_path)
        if not name:
            return 1
        try:
            data = self.ctx.active_data_source.get_display_source().GetClientSideObject().GetOutputDataObject(0)
        except Exception as exc:
            print(f"[fespp] Time & Realizations: no source output ({exc})", flush=True)
            return 1
        if data is None:
            return 1
        leaves = [dataset for _iterator, dataset in _leaves(data)] if data.IsA("vtkCompositeDataSet") else [data]
        for dataset in leaves:
            for attributes in (dataset.GetCellData(), dataset.GetPointData()):
                array = attributes.GetAbstractArray(name)
                if array is not None:
                    return int(array.GetNumberOfComponents() or 1)
        return 1

    def _current(self, view_id, subject):
        """The value the view shows for `subject`, or None."""
        if subject == TIME:
            return self._time_index_of(view_id)
        kind, path = subject.split(":", 1)
        if kind == "real":
            return realization_dispatch.get_active_realization_for_view(self.state, view_id, path)
        if kind == "vec":
            component = (getattr(self.state, "ui_vector_component", None) or {}).get(path)
            return -1 if component is None else int(component)
        return None

    def card_of(self, view_id, _rep_path, infos):
        """The card of the view: one Slice box, one cut a subject, made again
        when the subjects change; a cut follows the view when another hand
        moved it (units/slicer_card)."""
        card = self.held.get(view_id)
        if card is None or list(card["subjects"]) != list(infos):
            # one Slice box, one cut a subject
            card = sc.empty(tuple(infos))
            extents = {subject: info["extent"] for subject, info in infos.items()}
            values = {subject: info["values"] for subject, info in infos.items()}
            box = sc.new_box(card, extents, mode=sc.SLICE, values=values, whole=tuple(infos))
            for subject in infos:
                sc.new_cut(card, box, subject, extents[subject], values[subject], whole=True)
            self.held[view_id] = card
        # a cut follows the view when another hand moved it (the assistant,
        # a session read back) — not when this card asked for the value the
        # view shows: the card is read again between a gesture and its
        # drawing (the player's refresh), and a cut set back to the view's
        # value there lost the hand's (the PO, 29/10 evening: "I move the
        # point, the 3D view does not follow")
        asked = self.asked.setdefault(view_id, {})
        for box in card["boxes"]:
            if box.get("mode") == sc.SLICE:
                moved = {}
                for subject in infos:
                    current = self._current(view_id, subject)
                    if current is None:
                        continue
                    current = nearest(infos[subject]["values"], current)
                    if asked.get(subject) != current:
                        moved[subject] = current
                        asked[subject] = current
                point_cuts(card, box, moved)
                break
        return card

    def draw(self, view_id, _rep_path, card, infos, _live):
        """The view shown as the card's cuts say (units/slicer_card)."""
        changed = False
        asked = self.asked.setdefault(view_id, {})
        for subject, at in cut_values(card).items():
            info = infos.get(subject)
            if info is None or at is None:
                continue
            value = nearest(info["values"], at)
            asked[subject] = value
            if value == self._current(view_id, subject):
                continue
            self._apply(view_id, subject, value)
            changed = True
        if changed:
            self.scheduler.mark_dirty(view_id)
            self.scheduler.flush()

    def _apply(self, view_id, subject, value):
        """The view shows `value` of `subject`: a time step, a realization,
        a vector's component."""
        if subject == TIME:
            self.apply_time(view_id, int(value))
            return
        kind, path = subject.split(":", 1)
        if kind == "real":
            self.set_realization([path, int(value)], view_id)
            # the Property slicer's chain on that property reads the new
            # realization's array
            self._hook("property_card_redraw", None, view_id)
        elif kind == "vec":
            self.controller.set_vector_component(path, None if int(value) < 0 else int(value))

    def follow(self, view_id):
        """The card published again; when the view's time steps changed
        (another series coloured), the view keeps its step when the new
        series has one there, else goes to the first; a player on the card
        steps through the new ones."""
        steps = tuple(self._steps(view_id))
        if self.steps_seen.get(view_id) == steps:
            self.card.publish(self.tool, view_id)
            return
        self.steps_seen[view_id] = steps
        current = self._time_index_of(view_id)
        kept = time_steps.position_kept(steps, current)
        if kept != current:
            self.apply_time(view_id, kept)   # publishes again
        else:
            self.card.publish(self.tool, view_id)
        self.refresh_player(self.tool, view_id)


def nearest(values, at):
    """The value of `values` nearest to `at` (the lower on a tie); `at`
    itself when there are none."""
    best = None
    for value in values or ():
        if best is None or abs(float(value) - float(at)) < abs(float(best) - float(at)):
            best = value
    return at if best is None else best


def component_labels(count):
    """The labels of a vector's `count` components: X, Y, Z for three, their
    numbers otherwise; |v| for the magnitude, the value -1."""
    names = ("X", "Y", "Z") if count == 3 else tuple(str(number + 1) for number in range(count))
    labels = {-1: "|v|"}
    labels.update({number: names[number] for number in range(count)})
    return labels


def time_info(steps, labels):
    """The card's Time step subject over `steps` (their indices, in order),
    `labels` {index: date}: a series of one step goes by "Unique time step",
    its date alone beside it (the slicer card's `single_label`)."""
    return {"label": "Time step", "single_label": "Unique time step", "kind": "Categorical",
            "extent": [steps[0], steps[-1]], "values": list(steps), "labels": labels}


def cut_values(card):
    """{subject: the value its first cut is at} of the first Slice box of
    `card` — what the card asks the view to show."""
    asked = {}
    for box in card.get("boxes") or ():
        if box.get("mode") != sc.SLICE:
            continue
        for subject, cuts in (box.get("cuts") or {}).items():
            if cuts:
                asked[subject] = cuts[0].get("at")
        break
    return asked


def point_cuts(card, box, current):
    """The cuts of `box` set to `current` ({subject: value}): what the view
    shows, read back into the card."""
    for subject, cuts in (box.get("cuts") or {}).items():
        if cuts and current.get(subject) is not None:
            cuts[0]["at"] = float(current[subject])
