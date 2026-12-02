"""A velocity model the session generated as a grid the reader holds: written
as RESQML by fesapi (engine/resqml_epc: an IjkGridRepresentation with a
lattice geometry and its velocity property) and read by the reader, so the 3D
view draws it, and slices it, as any grid. A lattice grid, its row is in the
Seismic tree with the data's (engine/tree_families); the 3D view in use shows
it while the model's view is open — that view closed, its eyes close and its
row stays, read —, and its files are saved from its row's menu ("Save as
EPC", app/views/widgets/data_tree).

The reader can neither forget a file nor read again an object it holds
(the same uuids read twice crash the plugin): every change of a model
writes a NEW version, new uuids, read like an import — one second after
the last change. The versions before it are
taken out of the views (unticked) and out of the tree (`ui_hidden_tree_rows`),
so one row stands for each model of the session
(units/time_depth/models): what was ticked and shown of the last
version is ticked and shown of the new one. The 3D view in use, the model's view open,
follows the model made active; what the others show is theirs.

The model the conversions read is the one the session keeps read: its row is
ticked as soon as it is in the tree, and the model it took over from is
unticked then, not before — left for the inputs of a new one ("New velocity
model"), a model goes on converting, ticked, its eyes closed in the view in
use, until the new one is generated or another is chosen. A tree's untick of
its grid or of its velocity is refused and says why (`ctx.untick_vetoes`,
app/features/tick_question): unticked, it would convert all the same, the
tree saying it is not read.

A model is written as soon as it is generated, in a session that reads a
store as in one that reads files: the file reader takes the model's file
beside the store (engine/sources/merged_source).

State:  ``ui_hidden_tree_rows`` (the containers of the versions a later one
        replaced: no tree lists them), ``ui_model_tree_rows`` (those of
        every version of every model: what Data health and the Statistics
        view leave out),
        ``ui_cube_tree`` = {row (the container of the active model's version
        in the tree), grid, prop (its paths), download ([the .epc's URL, the
        .h5's]), cells [nx, ny, nk], parked [{row, download}] the others};
        ``ui_active_model_row``, the tree row of the velocity model the
        conversions read (the session's, or a grid of the data read as it
        is), "" while none converts: its title says so in the data trees.
Hooks:  ``ctx.time_depth_tree_rows()`` the containers of every version of
        every model; ``ctx.time_depth_tree_unoffered()`` those no tree lists
        (the versions gone);
        ``ctx.time_depth_tree_active_rows()`` those of the active model;
        ``ctx.time_depth_tree_owner(path)`` the model whose row holds `path`;
        ``ctx.time_depth_tree_grids()`` the uuids of their grids;
        ``ctx.time_depth_tree_current()`` the active model's version | None;
        ``ctx.time_depth_tree_uuids(mid)`` those of model `mid`'s version;
        ``ctx.time_depth_tree_left(mid)`` model `mid` is no longer the active one;
        ``ctx.time_depth_tree_forget()`` a document replaces the models;
        ``ctx.time_depth_tree_renamed()`` the uuids a document saved and
        those its models have now; ``ctx.time_depth_tree_start()`` /
        ``ctx.time_depth_tree_write()`` the models into the tree, now (a
        document restored); ``ctx.time_depth_card_views()`` the 3D view in
        use while the model's view is open; ``ctx.time_depth_show(vid)`` the
        model's view opened over `vid`.
"""
import asyncio
import os
import uuid as _uuid
from functools import partial
from urllib.parse import quote

from fesviz.engine import node_facts, tree_families, view_routing
from fesviz.units.base import Unit

DELAY = 1.0             # s after the last change of a model already in the tree
VIEW = "timedepth"      # the model's view (app/views/views_config)


class TimeDepthTree(Unit):
    """The server side of the session's velocity models in the data trees
    (their rows hidden or titled, "Save as EPC": app/views/widgets/data_tree)
    and in the 3D view in use while the model's view is open.

    `core` (app/core/context.Core) gives the shared services: the state, the
    controller, `ctx`, the tree, the eyes, the activation, the cards, the
    panels' trees and the multi-view. It takes nothing else: it reads the
    T→D model view's card (units/time_depth) through `ctx`, and the rest of
    the application calls it there (`_wire_hooks`)."""

    watches = (
        # the model's view opened or closed, the 3D view in use changed
        ("ui_open_view_kinds fespp_last_render_panel_id", "_view_opened"),
        # a file read anew, everything cleared
        ("assembly_rev", "_forgotten"),
    )
    # the rows of the models the trees hide, leave out, save, and name as the
    # one the conversions read (see the module)
    owned_keys = {"ui_hidden_tree_rows": [], "ui_model_tree_rows": [], "ui_cube_tree": {},
                  "ui_active_model_row": ""}

    def __init__(self, core):
        self.eyes = core.eyes
        self.activation = core.activation
        self.cards = core.cards
        self.panel_trees = core.panel_trees
        self.started = False        # the models go into the tree
        # model id -> {"version": the number of its last one, "current": its
        # version in the tree | None, "old": those a later one replaced}
        self.versions = {}
        self.gone = []              # the versions of the models a document replaced
        # the active model's version a document replaced: the model again when
        # the session restored is the one that saved it
        self.replaced = None
        self.timer = None           # the wait before the next version
        self.said = ""              # what went wrong last, said once
        self.card_in = set()        # the 3D view in use while the model's view is open
        self.show_in = set()        # the views that draw the model once it is in the tree
        self.grids = set()          # the uuids of the grids written
        self.last_version = 0       # the last number of the versions a document replaced
        # the model the view edits as last seen, and the one the session keeps
        # read as the converting one
        self.edited = None
        self.read_for = None
        self.was_open = False       # the model's view, as last seen
        super().__init__(core)
        self._wire_hooks()
        self.start()

    def _wire_hooks(self):
        """What the rest of the application calls of this unit, handed over
        through `ctx` (see the module); what it does when the model changes."""
        ctx = self.ctx
        ctx.time_depth_law_listeners = list(getattr(ctx, "time_depth_law_listeners", None) or []) + [
            self.due, self._publish_active, self._edited_moved]
        ctx.untick_vetoes = list(getattr(ctx, "untick_vetoes", None) or []) + [self._stays_read]
        ctx.time_depth_tree_rows = self.rows
        ctx.time_depth_tree_unoffered = self.gone_rows
        ctx.time_depth_tree_active_rows = self.active_rows
        ctx.time_depth_tree_uuids = self.uuids
        ctx.time_depth_tree_owner = self.owner
        ctx.time_depth_tree_left = self.left
        ctx.time_depth_tree_forget = self.forget
        ctx.time_depth_tree_renamed = self.renamed
        ctx.time_depth_tree_current = self.current
        ctx.time_depth_tree_grids = self.grid_uuids
        ctx.time_depth_tree_start = self.start
        # the 3D view in use while the model's view is open: where a model not
        # generated yet is shown, no row of the tree for it (units/time_depth_pins)
        ctx.time_depth_card_views = self.card_views
        ctx.time_depth_show = self.show
        ctx.time_depth_tree_write = self.write

    # ---- the versions of the models --------------------------------------------------

    def _versions_of(self, model_id):
        """The versions of model `model_id`, numbered after those a document
        replaced: their files are read already, and the reader skips a name it has."""
        return self.versions.setdefault(model_id, {"version": self.last_version, "current": None, "old": []})

    def _active_versions(self):
        """The versions of the active model; with none active, none."""
        model_id = self.ctx.time_depth_model_id()
        return self._versions_of(model_id) if model_id is not None else {"version": 0, "current": None, "old": []}

    def current(self):
        """The active model's version in the tree, None."""
        return self._active_versions()["current"]

    def uuids(self, model_id):
        """{crs, grid, prop, hdf} of model `model_id`'s version in the tree, None."""
        return (self._versions_of(model_id)["current"] or {}).get("ids")

    def grid_uuids(self):
        """The uuids of the grids written: the model's own, no data to read a zone from."""
        return self.grids

    def card_views(self):
        """The 3D view in use while the model's view is open (none closed)."""
        return set(self.card_in)

    def _say(self, text):
        """What went wrong putting the velocity model in the tree, in the model's
        note (said once per cause)."""
        if text == self.said:
            return
        self.said = text
        print(f"[fespp] velocity model in the tree: {text}", flush=True)
        self.ctx.time_depth_law_note(f"velocity model not put in the tree: {text}")

    def _in_tree(self):
        """The version in the tree is the velocity model as it stands."""
        key = self._hook("time_depth_cube_key", "")
        current = self.current()
        return bool(key) and current is not None and current.get("key") == key

    def _working(self, on):
        """The pill at the bottom of the page (fesviz.__main__) while a
        version is on its way: seconds with nothing else to see."""
        verb = "Updating" if self.current() is not None else "Creating"
        self.state.ui_work_note = f"{verb} the velocity model…" if on else ""
        self.state.flush()

    # ---- a new version ---------------------------------------------------------------

    def start(self):
        """The model goes into the tree from now on."""
        if self.started:
            return
        self.started = True
        self.due()

    def due(self):
        """The model changed: a new version in DELAY s, the earlier wait
        dropped; its first version at once, there is nothing to gather. Outside
        the server's loop (a unit test) nothing waits."""
        if not self.started or self._hook("time_depth_cube", None) is None:
            return
        loop = _event_loop()
        if loop is None:
            return
        if self.timer is not None:
            self.timer.cancel()
        self.timer = loop.call_later(DELAY if self.current() is not None else 0.05, self._fire)
        if not self._in_tree():
            self._working(True)

    def _fire(self):
        """The wait is over: the models written, the pill gone."""
        self.timer = None
        with self.state:
            try:
                self.write()
            finally:
                self._working(False)

    def write(self):
        """Each velocity model the tree does not hold as it stands written as a
        new version and read, the active one first."""
        waiting = [model for model in self.ctx.time_depth_models() if model[2] is not None
                   and (self._versions_of(model[0])["current"] or {}).get("key") != model[3]]
        if not waiting:
            return
        for model in waiting:
            if not self._write_one(*model):
                break
        self._gone_ticked_again()
        self.publish()
        self._show_model()
        self._active_stays_read()

    def _gone_ticked_again(self):
        """A version gone ticked again (a session saved with it, restored on
        top of the ones since): its row is hidden, the version in the tree
        takes what it holds."""
        selected = getattr(self.state, "selected_paths", None) or ()
        for versions in self.versions.values():
            for gone in versions["old"]:
                if versions["current"] is not None and any(
                        node_facts.is_under(path, [gone["container"]]) for path in selected):
                    self._swap(gone, versions["current"])

    def _write_one(self, model_id, title, cube, key):
        """Model `model_id` as a new version; its last one swapped for it in the
        selection and the views. False when it could not be."""
        mine = self._versions_of(model_id)
        # the uuids a session saved, while nothing here holds them: what it
        # ticked and showed of the model then finds it where it was
        ids = self.ctx.time_depth_model_uuids(model_id) or {}
        kept = self.replaced
        if (kept is not None and kept["ids"].get("grid") == ids.get("grid")
                and kept.get("sig") == cube.signature()):
            # restored over the session that saved it: that version is the model
            self.replaced, mine["current"] = None, {**kept, "key": key}
            return True
        number = mine["version"] + 1
        if not ids.get("grid") or self.tree.find_node_id_by_uuid(ids["grid"]) is not None:
            ids = {name: str(_uuid.uuid4()) for name in ("crs", "grid", "prop", "hdf")}
        self.grids.add(ids["grid"])
        new = self._read_version(f"velocity-model-{model_id}-v{number}", title, cube, ids, key)
        if new is None:
            return False
        mine["version"], self.said = number, ""
        old, mine["current"] = mine["current"], new
        if old is None and model_id == self.ctx.time_depth_model_id():
            old, self.replaced = self.replaced, None
        if old is not None:
            mine["old"].append(old)
            self._swap(old, new)
        print(f"[fespp] journal velocity model: version {number} in the tree ({new['container']})", flush=True)
        return True

    def _read_version(self, stem, title, cube, ids, key):
        """`cube` written as the package `stem` under the uuids `ids` and read:
        its version in the tree, None when it could not be (said)."""
        from fesviz.engine import resqml_epc
        from fesviz.engine.io.temp_dir import temp_dir
        spec = {"dir": os.path.join(temp_dir, "exports"), "stem": stem, "title": title,
                "x0": cube.x0, "x1": cube.x1, "y0": cube.y0, "y1": cube.y1, "nx": cube.nx, "ny": cube.ny,
                "z": cube.t.tolist(), "v": cube.v.tolist(), "domain": "time", "uuids": ids}
        written = resqml_epc.write_cube(spec)
        if "error" in written:
            self._say(written["error"])
            return None
        load = getattr(self.controller, "load_epc_file", None)
        report = (load(written["epc"]) or {}) if load is not None else {"failure": "no reader"}
        if report.get("failure"):
            self._say(report["failure"])
            return None
        new = {"ids": ids, "container": self._path_of_uuid(ids["grid"], container=True),
               "grid": self._path_of_uuid(ids["grid"]), "prop": self._path_of_uuid(ids["prop"]),
               "epc": os.path.basename(written["epc"]), "h5": os.path.basename(written["h5"]),
               "cells": list(written.get("cells") or []), "key": key, "sig": cube.signature()}
        if not new["container"]:
            self._say("the reader read the package but the tree does not hold it")
            return None
        return new

    def _path_of_uuid(self, uuid, container=False):
        """The tree path of the object `uuid` — of its grid's container when
        `container` —, "" when the tree has none."""
        node_id = self.tree.find_node_id_by_uuid(uuid)
        if node_id is None:
            return ""
        if container:
            container_id = self.tree.find_parent_node_id_with_type(node_id, "GridContainer")
            node_id = container_id if container_id is not None else node_id
        return self.tree.find_path(node_id) or ""

    # ---- the model the session keeps read --------------------------------------------

    def left(self, model_id):
        """Model `model_id` gave way to the active one: the 3D view in use,
        showing it, shows this one instead, as soon as it is in the tree."""
        old = self._versions_of(model_id)["current"]
        if old is not None:
            for view_id in self.card_in:
                if self._close_eyes(view_id, [old["container"]]):
                    self.show_in.add(view_id)
        self.publish()
        self._show_model()
        self._active_stays_read()

    def _active_stays_read(self):
        """The model the conversions read is the one the session keeps read:
        once its version is in the tree its row is ticked, and the model it
        took over from is unticked — then, not before. A grid of the data
        read as it is is ticked by its own choice."""
        model_id = self._hook("time_depth_converting_id", None)
        if model_id is None or model_id == self.read_for:
            return
        data = self._hook("time_depth_data_grid", "")
        current = None if data else self._versions_of(model_id)["current"]
        if not data and (current is None or current.get("key") != self.ctx.time_depth_cube_key()):
            return
        selected = self._selected()
        old = self._versions_of(self.read_for)["current"] if self.read_for is not None else None
        kept = [path for path in selected if old is None or not node_facts.is_under(path, [old["container"]])]
        if current is not None and not any(node_facts.is_under(path, [current["container"]]) for path in kept):
            kept.append(current["container"])
        self.read_for = model_id
        if kept != selected:
            self.controller.select_paths(kept)

    def _stays_read(self, before, after):
        """A tree's untick taking `before` to `after` (paths) would unload
        the model the conversions read: ([its rows to tick again], why);
        ([], "") when its grid and its velocity stay ticked."""
        row = self._active_row()
        if not row:
            return [], ""
        data = self._hook("time_depth_data_grid", "")
        if data:
            needed = [data, self.ctx.time_depth_data_velocity()]
        else:
            current = self._versions_of(self.ctx.time_depth_converting_id())["current"]
            needed = [current["grid"], current["prop"]]
        now = set(after)
        if not any(path and path in before and path not in now for path in needed):
            return [], ""
        node_id = self.tree.find_node_id(row)
        name = (self.tree.find_title(node_id) if node_id is not None else "") or "The velocity model"
        return ([path for path in before if path not in now and node_facts.is_under(path, [row])],
                f"{name} stays checked: it is the active T→D model, the conversions read it."
                " Generate or choose another velocity model first, or close its eye to hide it.")

    def _edited_moved(self):
        """The model the view edits changed — generated, chosen: the 3D view
        in use, the model's view open, shows it as soon as it is in the tree,
        whatever it showed of the one before."""
        edited = self.ctx.time_depth_model_id()
        if edited != self.edited:
            self.edited = edited
            if edited is not None:
                self.show_in |= self.card_in
        self._show_model()
        self._active_stays_read()

    # ---- a document ------------------------------------------------------------------

    def forget(self):
        """A document replaces the session's models: their rows go, and what
        was shown of the active one goes to the next version written."""
        self.edited, self.read_for = None, None
        active = self.current()
        for versions in self.versions.values():
            self.gone += versions["old"]
            parked = versions["current"]
            if parked is not None and parked is not active:
                self.gone.append(parked)
                self._unticked(parked)
        self.replaced = active
        self.last_version = max([self.last_version, *(versions["version"] for versions in self.versions.values())])
        self.versions = {}

    def renamed(self):
        """{uuid a document saved: the one its model has now}. Restored over a
        session that has moved on since, a version still holds the saved uuids, and
        the same uuids read twice crash the plugin: the model is written under others."""
        out = {}
        for model_id, *_rest in self.ctx.time_depth_models():
            saved = self.ctx.time_depth_model_uuids(model_id) or {}
            now = (self._versions_of(model_id)["current"] or {}).get("ids") or {}
            out.update({saved[name]: now[name] for name in ("grid", "prop")
                        if saved.get(name) and now.get(name) and saved[name] != now[name]})
        return out

    # ---- the views -------------------------------------------------------------------

    def show(self, view_id):
        """The model's view opened, `view_id` the 3D view in use: the active
        model comes with it, and the Seismic tree when the data holds a lattice grid."""
        self.show_in.add(str(view_id))
        self.ctx.time_depth_ensure_zone()
        self.start()
        if getattr(self.state, "ui_cube_grid_rows", None):
            self._seismic_card(str(view_id))
        self._show_model()

    def _show_model(self):
        """The views asking for it (`show`) draw the model once it is in the
        tree: its grid ticked, the eyes of its geometry and velocity open, the
        Values card on it. It waits for the version of the model as it stands
        (a zone just given, a TDLaw edited), and for a zone: a model around
        nothing would take the view's framing."""
        current = self.current()
        law = getattr(self.ctx, "time_depth_law", None)
        if current is None or not self.show_in or law is None or law().extent_in_use() is None:
            return
        if current.get("key") != self.ctx.time_depth_cube_key():
            return
        view_ids, self.show_in = self.show_in, set()
        row = current["container"]
        selected = self._selected()
        ticked = any(node_facts.is_under(path, [row]) for path in selected)
        for view_id in view_ids:
            self.activation.ticked(view_id, [row])
            self._seismic_card(view_id)
            if ticked:
                eyes = self.eyes.get(view_id)
                self.eyes.set(view_id, eyes + [path for path in (current["grid"], current["prop"]) if path not in eyes])
        if not ticked:
            self.controller.select_paths(selected + [row])

    def _seismic_card(self, view_id):
        """The Seismic tree card of `view_id` open: where the lattice grids,
        the models among them, are listed."""
        self.cards.open(view_id, tree_families.SEISMIC)

    def _close_eyes(self, view_id, rows):
        """The eyes of `view_id` on what `rows` hold closed: True when one was open."""
        eyes = self.eyes.get(view_id)
        kept = [path for path in eyes if not node_facts.is_under(path, rows)]
        if len(kept) == len(eyes):
            return False
        self.eyes.set(view_id, kept)
        return True

    def _eyes_closed(self):
        """The models leave the views: their eyes close, they stay read."""
        rows = list(self._current_rows())
        multi_view = self.multi_view()
        for view_id in (multi_view.view_ids() if multi_view is not None and rows else []):
            self._close_eyes(view_id, rows)

    def _selected(self):
        """The rows ticked, a list of their own."""
        return list(getattr(self.state, "selected_paths", None) or [])

    def _unticked(self, version):
        """`version` leaves the selection (unloaded), and with it the views."""
        selected = self._selected()
        kept = [path for path in selected if not node_facts.is_under(path, [version["container"]])]
        if kept != selected:
            self.controller.select_paths(kept)

    def _swap(self, old, new):
        """What was ticked and shown of `old`, what a panel holds of it, is
        ticked, shown and held of `new`; `old` leaves the selection (unloaded)."""
        moved = partial(_moved_path, old=old, new=new)
        of_old = partial(_under_version, version=old)
        self.panel_trees.move(moved)
        selected = self._selected()
        if any(of_old(path) for path in selected):
            self.controller.select_paths([path for path in selected if not of_old(path)]
                                         + [moved(path) for path in selected if of_old(path)])
        multi_view = self.multi_view()
        for view_id in (multi_view.view_ids() if multi_view is not None else []):
            self._swap_in_view(view_id, moved, of_old)
        self._reload_maps()

    def _swap_in_view(self, view_id, moved, of_old):
        """In `view_id`, what is of the old version `of_old` says moved to the
        new one: the eyes, the node the cards follow, the Values card's rows,
        the node of each tab."""
        state = self.state
        name = f"visible_paths__{view_id}"
        visible = list(getattr(state, name, None) or [])
        if any(of_old(path) for path in visible):
            state[name] = ([path for path in visible if not of_old(path)]
                           + [moved(path) for path in visible if of_old(path)])
        # the node the cards follow follows the grid
        active = getattr(state, f"active_path__{view_id}", None) or ""
        if of_old(active):
            state[f"active_path__{view_id}"] = moved(active)
        folder = list(getattr(state, f"values_folder__{view_id}", None) or [])
        if any(of_old(path) for path in folder):
            state[f"values_folder__{view_id}"] = [moved(path) if of_old(path) else path for path in folder]
        by_tab = dict(getattr(state, f"active_by_tab__{view_id}", None) or {})
        if any(of_old(path) for path in by_tab.values()):
            state[f"active_by_tab__{view_id}"] = {tab: (moved(path) if of_old(path) else path)
                                                  for tab, path in by_tab.items()}

    def _reload_maps(self):
        """The Values card's maps read again once the new grid is drawn
        (app/features/values_map): an edited cell shows its new value."""
        maps = {view_id: shown for view_id, shown in (getattr(self.state, "ui_node_map_by_view", None) or {}).items()
                if isinstance(shown, dict) and "k" in shown}
        reader = getattr(self.controller, "node_values_map", None)
        if not maps or reader is None:
            return
        loop = _event_loop()
        if loop is None:
            return
        loop.call_later(DELAY, partial(self._maps_again, reader, maps))

    def _maps_again(self, reader, maps):
        """The Values card's `maps` read again by `reader`, a layer each."""
        with self.state:
            for view_id, shown in maps.items():
                reader({"k": shown["k"]}, view_id)

    # ---- the rows of the trees -------------------------------------------------------

    def gone_rows(self):
        """The containers of the versions gone — a document or a later version
        replaced them: no tree lists them."""
        return [version["container"] for version in self.gone] + [
            version["container"] for versions in self.versions.values() for version in versions["old"]]

    def _current_rows(self):
        """{the row of a model in the tree: its id}."""
        return {versions["current"]["container"]: model_id for model_id, versions in self.versions.items()
                if versions["current"] is not None}

    def rows(self):
        """The containers of every version of every model."""
        return self.gone_rows() + list(self._current_rows())

    def active_rows(self):
        """The containers of the active model's versions, the one in the tree last."""
        versions = self._active_versions()
        return [version["container"] for version in versions["old"]] + (
            [versions["current"]["container"]] if versions["current"] is not None else [])

    def owner(self, path):
        """The model whose row holds `path`, None."""
        for row, model_id in self._current_rows().items():
            if node_facts.is_under(path, [row]):
                return model_id
        return None

    def _files_of(self, version):
        """{row, download} of `version`: its container, the URLs of its .epc and .h5."""
        return {"row": version["container"], "download": [self._url(version["epc"]), self._url(version["h5"])]}

    def _url(self, name):
        """Where the browser downloads the session's file `name` (engine/io/export_endpoint)."""
        session_id = getattr(self.state, "upload_session_id", None) or ""
        return (f"api/{session_id}/export" if session_id else "export") + "?file=" + quote(name)

    def _active_row(self):
        """The tree row of the velocity model the conversions read."""
        if not self._hook("time_depth_cube_key", ""):
            return ""
        data = self._hook("time_depth_data_grid", "")
        if data:
            node_id = self.tree.find_node_id(data)
            container_id = (self.tree.find_parent_node_id_with_type(node_id, "GridContainer")
                            if node_id is not None else None)
            return (self.tree.find_path(container_id) if container_id is not None else "") or data
        model_id = self._hook("time_depth_converting_id", None)
        current = self._versions_of(model_id)["current"] if model_id is not None else None
        return current["container"] if current is not None else ""

    def _publish_active(self):
        """The row of the model the conversions read, to the data trees."""
        row = self._active_row()
        if row != (getattr(self.state, "ui_active_model_row", None) or ""):
            self.state.ui_active_model_row = row

    def publish(self):
        """The models' rows to the trees: the one the conversions read, those
        hidden, those of every version, the files of each (see the module)."""
        current = self.current()
        self._publish_active()
        self.state.ui_hidden_tree_rows = self.gone_rows()
        self.state.ui_model_tree_rows = self.rows()
        parked = [self._files_of(versions["current"]) for versions in self.versions.values()
                  if versions["current"] is not None and versions["current"] is not current]
        self.state.ui_cube_tree = {"parked": parked, **(
            {**self._files_of(current), "grid": current["grid"], "prop": current["prop"], "cells": current["cells"]}
            if current is not None else {})}
        self._hook("time_depth_publish_grid_rows", None)

    # ---- what the unit follows -------------------------------------------------------

    def _forgotten(self, **_changes):
        """A file read anew, everything cleared: a version the tree no longer
        holds is forgotten, and the model put back."""
        lost = [versions for versions in self.versions.values() if versions["current"] is not None
                and self.tree.find_node_id(versions["current"]["container"]) is None]
        if not lost:
            return
        for versions in lost:
            versions["current"], versions["old"] = None, []
        self.gone, self.replaced = [], None
        self.publish()
        self.due()

    def _view_opened(self, **_changes):
        """The model's view open: the 3D view in use follows the model made
        active. Closed: the models' eyes close in the views; their rows stay
        in the tree, read."""
        is_open = VIEW in (getattr(self.state, "ui_open_view_kinds", None) or ())
        in_use = view_routing.model_view(self.state)
        opened = {in_use} if is_open and in_use else set()
        self.show_in &= opened
        if is_open:
            self.start()
        was, self.card_in = self.card_in, opened
        if was != opened:
            # a model not generated yet is shown in the view in use alone
            self._hook("time_depth_pins_refresh", None)
        if is_open != self.was_open:
            self.was_open = is_open
            if not is_open:
                self._eyes_closed()
            if self.started:
                self.publish()


def _event_loop():
    """The server's event loop, None outside it (a unit test): nothing
    waits there."""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        print("[fespp] velocity model in the tree: no event loop, nothing scheduled", flush=True)
        return None


def _moved_path(path, old, new):
    """`path` of the version `old` as the version `new` holds it: the uuids of
    its grid and of its velocity swapped."""
    return path.replace(old["ids"]["grid"], new["ids"]["grid"]).replace(old["ids"]["prop"], new["ids"]["prop"])


def _under_version(path, version):
    """Whether `path` is the row of `version` or under it."""
    return node_facts.is_under(path, [version["container"]])
