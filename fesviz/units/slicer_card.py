"""The shared slicer card — the gestures of the Geometry, the Property and the
Time & Realizations slicers alike (the PO's manager, 28/10: one UI for the
Geometry and the Property slicers, "a user who understands one understands
the other"; the PO, 29/10: the Time & Realizations card too). The cards
differ only by their subjects (the I, J, K of a grid; the properties added
to the card; the view's time step and realizations) and by how a card is
drawn (crop boxes; threshold-chain branches; the view's time): the unit of
each tool gives those two (`host`), this unit does the rest on the card's
model (`engine/slicer_card`):

- the gestures: boxes, each Range or Slice, ranges joined by ∪ / ∩ inside
  a Range box, cuts in a Slice box, eyes, the card's eye, ⟲, the object of
  the card's list, the properties added;
- the hand on a slider, LIVE and as fluid as the player: a drag's values
  coalesce, the last wins (units/slicer_player.Coalescer), drawn on the
  light path (`draw(..., live=True)`: the filters on screen, nothing
  settled);
- the player bar of every range and cut (units/slicer_player): a range
  slides whole, a cut steps from value to value;
- the doors (the PO's manager, 28/10): besides the view's toolbar button
  (the active node), a right-click on a node of the tree or on an object of
  the 3D view opens the Geometry or the Property slicer of a 3D view on
  THAT object — picked in the card's list, so it stays the card's object
  until another is picked. The Property slicer opened on a property starts
  cutting on it (the manager, 29/10: "the right-click does not initialise
  it"); opened on an object, on the property it is coloured by when that
  one is ticked.

State, per view: `<card key><vid>` (CARDS) = {card, subjects, addable,
fixed, shape, target, targets, all_visible, note} — the card as a COPY:
trame sends a value that differs from the last one sent, and a card changed
in place compares equal to itself."""
import copy

from fesviz.engine import slicer_card as sc
from fesviz.engine import value_sweep
from fesviz.engine import view_routing
from fesviz.engine.utils.naming import strip_realization_suffix
from fesviz.units.base import Unit
from fesviz.units.slicer_player import Coalescer

# the cards hosted: the tool each is in a view's toolbar -> its state key,
# per view; whether its subjects are given (I, J, K; the view's time) rather
# than added; what it shows of the model, {boxes, modes, cmp, many} each
# True unless said
CARDS = {
    "slicers": ("ui_geometry_card__", True, {}),
    "thresholds": ("ui_property_card__", False, {}),
    # rows of one value, nothing else (the PO, 29/10): no box to add, hide
    # or remove, no Range / Slice, no ≤ = ≥, one cut a subject
    "timereal": ("ui_timereal_card__", True, {"boxes": False, "modes": False, "cmp": False, "many": False}),
}
# the kinds of subject whose values are whole numbers
INTEGER_KINDS = ("Index", "Discrete", "Categorical")
# the gestures on the card as a whole; any other names an item of it
CARD_GESTURES = ("all_visible", "reset", "add_subject", "del_subject", "add_box", "add_range", "add_cut")
# the card each door opens, and the controller that points it at an object
DOORS = {"geometry-slicer": ("slicers", "geometry_slicer"),
         "property-slicer": ("thresholds", "property_slicer")}
DOOR_NAMES = {"slicers": "Geometry slicer", "thresholds": "Property slicer"}
# the list of a box holding its ranges or its cuts
ROWS_OF = {"range": "ranges", "cut": "cuts"}


class SlicerCard(Unit):
    """The server side of the shared slicer card (the widgets
    `fesviz_slicers`, `fesviz_thresholds` and `fesviz_timereal`, mounted by
    app/views/tools_config): what its gestures do to the card of a view, the
    card published, the play of its rows, and its doors (the trees' and the
    3D view's right-click menus, `open_slicer`).

    Each card is hosted for the unit of its tool (`host`): its `tool`, its
    `context(view_id, extra)` — (rep_path, infos {subject: {label, kind,
    extent, values, labels}}, note, addable [{value, label}]): the object the
    card cuts in the view and what its subjects are (`extra`: subjects about
    to be added, whose infos are wanted too) —, its `card_of(view_id,
    rep_path, infos)` — the card of that object, made or read back from what
    is drawn —, its `draw(view_id, rep_path, card, infos, live)`, and its
    `targets_of(view_id)` when the card lists entries before the objects of
    its list (the Geometry slicer's whole scene).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the active nodes, the open cards, the notifier
    and the app's events. The rest is named:

    - `player`: the player of the cards' rows (units/slicer_player);
    - `rep_path_of(path)`: the representation a node belongs to (app/features/node_helpers);
    - `rep_card_arrays(rep_path)`: [{name, path}] of an object's ticked properties (app/features/node_helpers).
    """

    # what the trees' and the 3D view's right-click menus call
    controllers = ("open_slicer",)
    # per view, each card as it stands
    owned_keys = {"ui_geometry_card__": None, "ui_property_card__": None, "ui_timereal_card__": None}

    def __init__(self, core, *, player, rep_path_of, rep_card_arrays):
        self.activation = core.activation
        self.cards = core.cards
        self.notifier = core.notifier
        self.player = player
        self.rep_path_of = rep_path_of
        self.rep_card_arrays = rep_card_arrays
        # tool -> the unit giving its card's subjects and drawing it
        self.tools = {}
        # tool -> {(view, object)}: the card kept, the whole object shown
        self.off = {tool: set() for tool in CARDS}
        # tool -> the live edits of its card, the last wins
        self.live = {tool: Coalescer(core.state) for tool in CARDS}
        super().__init__(core)

    def host(self, unit):
        """Host the card of `unit`'s tool: the card asks `unit` what it cuts
        and draws through it."""
        self.tools[unit.tool] = unit

    def whole_shown(self, tool, view_id, rep_path):
        """Whether the card `tool` of the view is kept while the whole object
        `rep_path` is shown (the card's eye off)."""
        return (view_id, rep_path) in self.off[tool]

    # ---- what the card shows ---------------------------------------------------------

    def publish(self, tool, view_id):
        """The card `tool` of the view as it stands, `<card key><view>`."""
        unit = self.tools[tool]
        card_key, fixed, shape = CARDS[tool]
        rep_path, infos, note, addable = unit.context(view_id, ())
        card = unit.card_of(view_id, rep_path, infos) if rep_path else None
        targets = self._targets(tool, view_id)
        self.state[f"{card_key}{view_id}"] = {
            "target": rep_path or "", "targets": targets,
            "card": copy.deepcopy(card) if card else sc.empty(()),
            "subjects": [dict(info, value=subject, categories=_categories(info))
                         for subject, info in infos.items()] if rep_path else [],
            # a property the card cuts on but a box was rid of can go back
            "addable": [] if fixed else _addable(addable, card, infos),
            "fixed": fixed,
            "shape": dict(shape),
            "all_visible": (view_id, rep_path) not in self.off[tool],
            "note": note or "",
        }

    def _targets(self, tool, view_id):
        """The objects of the card's list (app/features/node_helpers), after
        the entries its tool puts before them."""
        targets = (getattr(self.state, f"ui_tool_targets__{view_id}", None) or {}).get(tool) or []
        unit = self.tools[tool]
        if hasattr(unit, "targets_of"):
            targets = list(unit.targets_of(view_id) or []) + list(targets)
        return list(targets)

    def _redraw(self, tool, view_id, rep_path, card, infos, live=False):
        """The card drawn, published, and its cuts said moved."""
        self.tools[tool].draw(view_id, rep_path, card, infos, live)
        self.publish(tool, view_id)
        # a step of a drag or of the player settles nothing: said here
        self.lifecycle.emit("view_cuts", vid=view_id)

    # ---- what the player asks --------------------------------------------------------

    def _item(self, tool, view_id, item_id):
        """(rep_path, infos, card, kind, item, where) of the row `item_id` of
        the card `tool` of the view; the last four None with no card."""
        unit = self.tools[tool]
        rep_path, infos, _note, _addable = unit.context(view_id, ())
        card = unit.card_of(view_id, rep_path, infos) if rep_path else None
        if card is None:
            return rep_path, infos, None, None, None, None
        kind, item, where = sc.find(card, item_id)
        return rep_path, infos, card, kind, item, where

    def steps_of(self, tool, view_id, item_id, width):
        """(steps [(low, high, label)], kind, low now) of the row `item_id`
        — a range slides whole, a cut steps from value to value —, None when
        it is not a range nor a cut."""
        _rep_path, infos, _card, kind, item, where = self._item(tool, view_id, item_id)
        if item is None or kind not in ("range", "cut"):
            return None
        subject = where[1]
        info = infos.get(subject) or {}
        if kind == "range":
            low, high, mode = item["low"], item["high"], "range"
        else:
            low = high = item["at"]
            mode = "value"
        steps = value_sweep.window_steps(info.get("kind") or "Continuous", extent=info.get("extent"),
                                         values=info.get("values"), labels=info.get("labels"),
                                         low=low, high=high, mode=mode, width=width)
        name = info.get("label") or subject
        return [(first, last, f"{name} {label}") for first, last, label in steps], info.get("kind") or "Continuous", low

    def play_step(self, tool, view_id, item_id, low, high):
        """One step of the player shown on the row `item_id`, drawn on the
        light path; False when the row is gone."""
        rep_path, infos, card, kind, item, _where = self._item(tool, view_id, item_id)
        if item is None:
            return False
        if kind == "range":
            item["low"], item["high"] = float(low), float(high)
        elif kind == "cut":
            # a continuous step is a window: its centre is the value cut
            item["at"] = float(low) if low == high else (float(low) + float(high)) / 2.0
        else:
            return False
        self._redraw(tool, view_id, rep_path, card, infos, live=True)
        return True

    # ---- the gestures ------------------------------------------------------------------

    def gesture(self, tool, edit, view_id):
        """One gesture of the card `tool` (FpSlicer): target {path},
        all_visible {on}, reset, add_subject {subject, box?}, del_subject
        {subject, box?}; add_box {mode}, box_mode {id, mode}, join_box {id,
        join}, toggle_box / del_box {id}; add_range {box, subject, join},
        set_range {id, low, high, live}, join_range {id, join}, del_range
        {id}; add_cut {box, subject}, set_cut {id, at, live}, cut_cmp {id,
        cmp: only | below | above}, toggle_cut / del_cut {id}; player {id,
        action: play | speed | loop | step, value}."""
        view_id = str(view_id)
        edit = dict(edit or {})
        op = edit.get("op") or ""
        if not edit.get("live"):
            # the journal a scenario is written from (the PO, 30/10: "more
            # debug, so you see exactly what I do")
            print(f"[fespp] journal card {tool} ({view_id}): {edit}", flush=True)
        if op == "target":
            self.player.stop(tool, view_id)
            self.activation.pin(view_id, tool, edit.get("path") or "")
            self.publish(tool, view_id)
            return
        if op == "player" and edit.get("action") == "play" and not edit.get("value"):
            # a pause always pauses, whatever the card holds by now (its row
            # made again, nothing to step through while a read goes on): the
            # button shows the player's state, said again
            self.player.play(tool, view_id, False)
            return
        unit = self.tools[tool]
        rep_path, infos, _note, _addable = unit.context(
            view_id, (edit.get("subject"),) if op == "add_subject" else ())
        if not rep_path:
            return
        card = unit.card_of(view_id, rep_path, infos)
        if card is None:
            return
        self._on_card(tool, view_id, edit, rep_path, infos, card)

    def _on_card(self, tool, view_id, edit, rep_path, infos, card):
        """The gesture `edit` on the card of the object `rep_path`: a row
        moved (drawn live while the hand moves it), the card changed, or the
        player of a row."""
        bounds = _bounds(infos)
        found = sc.find(card, edit.get("id"))
        op = edit.get("op") or ""
        if op == "player":
            if found[1] is not None:
                self._player_gesture(tool, view_id, edit, found[1])
            return
        if _move(edit, found, bounds[2]):
            live = bool(edit.get("live"))
        elif self._structure(tool, view_id, rep_path, edit, card, bounds, found):
            live = False
        else:
            print(f"[fespp] {tool} card ({view_id}): gesture refused: {edit!r}", flush=True)
            return
        if self.player.row(tool, view_id) == edit.get("id") and op in ("set_range", "set_cut"):
            self.player.refresh(tool, view_id)
        if live:
            self.live[tool].request((view_id, "draw"),
                                    lambda: self._redraw(tool, view_id, rep_path, card, infos, live=True))
        else:
            self._redraw(tool, view_id, rep_path, card, infos)

    def _player_gesture(self, tool, view_id, edit, item):
        """The player bar of the row `item`: play, its pace, its loop, one
        step by hand."""
        action, value = edit.get("action"), edit.get("value")
        if action == "play":
            self.player.play_row(tool, view_id, item["id"], bool(value))
        elif action == "speed":
            self.player.speed(tool, view_id, value)
        elif action == "loop":
            self.player.loop(tool, view_id, bool(value))
        elif action == "step":
            if self.player.row(tool, view_id) != item["id"]:
                self.player.start(tool, view_id, item["id"])
            self.player.step(tool, view_id, int(value))

    def _structure(self, tool, view_id, rep_path, edit, card, bounds, found):
        """The gestures that change what the card holds; False when refused.
        A row deleted while it plays stops its player."""
        op = edit.get("op") or ""
        _kind, item, _where = found
        if op in CARD_GESTURES:
            done = self._card_gesture(tool, view_id, rep_path, edit, card, bounds)
        else:
            done = item is not None and self._item_gesture(tool, view_id, edit, card, bounds, found)
        if not done:
            return False
        if item is not None and op.startswith("del_") and self.player.row(tool, view_id) == item.get("id"):
            self.player.stop(tool, view_id)
        return True

    def _card_gesture(self, tool, view_id, rep_path, edit, card, bounds):
        """A gesture on the card as a whole: its eye, ⟲, a property added or
        taken out, a box, a range or a cut added; False when refused."""
        op, subject = edit.get("op"), edit.get("subject")
        extents, values, whole = bounds
        fixed = CARDS[tool][1]
        if op == "all_visible":
            (self.off[tool].discard if edit.get("on") else self.off[tool].add)((view_id, rep_path))
        elif op == "reset":
            self.player.stop(tool, view_id)
            card["boxes"] = []
            if fixed:
                sc.defaults(card, extents)
            else:
                # a card on properties starts again empty: its first
                # property makes its first box
                card["subjects"] = []
        elif op == "add_subject" and not fixed and subject in extents:
            return _add_subject(card, edit, bounds)
        elif op == "del_subject" and not fixed and subject in card["subjects"]:
            return self._del_subject(tool, view_id, card, edit)
        elif op == "add_box":
            # a card on properties: an empty box, its properties added by
            # its own "+ Property" (the PO, 30/10)
            sc.new_box(card, extents, mode=edit.get("mode") or sc.RANGE, values=values, whole=whole,
                       subjects=None if fixed else ())
        elif op in ("add_range", "add_cut") and subject in extents:
            return _add_row(card, edit, bounds)
        else:
            return False
        return True

    def _del_subject(self, tool, view_id, card, edit):
        """The × on a property's line: out of THAT box (the manager, 29/10);
        with no box named, out of the card. False when the box named is
        gone."""
        box = None
        if edit.get("box"):
            _kind, box, _where = sc.find(card, edit.get("box"))
            if box is None:
                return False
        self.player.stop(tool, view_id)
        sc.remove_subject(card, edit["subject"], box)
        return True

    def _item_gesture(self, tool, view_id, edit, card, bounds, found):
        """A gesture on a box, a range or a cut of the card; False when
        refused."""
        op = edit.get("op")
        kind, item, where = found
        extents, values, whole = bounds
        if op == "box_mode" and kind == "box":
            self.player.stop(tool, view_id)
            sc.set_mode(card, item, edit.get("mode"), extents, values, whole)
        elif op in ("toggle_box", "toggle_cut") and kind in ("box", "cut"):
            item["visible"] = not item.get("visible", True)
        elif op == "del_box" and kind == "box":
            card["boxes"].remove(item)
            if not CARDS[tool][1]:
                sc.prune(card)
        elif (op, kind) in (("join_box", "box"), ("join_range", "range")):
            # a box joins the ones above, a range the ones before it, by ∪
            # or ∩ (the manager, 29/10)
            item["op"] = sc.AND if edit.get("join") == "and" else sc.OR
        elif (op, kind) in (("del_range", "range"), ("del_cut", "cut")):
            where[0][ROWS_OF[kind]][where[1]].remove(item)
        elif op == "cut_cmp" and kind == "cut" and edit.get("cmp") in (sc.ONLY, sc.BELOW, sc.ABOVE):
            # what the cut keeps: its value only, or below / above it (28/10)
            item["cmp"] = edit["cmp"]
        else:
            return False
        return True

    # ---- the doors -----------------------------------------------------------------------

    def open_slicer(self, door, path, view_id=None):
        """Open the card `door` ("geometry-slicer" | "property-slicer") of
        `view_id` (the active 3D view when None) on the object of `path`."""
        try:
            tool, pointer = DOORS[door]
        except KeyError:
            print(f"[fespp] open slicer: unknown door {door!r}", flush=True)
            return
        view_id = str(view_id) if view_id else view_routing.resolve_active_render_panel(self.state)
        rep_path = self.rep_path_of(path) or path if path else ""
        if not view_id or not rep_path:
            return
        if rep_path not in self.activation.targets(view_id, tool):
            self.notifier.say(f"The {DOOR_NAMES[tool]} cannot cut this object.")
            return
        getattr(self.controller, pointer)({"op": "target", "path": rep_path}, view_id)
        if tool == "thresholds":
            name = self._first_property(view_id, path, rep_path)
            if name:
                self.controller.property_slicer({"op": "add_subject", "subject": name}, view_id)
        if not self.cards.is_open(view_id, tool):
            self.controller.toggle_tool(tool, view_id)

    def _first_property(self, view_id, path, rep_path):
        """The property the Property slicer starts on: the one right-clicked,
        else the one painting the object in the view — when ticked; None."""
        arrays = self.rep_card_arrays(rep_path)
        for array in arrays:
            if array.get("path") == path:
                return array["name"]
        scene = (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)
        entry = scene.block_state.get(rep_path) if scene is not None else None
        painting = getattr(entry, "color_array", "") or ""
        if painting:
            for array in arrays:
                if strip_realization_suffix(array["name"]) == strip_realization_suffix(painting):
                    return array["name"]
        return None


# ---- the card's model ------------------------------------------------------------------

def _bounds(infos):
    """(extents, values, whole) of the subjects `infos`: each one's [low,
    high], its values, and the subjects whose values are whole numbers."""
    extents = {subject: info["extent"] for subject, info in infos.items()}
    values = {subject: info.get("values") for subject, info in infos.items()}
    whole = tuple(subject for subject, info in infos.items() if info.get("kind") in INTEGER_KINDS)
    return extents, values, whole


def _move(edit, found, whole):
    """A range or a cut set where the gesture `edit` says (to whole numbers
    on a subject in `whole`); False when the gesture moves no row."""
    op = edit.get("op")
    kind, item, where = found
    if op == "set_range" and kind == "range":
        low, high = float(edit.get("low")), float(edit.get("high"))
        if where[1] in whole:
            low, high = float(round(low)), float(round(high))
        item["low"], item["high"] = min(low, high), max(low, high)
    elif op == "set_cut" and kind == "cut":
        at = float(edit.get("at"))
        item["at"] = float(round(at)) if where[1] in whole else at
    else:
        return False
    return True


def _add_subject(card, edit, bounds):
    """A property in ONE box: the box named, else the first box made for it
    (the PO, 30/10: a box held every property of the card, one he had never
    put there among them); with boxes and none named (the right-click door),
    in every box. False when the box named is gone."""
    extents, values, whole = bounds
    subject = edit["subject"]
    box = None
    if edit.get("box"):
        _kind, box, _where = sc.find(card, edit.get("box"))
        if box is None:
            return False
    elif not card.get("boxes"):
        box = sc.new_box(card, extents, values=values, whole=whole, subjects=())
    sc.add_subject(card, subject, extents, values.get(subject), subject in whole, box=box)
    return True


def _add_row(card, edit, bounds):
    """A range ("add_range", joined by ∪ or ∩) or a cut ("add_cut") of a
    subject added to the box named; False when the box is gone."""
    extents, values, whole = bounds
    subject = edit["subject"]
    _kind, box, _where = sc.find(card, edit.get("box"))
    if box is None:
        return False
    if edit.get("op") == "add_range":
        box.setdefault("ranges", {}).setdefault(subject, []).append(
            sc.new_range(card, extents[subject], op=sc.AND if edit.get("join") == "and" else sc.OR))
    else:
        sc.new_cut(card, box, subject, extents[subject], values.get(subject), subject in whole)
    return True


def _addable(addable, card, infos):
    """What the card's "+ Property" offers: the properties `addable`, and
    those the card cuts on but a box was rid of."""
    offered = list(addable or [])
    for subject in (sc.missing(card) if card else []):
        if not any(entry.get("value") == subject for entry in addable or ()):
            offered.append({"value": subject, "label": (infos.get(subject) or {}).get("label") or subject})
    return offered


def _categories(info):
    """A categorical subject's values with their names, for the slider's
    ticks and the bounds' menus."""
    if info.get("kind") != "Categorical":
        return []
    labels = {str(key): name for key, name in (info.get("labels") or {}).items()}
    categories = []
    for value in sorted({float(code) for code in info.get("values") or ()}):
        key = str(int(value)) if value.is_integer() else str(value)
        # a value its table leaves unnamed is named by its number
        categories.append({"value": value, "label": str(labels.get(key) or key)})
    return categories
