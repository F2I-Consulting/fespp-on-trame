"""The velocity models of a session: one active at most, the others parked.

A session starts with NO model: the card's memory (units/time_depth `held`)
then holds the inputs of one to generate — its TDLaws, its zone, its
layers — and nothing converts. `generate` makes a model of them, named
"Velocity model N" from 1; from then on the conversions, the view and the
pins act on it, its fields being that memory itself, so nothing there has to
know about the others. A parked model keeps its fields in its entry until it
is active again. The inputs of a model not generated are kept by nobody:
left for a model chosen in the view, they are gone, and "New velocity model"
always starts blank — the way to drop inputs entered by mistake.

A lattice IJK grid of the tree becomes a model on "Use as velocity model" or
when it is chosen in the card: its extent, layers and velocities as cells set
by hand on one column at its centre. A grid in depth is read in two-way time
on the way in (engine/velocity_model.depth_model_in_time).

A grid the editable model cannot hold — over MAX_CELLS along an axis, its
columns not along X and Y, its vertical axis I or J (a seismic velocity
cube) — and any lattice grid in time is read AS IT IS: full resolution,
float32, not editable, never written to the tree (it is in it). Its velocity
is the property chosen in the card's list, and that list alone chooses it —
an eye opened on another property of the grid changes nothing (the PO,
13/11: looking at an amplitude made it the velocity); an interval velocity unless
its kind says otherwise, an RMS one made interval velocities by Dix's
formula. No grid is ever taken unasked. How a grid is read:
units/time_depth/grids.

An entry: {id, name, from (the velocity it was taken from, "<grid's last path
segment>:<property>", "" for a model made in the card), uuids (those a session
saved for its grid in the tree), then the OWN fields while parked}.

State:   ``ui_cube_grid_rows``: the rows of the lattice grids of the tree, a
         version of the active model aside (written by units/time_depth).
Gesture: ``controller.time_depth_from_grid(path)`` (units/time_depth).
"""
import numpy as np

from fesviz.engine import node_facts, view_routing
from fesviz.engine.blockscope import domain_convert
from fesviz.engine.time_depth import Column, Law, Model
from fesviz.units.time_depth import grids
from fesviz.units.time_depth.grids import NotRead
from fesviz.units.time_depth.prefills import xml_of

# a generated model's name, numbered from 1
NAME = "Velocity model"
# the view's choice of no model: the inputs of one to generate
NEW = "new"
DEFAULT_V_FALLBACK = 2000.0     # a grid whose velocities are all zero: the column's law at this

OWN = ("model", "active", "cube", "key", "sig", "draft", "extent_auto", "note", "prefilled", "touched", "data",
       "velocity", "seeded")

# where a model's velocity comes from, besides the Pre-fills of
# units/time_depth/prefills: one property of a grid of the data, or
# TDLaws entered by hand (the session's own model, which holds no property:
# its TDLaws make its velocity)
PROPERTY, BY_HAND = "property", "hand"


def blank():
    """The OWN fields of a model nobody touched yet. `seeded`: it had a
    TDLaw once — the one it starts with is not given twice."""
    return {"model": Model(), "active": 0, "cube": None, "key": "", "sig": "",
            "draft": [None, None, None, None], "extent_auto": False, "note": "", "prefilled": "",
            "touched": False, "data": None, "velocity": None, "seeded": False}


class Models:
    """The session's models: their entries, the active one (`current`), the
    one left converting while the inputs of a new one are entered
    (`serving`). The active model's own fields are `held`, the card's memory."""

    def __init__(self, held):
        self.held = held
        self.reset()

    def reset(self):
        """No model at all."""
        self.entries = []
        self.current = None
        # the model left for the inputs of a new one: the conversions read it
        # until another is generated or chosen
        self.serving = None
        self.next_id = 1

    def entry(self, model_id):
        """The entry of the model `model_id`, None when there is none."""
        return next((entry for entry in self.entries if entry["id"] == model_id), None)

    def active(self):
        """The entry of the active model, None with none active."""
        return self.entry(self.current)

    def converting(self):
        """The id of the model the conversions read: the active one; while
        the inputs of a new one are entered, the model left for them."""
        return self.current if self.current is not None else self.serving

    def parked(self):
        """The entries of the models not active."""
        return [entry for entry in self.entries if entry["id"] != self.current]

    def of_source(self, source):
        """The model taken from the velocity `source`, None when there is none."""
        return next((entry["id"] for entry in self.entries if source and entry["from"] == source), None)

    def _park(self):
        """The active model's fields go to its entry; with none active, the
        inputs entered so far are dropped."""
        entry = self.active()
        if entry is not None:
            entry.update({key: self.held[key] for key in OWN})

    def _entry(self, name, source="", uuids=None):
        """A new entry, the active model."""
        model_id = self.next_id
        self.next_id += 1
        self.entries.append({"id": model_id, "name": name, "from": source, "uuids": uuids})
        self.current, self.serving = model_id, None
        return model_id

    def add(self, name=None, source="", uuids=None):
        """A new model, blank and active (`name`, else "Velocity model N");
        the active one is parked."""
        self._park()
        model_id = self._entry(self.unique(name) if name else self.numbered(), source, uuids)
        self.held.update(blank())
        return model_id

    def generate(self):
        """The inputs entered so far become a model, active, named
        "Velocity model N"; None when a model is active already."""
        if self.current is not None:
            return None
        return self._entry(self.numbered())

    def to_draft(self):
        """The inputs of a new model from now on, blank, the active model
        left for them: it goes on converting. False when none was active."""
        if self.current is None:
            return False
        self._park()
        self.serving, self.current = self.current, None
        self.held.update(blank())
        return True

    def switch(self, model_id):
        """Model `model_id` active, the active one parked. False when it is unknown."""
        entry = self.entry(model_id)
        if entry is None or model_id == self.current:
            return False
        self._park()
        self.current, self.serving = model_id, None
        self.held.update({key: entry.pop(key) for key in OWN})
        return True

    def numbered(self):
        """"Velocity model N", N the first number from 1 no model wears."""
        names = {entry["name"] for entry in self.entries}
        number = 1
        while f"{NAME} {number}" in names:
            number += 1
        return f"{NAME} {number}"

    def retitle(self, name, source=""):
        """The active model, untouched so far, is now about `source`."""
        entry = self.active()
        entry["name"], entry["from"] = self.unique(name, entry), source

    def unique(self, name, leaving_out=None):
        """`name`, numbered from 2 when another model wears it."""
        names = {entry["name"] for entry in self.entries if entry is not leaving_out}
        if name not in names:
            return name
        number = 2
        while f"{name} {number}" in names:
            number += 1
        return f"{name} {number}"

    def listing(self):
        """[(id, name, cube, key)] of every model the session writes to the
        tree, the active one first: a grid of the data read as it is is in
        it already."""
        active = self.active()
        rows = ([(active["id"], active["name"], self.held["cube"], self.held["key"])]
                if active and not self.held.get("data") else [])
        return rows + [(entry["id"], entry["name"], entry.get("cube"), entry.get("key", ""))
                       for entry in self.parked() if not entry.get("data")]


class ModelChoice:
    """What the card's list of models offers — the inputs of a new model, the
    session's models, the lattice grids of the files — and what choosing in
    it does; a grid of the tree taken as a model ("Use as velocity model").

    - `core`: the shared services (app/core/context.Core): the state, the controller, `ctx`, the tree, the eyes;
    - `held`: the card's memory of the active model; `models`: the session's models (`Models`);
    - `changed()`: the model changed; `publish()`: the card written again (units/time_depth);
    - `zone_follows()`: the zone moved to the files' when nobody typed it, True when it did (units/time_depth);
    - `query()`: the reader's query channel (engine/repo_query).
    """

    def __init__(self, core, *, held, models, changed, publish, zone_follows, query):
        self.core = core
        self.state = core.state
        self.controller = core.controller
        self.ctx = core.ctx
        self.held = held
        self.models = models
        self.changed = changed
        self.publish = publish
        self.zone_follows = zone_follows
        self.query = query
        # a grid chosen in the card, its velocity being read: {row, path, before}
        self.waiting = None
        # the uuids of the lattice grids, as last listed
        self.listed_uuids = None

    def _tree(self):
        return getattr(self.core, "tree", None)

    # ---- the list --------------------------------------------------------------------

    def options(self):
        """What the view's list offers: the inputs of a new model, the
        session's models, then the lattice grids of the files."""
        offered = [{"value": NEW, "label": "New velocity model"}]
        offered += [{"value": f"m{entry['id']}", "label": entry["name"]} for entry in self.models.entries]
        rows = getattr(self.state, "ui_cube_grid_rows", None) or ()
        return offered + [candidate for candidate in map(self._candidate, rows) if candidate]

    def _candidate(self, row):
        """A lattice grid of the files that can be chosen in the card:
        {value, label}, None when it is a model of the session already, or
        was taken."""
        tree = self._tree()
        owner = getattr(self.ctx, "time_depth_tree_owner", None)
        node_id = tree.find_node_id(row) if tree is not None else None
        grid_id = tree.find_representation_node(node_id) if node_id is not None else None
        if grid_id is None or (owner is not None and owner(row) is not None):
            return None
        taken = tree.find_path(grid_id).rsplit("/", 1)[-1] + ":"
        if any(str(entry.get("from") or "").startswith(taken) for entry in self.models.entries):
            return None
        return {"value": row, "label": tree.find_rep_title(grid_id) or tree.find_title(grid_id) or row}

    def pick(self, value):
        """The view's 3D grid: the inputs of a new model ("new"), a model of
        the session ("m<id>") or a grid's row."""
        value = str(value or "")
        mine = value == NEW or (value[:1] == "m" and value[1:].isdigit())
        if mine and self.waiting is not None:
            # a grid still being read to become the model is no longer the choice
            self.waiting = None
            self._busy("")
        if value == NEW:
            self._new()
        elif mine:
            self._activate(int(value[1:]))
        elif value:
            self._adopt(value)

    def pick_property(self, path):
        """The card's property of a grid read as it is: its velocity from now on."""
        if self.held.get("data") and path:
            self._adopt(str(path))

    def from_grid_row(self, path):
        """The tree's "Use as velocity model" on a grid or one of its
        properties (app/views/widgets/data_tree, app/features/panels). On the
        row of a model of the session, that model becomes active."""
        owner = getattr(self.ctx, "time_depth_tree_owner", None)
        model_id = owner(str(path or "")) if owner is not None else None
        if model_id is not None:
            self._activate(model_id)
            return
        try:
            self.from_grid(str(path or ""))
        except (ValueError, TypeError, AttributeError) as exc:
            self._note_refused(exc)

    def again(self, saved):
        """A session's model of the data put back: `saved` {data, velocity,
        from} — its grid's row, the property it read as its velocity (the
        one titled as `from` says when the document is older) — read as it is
        again: at once when the values are in, once the session's reads end
        otherwise, the velocity ticked here when the session does not read it."""
        tree = self._tree()
        grid_id = tree.find_node_id(str(saved.get("data") or "")) if tree is not None else None
        row = str(saved.get("velocity") or "")
        if grid_id is not None and (not row or tree.find_node_id(row) is None):
            title = str(saved.get("from") or "").partition(":")[2]
            row = next((tree.find_path(node) for node in grids.grid_properties(tree, grid_id)
                        if tree.find_title(node) == title), tree.find_path(grid_id))
        if not row or tree is None or tree.find_node_id(row) is None:
            self._note_refused("the grid of the session's velocity model is not in the loaded data")
            return
        selected = list(getattr(self.state, "selected_paths", None) or [])
        if row not in selected:
            self._adopt(row)
            return
        self.waiting = {"row": row, "path": row, "before": selected}
        self.adopt_when_read("the read")

    # ---- a model active ---------------------------------------------------------------

    def _activate(self, model_id):
        """Model `model_id` is the one the conversions use from now on."""
        left = self.models.current
        if not self.models.switch(model_id):
            return
        domain_convert.register_cube(self.held["key"], self.held["cube"])
        print(f"[fespp] journal time-depth law: the active velocity model is {self.models.active()['name']}",
              flush=True)
        if not self.zone_follows():
            self.changed()
        self._tell_tree(left)

    def _new(self):
        """The view shows the inputs of a model to generate; the model left
        for them goes on converting."""
        left = self.models.current
        if not self.models.to_draft():
            return
        print(f"[fespp] journal time-depth law: the inputs of a new velocity model, {self.models.entry(left)['name']}"
              " still converts", flush=True)
        if not self.zone_follows():
            self.changed()
        # blank inputs stand on the files' zone, as those the view opens on
        ensure_zone = getattr(self.ctx, "time_depth_ensure_zone", None)
        if ensure_zone is not None:
            ensure_zone()
        self._tell_tree(left)

    def _tell_tree(self, left):
        """The tree told the model `left` is no longer the active one (app/features/time_depth_tree)."""
        hook = getattr(self.ctx, "time_depth_tree_left", None)
        if left is not None and hook is not None:
            hook(left)

    def _note_refused(self, error):
        """The card says why a grid is not the velocity model."""
        self.held["note"] = self.held["refusal"] = f"not taken as the velocity model: {error}"
        self.held["refused"] += 1
        print(f"[fespp] time-depth law: a grid not taken as the velocity model ({error})", flush=True)
        self.publish()

    def _busy(self, text):
        """The load pill while a grid of the data becomes the model: its
        velocity read from the store, then the model built ("" ends it)."""
        if (getattr(self.state, "ui_work_note", "") or "") == text:
            return
        self.state.ui_work_note = text
        flush = getattr(self.state, "flush", None)
        if callable(flush):
            flush()

    # ---- a grid of the tree as a model --------------------------------------------------

    def from_grid(self, path):
        """A model made from a loaded grid: the active one while nobody
        touched it, a new one otherwise; the model taken from this velocity
        already is made active instead. A grid the editable model cannot
        hold is read as it is."""
        _grid_id, rep_path, dataset = grids.loaded_grid(self._tree(), self.ctx, path)
        if grids.as_is_needed(dataset) or grids.grid_domain(self.ctx, rep_path) == "time":
            self._from_grid_as_is(path)
            return
        grid = grids.grid_cube(self._tree(), self.ctx, path)
        known = self.models.of_source(grid.source)
        if known is not None:
            self._activate(known)
            return
        left = None
        if self.models.current is None or self.held["touched"]:
            left = self.models.current
            self.models.add(grid.title, grid.source)
        else:
            self.models.retitle(grid.title, grid.source)
        self._take_grid(grid)
        print(f"[fespp] journal time-depth law: the velocity model taken from {grid.title} ({grid.name})",
              flush=True)
        self.changed()
        self._tell_tree(left)

    def _take_grid(self, grid):
        """The active model made of the grid `grid` (grids.grid_cube): its
        zone, its layers, its velocities as cells set by hand, one column at
        its centre; the card says what was taken."""
        times, velocities = grid.times, grid.v
        cells_k, cells_j, cells_i = velocities.shape
        model = self.held["model"]
        mean_velocity = float(np.mean(velocities)) or DEFAULT_V_FALLBACK
        law = Law([(grid.surface + mean_velocity * (times[-1] - times[0]) / 2000.0, times[-1])],
                  start=(grid.surface, times[0]))
        model.columns = [Column(law, (grid.extent[0] + grid.extent[1]) / 2, (grid.extent[2] + grid.extent[3]) / 2)]
        model.extent = grid.extent
        model.nx, model.ny, model.nz = cells_i, cells_j, cells_k
        model.trange = (float(times[0]), float(times[-1]))
        model.cells = {(layer, cell_j, cell_i): float(velocities[layer, cell_j, cell_i]) for layer in range(cells_k)
                       for cell_j in range(cells_j) for cell_i in range(cells_i)}
        model.cells_shape = (cells_k, cells_j, cells_i)
        self.held.update(active=0, prefilled="", extent_auto=False, draft=[None, None, None, None], touched=True)
        steps = np.diff(times)
        uneven = (" — its layers are not even: the velocity model's are, the velocities taken layer by layer"
                  if not np.allclose(steps, steps[0], rtol=0, atol=1e-6 * max(1.0, abs(times[-1]))) else "")
        in_depth = " — in depth in the file, read in two-way time" if grid.in_depth else ""
        self.held["note"] = (f"the velocity model of {grid.title}: {cells_i} × {cells_j} × {cells_k} cells,"
                             f" {grid.name} as the velocity, {times[0]:g} to {times[-1]:g} ms{uneven}{in_depth}")

    def _from_grid_as_is(self, path):
        """The grid read as it is as a model of its own, active; the model
        made in the card stays in the list (the PO, 12/11)."""
        self._busy("Building the velocity model…")
        try:
            self._set_as_is(path)
        finally:
            self._busy("")

    def _set_as_is(self, path):
        """The grid under `path` read as it is: the model taken from it made
        active again, else the active model, or a new one, made of it."""
        grid = grids.grid_as_is(self._tree(), self.ctx, path)
        known = self.models.of_source(grid.source)
        if known is not None and known != self.models.current:
            self._activate(known)
            return
        held = self.held
        if held.get("data") and held["data"] == grid.rep_path:
            self.models.retitle(grid.title, grid.source)
        elif known is None:
            left = self.models.current
            self.models.add(grid.title, grid.source)
            self._tell_tree(left)
        model, cube = held["model"], grid.cube
        model.extent = (cube.x0, cube.x1, cube.y0, cube.y1)
        model.nx, model.ny, model.nz = cube.nx, cube.ny, cube.layers
        model.trange = (float(cube.t[0]), float(cube.t[-1]))
        # what makes this model is named, not hashed: 380 MB of a 90 M cell grid
        held.update(data=grid.rep_path, cube=cube, sig=f"data:{grid.source}:{grid.kind}:{grid.at}", note=grid.note,
                    touched=True, extent_auto=False, prefilled="", active=0,
                    velocity={"path": grid.path, "name": grid.name, "kind": grid.kind, "at": grid.at,
                              "reading": grid.reading, "properties": grid.properties})
        held["rev"] += 1
        held["key"] = f"tdl:{held['rev']}"
        domain_convert.register_cube(held["key"], cube)
        print(f"[fespp] journal time-depth law: {grid.title} read as it is, {grid.name} as the velocity", flush=True)
        self.changed()
        self._show_velocity(grid)

    def _show_velocity(self, grid):
        """The velocity chosen is the one shown: its eye opens on the grid in
        the view in use (an eye moved afterwards changes nothing here)."""
        view_id = view_routing.model_view(self.state)
        if view_id and getattr(self.core, "eyes", None):
            eyes = self.core.eyes
            others = {prop["value"] for prop in grid.properties} - {grid.path}
            now = list(eyes.get(view_id))
            want = [path for path in now if path not in others]
            if grid.path not in want:
                want.append(grid.path)
            if want != now:
                eyes.set(view_id, want)

    def kind_changed(self, path):
        """A property typed anew: the grid read as it is reads its velocity
        again when that property is the one it reads."""
        rep_path = self.held.get("data")
        tree = self._tree()
        node_id = tree.find_node_id(path) if rep_path and tree is not None else None
        if node_id is None or tree.find_path(tree.find_representation_node(node_id)) != rep_path:
            return
        if (self.models.active() or {}).get("from") != f"{rep_path.rsplit('/', 1)[-1]}:{tree.find_title(node_id)}":
            return
        try:
            self._from_grid_as_is(path)
        except (NotRead, ValueError, TypeError, AttributeError) as exc:
            self._note_refused(exc)

    # ---- a grid of the files chosen in the card -------------------------------------------

    def _adopt(self, row):
        """A lattice grid of the files chosen in the card: taken at once when
        its velocity is read; otherwise that velocity alone is read first, and
        unticked again once taken: the model's own row stands for it."""
        try:
            self.from_grid(row)
            return
        except NotRead as exc:
            print(f"[fespp] time-depth law: {row} read first ({exc})", flush=True)
        except (ValueError, TypeError, AttributeError) as exc:
            self._note_refused(exc)
            return
        tree = self._tree()
        node_id = tree.find_node_id(row)
        leaf = (node_id if node_facts.is_property_kind(tree.find_type(node_id) or "")
                else grids.velocity_of(tree, tree.find_representation_node(node_id)))
        selected = list(getattr(self.state, "selected_paths", None) or [])
        path = tree.find_path(leaf) if leaf is not None else row
        if path in selected:
            self._note_refused("its velocity is ticked, yet the reader never brought the values in")
            return
        self.waiting = {"row": row, "path": path, "before": selected}
        self._busy(f"Reading {tree.find_title(leaf) if leaf is not None else 'the velocity'} for the velocity model…")
        self.controller.select_paths(selected + [path])

    def adopt_when_read(self, changed_key):
        """The read of a grid chosen in the card ended: taken, or the card says
        why not."""
        waiting = self.waiting
        if waiting is None or getattr(self.state, "ui_loading", False):
            return
        self._busy("")
        if waiting["path"] not in (getattr(self.state, "selected_paths", None) or ()):
            self.waiting = None
            self._note_refused("its velocity was not read")
            return
        try:
            self.from_grid(waiting["row"])
        except NotRead as exc:
            if changed_key == "ui_loading":
                self.waiting = None
                self._note_refused(exc)
            return
        except (ValueError, TypeError, AttributeError) as exc:
            self.waiting = None
            self._note_refused(exc)
            return
        self.waiting = None
        if self.held.get("data"):
            return      # a grid read as it is is the model
        now = list(getattr(self.state, "selected_paths", None) or [])
        kept = [path for path in now if path in waiting["before"] or not node_facts.is_under(path, [waiting["row"]])]
        if kept != now:
            self.controller.select_paths(kept)

    # ---- the lattice grids of the tree --------------------------------------------------

    def lattice_rows(self):
        """The rows of the tree's IJK grids whose geometry is a lattice, their
        container's path each, what is no use to offer aside
        (`ctx.time_depth_tree_unoffered`): read on the query channel from the
        grid's XML (a `Point3dLatticeArray` under its Geometry), one request
        for the lot."""
        tree = self._tree()
        if tree is None or getattr(tree, "_data_assembly", None) is None:
            return []
        try:
            query = self.query()
            grid_uuids = [entry["uuid"] for entry in (query.index() or ())
                          if entry.get("type") == "IjkGridRepresentation"]
            xml = xml_of(query, grid_uuids)
        except Exception as exc:
            print(f"[fespp] time-depth law: the grids' geometry not read ({exc!r})", flush=True)
            return []
        unoffered = getattr(self.ctx, "time_depth_tree_unoffered", None)
        mine = set(unoffered() if unoffered is not None else ())
        rows, uuids = [], []
        for uuid, text in xml.items():
            if "Point3dLatticeArray" not in (text or ""):
                continue
            node_id = tree.find_node_id_by_uuid(uuid)
            container_id = tree.find_parent_node_id_with_type(node_id, "GridContainer") if node_id is not None else None
            path = (tree.find_path(container_id if container_id is not None else node_id)
                    if node_id is not None else None)
            if path and path not in mine:
                rows.append(path)
                uuids.append(uuid)
        self.listed_uuids = uuids
        return sorted(rows)

    def lattice_uuids(self):
        """The uuids of those grids, as last listed."""
        if self.listed_uuids is None:
            self.lattice_rows()
        return list(self.listed_uuids or ())
