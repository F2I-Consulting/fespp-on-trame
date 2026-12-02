"""Depth or time, per 3D view: its title bar says which, and switches it.

Depth and time are two vertical references: an object's vertical axis is a
depth or a seismic two-way time, as its local CRS says (the plugin's
`vdomain` on its node, engine/crs_reference.domain_of). A 3D view draws
one domain: a block of the other keeps its tick and its eye and is simply
not drawn (PdcScene.shown_selectors, app/scene/occupancy), so a switch
recomputes nothing in ParaView — the blocks only go back into the
composite's list. One view whose domain switches, rather than a second
view stacked under it: every panel of the app is ONE ParaView view (the
layout, the cards, the camera links, the sessions are keyed by it), and a
hidden twin would double each of them. One camera for both domains: a
switch keeps it, the view is framed once, on the first object it draws
(the PO, 29/10).

A view has no domain of its own to defend: empty, it takes the domain of
the first objects ticked in it, nothing asked (it opens saying depth, and an
object in time ticked first turns it to time — with an active velocity model
too). The questions are for the ticks that follow, of the domain the view is
not in. Empty: it shows nothing in its domain (nothing of it, nothing
converted, nothing that has no domain), and the
Time-depth model's view is not working in it.

An object in time ticked in a view in depth that draws something already
is drawn converted with the active velocity model, nothing asked: its row
in the tree says so (T→D, on the object and on its
geometry); a click on that tag keeps it in its own domain in this view, the
tag saying T again, and a click brings it back. A view in TIME shows time
alone: nothing in depth is ever converted to time, an object in depth
keeping its D tag, undrawn, until the view goes back to depth — ticked
there, one box offers to switch the view to depth, or to stay in time.

With no active velocity model nothing is converted: the object stays undrawn,
its tag saying T, and at its tick one box says why, offering to open the
Time-depth model view (to choose a model, or generate one) or to switch the
view to time. A model made active, or edited, redraws what it converts.

The title bar's switch asks nothing, whatever the view holds: the boxes are
a tick's.

But nothing the Seismic tree files — a lattice IJK grid: a velocity model of
the data or of the session, a seismic cube (`tree.lattice_rows`,
engine/tree_families) — is ever converted: a velocity model converted to
depth would be converted by itself, and seismic is not converted on the fly.
In a view in depth that draws something it is kept in its
own domain, its tag saying T — no button, a click converts nothing —
until the view switches, and at its tick one box offers to switch the view to
time, or to stay in depth: the Time-depth model view would change nothing to it.

A row that carries no domain of its own — a wellbore, its folders — is drawn
where what it holds is (`crs_reference.domain_held`): a view in time draws
nothing of a well in depth, its name at its head included.

State: `ui_vdomain__<vid>` ("depth" | "time"); `ui_vdomains`, the domains
the loaded data holds (the title bar offers the switch when there are two);
`converted_paths__<vid>`, the rows drawn converted; `undrawn_paths__<vid>`, the
rows of the other domain kept in their own; `fixed_paths__<vid>`, those of
them this view never converts (a row of the Seismic tree, anything in a
view in time).
Hooks: ``ctx.attach_view_domain(vid, scene)``, ``ctx.view_domain_of(vid)``,
``ctx.view_domain_set(vid, domain)``, ``ctx.view_domain_tick(vid, added)``,
``ctx.view_domain_own(vid)`` / ``ctx.view_domain_keep_own(vid, selectors)``
(a document's), ``ctx.domain_of_path(path)``, ``ctx.view_crs(vid)``,
``ctx.domain_crs(domain)``.
"""
import re
from functools import partial

from fesviz.app.views import per_view_state
from fesviz.engine import crs_reference, node_facts
from fesviz.units.base import Unit

DEPTH, TIME = crs_reference.DOMAINS


def no_model_question(count):
    """The box of an object in time shown in a view in depth with no active
    velocity model: {title, body, ok, third, cancel} (app/features/tick_question)."""
    what = "this object in time" if count == 1 else f"these {count} objects in time"
    return {"title": "No active velocity model",
            "body": (f"A view in depth draws {what} converted with the active velocity model, and none is"
                     " active. Open the Time-depth model view to choose a lattice grid or generate a model,"
                     " or switch this view to time."),
            "ok": "Open the T→D model view", "third": "Switch the view to time", "cancel": "Cancel"}


def in_time_question(count):
    """The box of an object in depth ticked in a view in time: {title, body,
    ok, cancel} (app/features/tick_question)."""
    what = "this object in depth stays" if count == 1 else f"these {count} objects in depth stay"
    return {"title": "View in time",
            "body": (f"A view in time draws nothing in depth: {what} undrawn until the view is in depth."
                     " Switch this view to depth?"),
            "ok": "Switch the view to depth", "cancel": "Cancel"}


def in_depth_question(count):
    """The box of a row of the Seismic tree ticked in a view in depth: {title,
    body, ok, cancel} (app/features/tick_question)."""
    what = "this object stays" if count == 1 else f"these {count} objects stay"
    return {"title": "View in depth",
            "body": (f"Nothing of the Seismic tree is converted to depth: {what} undrawn until the view is in time."
                     " Switch this view to time?"),
            "ok": "Switch the view to time", "cancel": "Cancel"}


class ViewDomain(Unit):
    """The server side of the Depth | Time switch of a 3D view's title bar
    (the widget `fesviz_title3dview`, app/views/render_panel), of the T / D
    tags on the rows of its data tree (app/views/widgets/data_tree) and of
    the questions a tick of the other domain asks; the scenes draw the
    view's domain (`attach`).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the tree, the render scheduler, the app's events
    and the multi-view. The rest is named:

    - `detect_crs(domain, codeless=True)`: the CRS of the objects of a domain (app/features/globe);
    - `publish_lazy_read()`: the tree on screen told what a tick read from a store (app/boot);
    - `occupancy`: who draws each grid, its `settle(view_id, rep)` deciding again (app/features/session_rows);
    - `ask(question, on_yes, on_no, on_third)`: the shared question box, None asks nothing (app/features/tick_question).
    """

    controllers = ("view_domain_object", "view_domain")
    watches = (
        # an object unticked goes back to its own domain; one ticked is converted in every view
        ("selected_paths", "_ticks_moved"),
        # the server's watchers follow the assembly's revisions, not its XML
        # (app/boot: the XML is the tree widget's payload) — `lazy_rev` too: an
        # ETP / OSDU object is listed first and read when ticked, and only then
        # does its node carry its CRS (the PO, 28/10: no domain over OSDU)
        ("assembly_rev lazy_rev", "_domains_held"),
    )
    events = (("view_closed", "_forget_view"),)
    # per view: its domain, the rows drawn converted, those of the other domain
    # undrawn and those of them it never converts; the domains the data holds
    owned_keys = {"ui_vdomain__": None, "converted_paths__": None, "undrawn_paths__": None,
                  "fixed_paths__": None, "ui_vdomains": []}

    def __init__(self, core, *, detect_crs, publish_lazy_read, occupancy, ask=None):
        self.scheduler = core.scheduler
        self.detect_crs = detect_crs
        self.publish_lazy_read = publish_lazy_read
        self.occupancy = occupancy
        self.ask = ask
        self.chosen = {}        # view -> the domain the view was switched to (its own choice)
        self.converted = {}     # view -> the selectors drawn converted with the law
        self.kept_own = {}      # view -> the selectors the reader keeps in their own domain
        super().__init__(core)
        self._wire_hooks()

    def _wire_hooks(self):
        """What the rest of the application calls of this unit, handed over
        through `ctx` (see the module); what it redraws when the model changes."""
        ctx = self.ctx
        ctx.time_depth_law_listeners = list(getattr(ctx, "time_depth_law_listeners", None) or []) + [
            self._law_changed]
        ctx.attach_view_domain = self.attach
        # the CRS a view names its axes and its readout after: its domain's
        ctx.view_crs = self.view_crs
        # the CRS of the objects of a domain, whatever a view shows them in
        ctx.domain_crs = self.domain_crs
        ctx.view_domain_tick = self.on_tick
        ctx.view_domain_own = self.own_of
        ctx.view_domain_keep_own = self.keep_own
        ctx.view_domain_of = self.domain_of
        ctx.view_domain_set = self.set_domain
        ctx.domain_of_path = self.domain_of_path

    def _forget_view(self, vid):
        """A closed view's domain, conversions and blocks kept in their own go.
        (`vid`: the event's keyword, app/core/lifecycle.)"""
        self.chosen.pop(vid, None)
        self.converted.pop(vid, None)
        self.kept_own.pop(vid, None)

    # ---- the domains -----------------------------------------------------------------

    def domain_of(self, view_id):
        """The domain `view_id` draws: the one it was switched to, else the
        view's state, depth by default."""
        if view_id in self.chosen:
            return self.chosen[view_id]
        domain = getattr(self.state, f"ui_vdomain__{view_id}", None)
        return domain if domain in (DEPTH, TIME) else DEPTH

    def domain_of_path(self, path):
        """"depth", "time" or None (no CRS, not in the tree)."""
        node_id = self.tree.find_node_id(path) if path else None
        return crs_reference.domain_of(self.tree, node_id) if node_id is not None else None

    def _held_domain(self, path):
        """The domain of what the row `path` draws: its own, or that of what
        it holds (a wellbore, a folder); None with no CRS, not in the tree."""
        node_id = self.tree.find_node_id(path) if path else None
        return crs_reference.domain_held(self.tree, node_id) if node_id is not None else None

    def _block_domain(self, selector):
        """The domain of the block `selector` (the scenes' `domain_of`), None
        when it cannot be read (said)."""
        try:
            return self._held_domain(selector)
        except Exception as exc:
            print(f"[fespp] view domain: block {selector!r} not read ({exc})", flush=True)
            return None

    def view_crs(self, view_id):
        """The CRS `view_id` names its axes and its readout after: its domain's."""
        return self.detect_crs(self.domain_of(str(view_id)), codeless=True)

    def domain_crs(self, domain):
        """The CRS of the objects of `domain`, whatever a view shows them in."""
        return self.detect_crs(domain, codeless=True)

    def _domains_loaded(self):
        """The domains the loaded data holds, read on the server's tree —
        not on the XML sent to the browser, which an ETP read leaves behind
        (app/boot._publish_lazy_read sends it again only for what the tree
        draws). An object listed but not read yet may carry none."""
        out = set()
        for node_id, _children in self.tree.iter_nodes():
            domain = self.tree.find_attribute_value(node_id, "vdomain")
            if domain in (DEPTH, TIME):
                out.add(domain)
                if len(out) == 2:
                    break
        return sorted(out)

    def _domains_held(self, **_changes):
        """The domains the loaded data holds: one the view is not in, and
        its title bar offers the switch."""
        held = self._domains_loaded()
        if held != list(self.state.ui_vdomains or []):
            self.state.ui_vdomains = held

    def _tree_lacks_domain(self, paths):
        """Whether an object of `paths` (its row, what is under it, what
        it hangs under) carries a domain on the server the tree on screen
        does not show: an ETP object read by its tick, its CRS with it."""
        xml = self.state.assembly_xml or ""
        assembly = getattr(self.tree, "_data_assembly", None)
        if assembly is None or not paths:
            return False
        try:
            for path in paths:
                node_id = self.tree.find_node_id(path)
                if node_id is None:
                    continue
                for node in _lineage(assembly, node_id):
                    if not (assembly.GetAttributeOrDefault(node, "vdomain", "") or ""):
                        continue
                    if not re.search(r"<" + re.escape(assembly.GetNodeName(node)) + r"\b[^>]*\bvdomain=", xml):
                        return True
        except Exception as exc:
            print("[fespp] view domain: the tree's domains not compared:", exc, flush=True)
        return False

    # ---- the blocks of a view --------------------------------------------------------

    def _law_key(self):
        """The key of the velocity model the convert stage reads
        (units/time_depth registers it), "" when the model cannot convert."""
        return self._hook("time_depth_cube_key", "")

    def _scene_of(self, view_id):
        """The BlockScope scene of the view, or None."""
        return (getattr(self.ctx, "blockscope_scenes", None) or {}).get(view_id)

    def _flats_of(self, selector):
        """The flat indices of the block `selector` in the composite (the scenes' `flats_of`)."""
        index = getattr(self.ctx, "assembly_index", None)
        return index.flat_indices(selector) if index is not None else ()

    def _selector_of(self, path):
        """The block the composite draws for `path`: its representation."""
        node_id = self.tree.find_node_id(path) if path else None
        representation = self.tree.find_representation_node(node_id) if node_id is not None else None
        return self.tree.find_path(representation) if representation is not None else path

    def _rows_of(self, selector):
        """The tree rows that say a block is drawn converted: its own, and
        the grid's row when the block is a grid's geometry (the PO, 02/11:
        T→D on the geometry and on the representation)."""
        out = [selector]
        node_id = self.tree.find_node_id(selector)
        container = self.tree.find_parent_node_id_with_type(node_id, "GridContainer") if node_id is not None else None
        if container is not None and container != node_id:
            path = self.tree.find_path(container)
            if path:
                out.append(path)
        return out

    def _seismic(self, selectors):
        """The selectors of `selectors` the Seismic tree files, never converted:
        the lattice IJK grids and what they hold (`tree.lattice_rows`, the
        one rule of that family, engine/tree_families)."""
        rows = list(getattr(self.tree, "lattice_rows", None) or ())
        return {selector for selector in selectors if rows and node_facts.is_under(selector, rows)}

    def _paths_of(self, view_id):
        """The rows ticked, and those whose eye is open in `view_id`."""
        return set(getattr(self.state, "selected_paths", None) or ()) | set(
            getattr(self.state, f"visible_paths__{view_id}", None) or ())

    def _to_convert(self, view_id):
        """The blocks `view_id` holds of the domain it does not draw: they are
        drawn converted, but for those the reader keeps in their own and the
        rows of the Seismic tree; none in a view in time, none with no active
        model."""
        mine = self.domain_of(view_id)
        if mine == TIME or not self._law_key():
            return set()
        selectors = {self._selector_of(path) for path in self._paths_of(view_id)
                     if self.domain_of_path(path) not in (None, mine)} - self.kept_own.get(view_id, set())
        return selectors - self._seismic(selectors)

    def _waiting(self, view_id):
        """How many objects in time `view_id`, in depth, holds undrawn for want
        of an active velocity model."""
        if self.domain_of(view_id) != DEPTH or self._law_key():
            return 0
        selectors = {self._selector_of(path) for path in self._paths_of(view_id)
                     if self.domain_of_path(path) == TIME} - self.kept_own.get(view_id, set())
        return len(selectors - self._seismic(selectors))

    # ---- what the view draws ---------------------------------------------------------

    def attach(self, view_id, scene):
        """The scene of `view_id` draws the view's domain (view_wiring calls this
        on every scene it makes, the Globe's included), the objects it draws
        converted (in a view in depth alone) and the law they are converted
        with."""
        scene.domain_of = self._block_domain
        scene.vdomain = self.domain_of(view_id)
        scene.converted = set(self.converted.get(view_id, ())) if scene.vdomain == DEPTH else set()
        scene.convert_cube = self._law_key()
        scene.flats_of = self._flats_of

    def publish_undrawn(self, view_id):
        """The ticked objects of the other domain `view_id` does not draw (kept in
        their own): their rows in the tree carry no eye until the view switches
        to their domain or they are converted. Those this view never converts
        — a row of the Seismic tree, anything in a view in time — are said
        apart: their tag is no button."""
        view_id = str(view_id)
        mine = self.domain_of(view_id)
        converted = self.converted.get(view_id, set())
        kept = {path: self._selector_of(path) for path in self._paths_of(view_id)
                if self._held_domain(path) not in (None, mine)}
        kept = {path: selector for path, selector in kept.items() if selector not in converted}
        never = set(kept.values()) if mine == TIME else self._seismic(set(kept.values()))
        for name, rows in ((f"undrawn_paths__{view_id}", kept),
                           (f"fixed_paths__{view_id}", {path: selector for path, selector in kept.items()
                                                        if selector in never})):
            out = sorted({row for path, selector in rows.items() for row in (path, *self._rows_of(selector))})
            if out != list(getattr(self.state, name, None) or []):
                self.state[name] = out

    def _publish_converted(self, view_id):
        """The rows drawn converted NOW: an object of the view's own domain
        wears its plain tag, whatever it was converted for before."""
        mine = self.domain_of(view_id)
        rows = sorted({row for selector in (self.converted.get(view_id, ()) if mine == DEPTH else ())
                       if self._block_domain(selector) not in (None, mine) for row in self._rows_of(selector)})
        if rows != list(getattr(self.state, f"converted_paths__{view_id}", None) or []):
            self.state[f"converted_paths__{view_id}"] = rows

    def _redraw(self, view_id):
        """The scene of `view_id` projected again on its domain; the grids drawn
        by their isolate (a slicer, a threshold) follow."""
        self.publish_undrawn(view_id)
        self._publish_converted(view_id)
        scene = self._scene_of(view_id)
        if scene is not None:
            self.attach(view_id, scene)
            scene.reconcile()
        for (isolated_in, rep) in list((getattr(self.ctx, "grid_isolates", None) or {}).keys()):
            if isolated_in == view_id:
                self.occupancy.settle(view_id, rep)
        # its axes lettered after the CRS of its domain: T, its time unit; the
        # model's columns follow the domain (units/time_depth_pins), and the
        # wells' heads (app/features/eye_pass)
        for hook in ("apply_axes_labels", "time_depth_pins_refresh", "wellheads_follow"):
            self._hook(hook, None, view_id)
        self.scheduler.mark_dirty(view_id)

    def _law_changed(self):
        """The active model edited, chosen or gone: the views redraw what it
        converts — what waited for a model is converted, what was converted
        with the one gone goes back to its own domain."""
        multi_view = self.multi_view()
        active = bool(self._law_key())
        for view_id in (multi_view.view_ids() if multi_view is not None else list(self.converted)):
            selectors = self.converted.setdefault(view_id, set())
            fresh = self._to_convert(view_id) - selectors
            if not active and selectors:
                selectors.clear()
                self._redraw(view_id)
            elif active and (selectors or fresh):
                selectors.update(fresh)
                self._redraw(view_id)
        self.scheduler.flush()

    def set_domain(self, view_id, domain):
        """`view_id` draws the objects of `domain`, its camera kept: ONE camera for
        both domains, never recentred by a switch (the PO, 29/10: the view
        is framed once, on the first object it draws)."""
        view_id = str(view_id)
        if domain not in (DEPTH, TIME):
            return
        old = self.domain_of(view_id)
        if domain != old:
            _journal(view_id, f"the view goes from {old} to {domain}")
        self.chosen[view_id] = domain
        scene = self._scene_of(view_id)
        unchanged = domain == old and (scene is None or scene.vdomain == domain)
        self.state[f"ui_vdomain__{view_id}"] = domain
        if unchanged:
            return
        self.converted.setdefault(view_id, set()).update(self._to_convert(view_id))
        self._redraw(view_id)
        if view_id not in per_view_state.FRAMED and scene is not None and scene.shown_selectors():
            # the first objects this view draws: framed on them, as a load
            # frames a view's first data (app/features/eye_pass)
            self.controller.nav_reset(view_id)
            per_view_state.FRAMED.add(view_id)
        self.scheduler.flush()

    # ---- the gestures ----------------------------------------------------------------

    def view_domain(self, view_id, domain):
        """The title bar's Depth | Time switch (Title3dView `set-domain`): the
        view switches, nothing asked. In depth with no active model its
        objects in time stay undrawn, their tag saying T."""
        try:
            self.set_domain(view_id, domain)
        except Exception as exc:
            print(f"[fespp] view domain error ({view_id}):", exc, flush=True)

    def view_domain_object(self, path, view_id):
        """A click on the tag of an object of the other domain: drawn converted
        in this view, or kept in its own."""
        view_id = str(view_id or "")
        if self.domain_of(view_id) == TIME:
            return      # nothing is converted to time
        selector = self._selector_of(path)
        if self._seismic({selector}):
            return      # nor a row of the Seismic tree to depth
        converted, own = self.converted.setdefault(view_id, set()), self.kept_own.setdefault(view_id, set())
        if selector in converted:
            converted.discard(selector)
            own.add(selector)
        elif not self._law_key():
            self._say_no_model(view_id, 1)
            return
        else:
            own.discard(selector)
            converted.add(selector)
        self._redraw(view_id)
        self.scheduler.flush()

    def own_of(self, view_id):
        """A document's: the blocks kept in their own domain in `view_id`, sorted."""
        return sorted(self.kept_own.get(str(view_id), ()))

    def keep_own(self, view_id, selectors):
        """A document's: the blocks kept in their own domain in `view_id`."""
        view_id = str(view_id)
        self.kept_own[view_id] = set(selectors or ())
        self.converted.setdefault(view_id, set()).difference_update(self.kept_own[view_id])
        self._redraw(view_id)

    def _ticks_moved(self, selected_paths=None, **_changes):
        """An object unticked is no longer drawn converted: its row goes back
        to its own domain. One ticked, in any view, is converted in the others
        too, for the day their eye opens on it."""
        loaded = {self._selector_of(path) for path in (selected_paths or ()) if path}
        multi_view = self.multi_view()
        for view_id in (multi_view.view_ids() if multi_view is not None else ()):
            selectors = self.converted.setdefault(view_id, set())
            gone, fresh = selectors - loaded, self._to_convert(view_id) - selectors
            selectors.difference_update(gone)
            self.kept_own.get(view_id, set()).intersection_update(loaded)
            selectors.update(fresh)
            if gone:
                self._redraw(view_id)
            elif fresh:
                self._publish_converted(view_id)
                self.publish_undrawn(view_id)
                scene = self._scene_of(view_id)
                if scene is not None:
                    self.attach(view_id, scene)
        self.scheduler.flush()

    # ---- a tick ----------------------------------------------------------------------

    def on_tick(self, view_id, added):
        """Objects ticked in the data tree of `view_id`. The first objects of an
        empty view give it their domain, nothing asked. In a view in depth
        that draws something, those in time are drawn converted with the
        law; without a law they stay undrawn and a box says why. In a view
        in time, those in depth stay undrawn and a box offers the view in
        depth. A row of the Seismic tree is never converted: in a view in
        depth it stays undrawn and a box offers the view in time — unless
        the box of the objects no model converts, which offers it too,
        stands."""
        view_id = str(view_id)
        if self._tree_lacks_domain(added):
            # read by the tick, with its CRS: the tree on screen says its domain
            self.publish_lazy_read()
        mine = self.domain_of(view_id)
        self.publish_undrawn(view_id)
        # a wellbore, a folder: of the domain of what it holds
        theirs = [path for path in added if self._held_domain(path) not in (None, mine)]
        if not theirs:
            return
        if self._first_objects(view_id, added, mine):
            _journal(view_id, "empty, the view takes the domain of the first objects ticked")
            self.set_domain(view_id, TIME if mine == DEPTH else DEPTH)
            return
        if mine == TIME:
            # counted by object: its properties are its representation's, and
            # a wellbore is one, whatever it holds
            self._say_in_time(view_id, len(_outermost({self._selector_of(path) for path in theirs})))
            return
        seismic = self._seismic({self._selector_of(path) for path in theirs})
        others = [path for path in theirs if self._selector_of(path) not in seismic]
        if others and not self._law_key():
            self._say_no_model(view_id)
            return
        if others:
            self._convert(view_id, others)
        self._say_in_depth(view_id, len(seismic))

    def _first_objects(self, view_id, added, mine):
        """Whether `added`, none of them of the domain `mine` the view is in,
        are the first objects `view_id` draws: empty, it shows nothing in its
        domain — nothing of it, nothing converted, nothing that has no
        domain — and the Time-depth model's view is not working in it (its
        columns, its preview are drawn there)."""
        if any(self._held_domain(path) == mine for path in added):
            return False
        if view_id in self._hook("time_depth_card_views", ()):
            return False
        new = [self._selector_of(path) for path in added] + list(added)
        scene = self._scene_of(view_id)
        if scene is not None:
            # what the scene draws in the view's domain, the objects just ticked aside
            return all(node_facts.is_under(selector, new) for selector in scene.shown_selectors())
        converted = self.converted.get(view_id, set())
        for path in getattr(self.state, f"visible_paths__{view_id}", None) or ():
            selector = self._selector_of(path)
            if node_facts.is_under(selector, new):
                continue
            if self._held_domain(path) in (None, mine) or selector in converted:
                return False
        return True

    def _convert(self, view_id, paths):
        """`paths` (objects of the other domain) drawn in `view_id` converted
        with the time-depth law — the tree says so (`converted_paths__`)."""
        view_id = str(view_id)
        selectors = {self._selector_of(path) for path in paths if path} - self.kept_own.get(view_id, set())
        selectors -= self._seismic(selectors)
        if not selectors:
            return
        self.converted.setdefault(view_id, set()).update(selectors)
        self._publish_converted(view_id)
        _journal(view_id, f"{len(selectors)} object(s) converted with the law")
        self._redraw(view_id)
        self.scheduler.flush()

    # ---- the questions ---------------------------------------------------------------

    def _say_no_model(self, view_id, count=None):
        """The box of a view in depth asked for objects in time (`count`,
        those it holds undrawn when None) with no active model: the model's
        view, the view in time, or nothing."""
        count = self._waiting(view_id) if count is None else count
        if not count or self.ask is None:
            return
        _journal(view_id, f"{count} object(s) in time and no active velocity model, asked")
        self.ask(no_model_question(count), self._open_model_view, None, partial(self.set_domain, view_id, TIME))

    def _open_model_view(self):
        """The T→D model's view opened (app/features/view_doors)."""
        door = getattr(self.controller, "open_time_depth", None)
        if door is not None:
            door()

    def _say_in_time(self, view_id, count):
        """The box of a view in time asked for `count` objects in depth: the
        view in depth, or nothing — they stay ticked, undrawn."""
        if count and self.ask is not None:
            _journal(view_id, f"{count} object(s) in depth ticked in a view in time, asked")
            self.ask(in_time_question(count), partial(self.set_domain, view_id, DEPTH), None)

    def _say_in_depth(self, view_id, count):
        """The box of a view in depth asked for `count` rows of the Seismic
        tree: the view in time, or nothing — they stay ticked, undrawn."""
        if count and self.ask is not None:
            _journal(view_id, f"{count} object(s) of the Seismic tree ticked in a view in depth, asked")
            self.ask(in_depth_question(count), partial(self.set_domain, view_id, TIME), None)


def _journal(view_id, text):
    """A line of the session's journal on the domain of `view_id`."""
    print(f"[fespp] journal domain ({view_id}): {text}", flush=True)


def _lineage(assembly, node_id):
    """`node_id`, every node under it and every node it hangs under, in `assembly`."""
    nodes = [node_id] + list(assembly.GetChildNodes(node_id, True))
    up = assembly.GetParent(node_id)
    while up is not None and up > 0:
        nodes.append(up)
        up = assembly.GetParent(up)
    return nodes


def _outermost(selectors):
    """The selectors of `selectors` under none of the others: one per object."""
    return {selector for selector in selectors
            if not any(other != selector and selector.startswith(other + "/") for other in selectors)}
