"""The session document as the application's language (S1, 21/10): what a
URL, a host page or a REST front say to FESVIZ.

One noun, the session document (`fesviz_session.format.document`),
one verb, apply:

* `session_apply_doc(doc)` — a partial document (a dict, or its JSON
  text) applied on the live session through the Session door: its sources
  read (an EPC by server path now, an ETP store once the reader typed the
  token), then `session_host.restore` for the groups it holds; the door's
  report is the answer (`ui_session_status`).
* `session_state()` — the session as one document, in `ui_session_state`
  (the autosave's rule: no query to the reader).
* `session_open_from_url(search)` — the page's query (engine/session_query)
  as a document, applied; `?state=<url>` fetches the document there.

A document names objects by uuid (`uuid:<uuid>`), never by the assembly
paths a host cannot know; the token of an ETP store is never in a URL.

The native routes (engine/io/session_endpoint) speak without a document:
the objects a session reads and a 3D view shows, and its sources, said by
uuid (`session_objects`, `session_show`, `session_remove`,
`session_catalogue`, `session_sources`, `session_load_file`). The rules are
engine/session_objects'; reads go through `session_select` (born hidden)
and the view's eyes, as a restore does."""
import json
import os

from fesviz.engine import node_facts
from fesviz.engine import row_object
from fesviz.engine import session_objects as object_rules
from fesviz.engine import session_query
from fesviz.units.base import Unit

# a document fetched from `?state=<url>`: http(s) only, this big at most
FETCH_CAP = 2 * 1024 * 1024
EMBED_ORIGINS_VAR = "FESPP_EMBED_ORIGINS"


class SessionApi(Unit):
    """The server side of the session's documents and of its native routes:
    the page's query at mount (`mount`), the host page's messages (the
    plugin `fesviz_embed`, widgets/embed, `enable_embed`) and the REST
    front (engine/io/session_endpoint).

    `core` (app/core/context.Core) gives the shared services: the trame
    server, the state, the controller, the tree and the multi-view. The rest
    is named:

    - `session_door`: the Session door's controller, its report where a refused document is said (widgets/session);
    - `session_host`: the application's session, collected and restored (app/session_host).

    Both are made with the page, beside the Session door (fesviz/__main__).
    """

    controllers = ("session_apply_doc", "session_state", "session_open_from_url", "session_objects", "session_show",
                   "session_remove", "session_catalogue", "session_sources", "session_load_file")
    # the session as one document, what the host page hears
    owned_keys = {"ui_session_state": {}}

    def __init__(self, core, *, session_door, session_host):
        self.server = core.server
        self.session_door = session_door
        self.session_host = session_host
        super().__init__(core)
        # callable from the page by name (`trame.trigger(name, args)`): what
        # the embed plugin relays from a host page (widgets/embed)
        self.server.trigger("session_apply_doc")(self.session_apply_doc)
        self.server.trigger("session_state")(self.session_state)

    # ---- the document ------------------------------------------------------------------

    def session_apply_doc(self, doc):
        """The partial document `doc` (a dict, or its JSON text) applied
        through the Session door."""
        from fesviz_session import format as session_format
        try:
            parsed = json.loads(doc) if isinstance(doc, str) else doc
            document = session_format.document(parsed, partial=True)
        except (TypeError, ValueError, session_format.SessionFileError) as exc:
            # refused in the door's own words, where the report would be
            self.state[self.session_door.status_var] = {"phase": "error", "file": "document",
                                                        "error": str(exc)}
            print(f"[fespp] session document refused: {exc}", flush=True)
            return
        self.session_door.open_document(document, name="document")

    def session_state(self):
        """The session as one document, in `ui_session_state`."""
        from fesviz_session import format as session_format
        self.state.ui_session_state = {"schema": session_format.SCHEMA,
                                       **(self.session_host.collect(citations=False) or {})}

    def session_open_from_url(self, search):
        """The page's query `search` as a document, applied."""
        try:
            doc = session_query.document_from_query(search)
        except session_query.QueryError as exc:
            self.state.load_error = str(exc)
            print(f"[fespp] open from URL refused: {exc}", flush=True)
            return
        if doc is None:
            return
        if "state_url" in doc:
            doc = self._fetch(doc["state_url"])
            if doc is None:
                return
        print(f"[fespp] open from URL: {json.dumps(doc)[:200]}", flush=True)
        self.session_apply_doc(doc)

    def _fetch(self, url):
        """The document at `url` — http(s), at most FETCH_CAP bytes."""
        import requests
        if not url.lower().startswith(("http://", "https://")):
            self.state.load_error = "A state document is fetched over http(s) only."
            return None
        try:
            answer = requests.get(url, timeout=10, stream=True)
            answer.raise_for_status()
            body = answer.raw.read(FETCH_CAP + 1)
            if len(body) > FETCH_CAP:
                raise ValueError(f"the document is over {FETCH_CAP // (1024 * 1024)} MB")
            return json.loads(body.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 — a network or a parse failure: said on the snackbar
            self.state.load_error = f"The state document could not be read from {url}: {exc}"
            print(f"[fespp] state document: {exc}", flush=True)
            return None

    # ---- what a session reads and shows ---------------------------------------------------

    def _view_ids(self):
        """The ids of the open views."""
        multi_view = self.multi_view()
        return list(multi_view.view_ids()) if multi_view is not None else []

    def _view(self, asked, open_one=False):
        """The 3D view spoken of; `open_one`: a session without any (no
        browser attached yet) opens one, as a restore does."""
        multi_view = self.multi_view()
        view_id = object_rules.first_render_view(
            self._view_ids(), multi_view.kind_of if multi_view is not None else (lambda _view: ""), asked)
        if view_id is None and open_one:
            if multi_view is None:
                raise object_rules.ObjectsError("The session has no 3D view and cannot open one yet.")
            view_id = multi_view.add_view(kind="render")
        return view_id

    def _eyes(self, view_id):
        """What the view `view_id` shows."""
        return list(getattr(self.state, f"visible_paths__{view_id}", None) or []) if view_id else []

    def _set_eyes(self, view_id, eyes):
        """The view `view_id` shows `eyes`, through its eye pass."""
        if eyes != self._eyes(view_id):
            self.state[f"visible_paths__{view_id}"] = eyes
            self.controller.on_eye_changed(view_id, eyes)

    def _selected(self):
        """What the session reads."""
        return list(getattr(self.state, "selected_paths", None) or [])

    def _describe(self, path):
        """(uuid, type, title): the title of the row that names the object,
        not of the leaf drawing it (SolidColor)."""
        node_id = self.tree.find_node_id(path) if self.tree is not None and path else None
        uuid = row_object.uuid_of(str(path).rsplit("/", 1)[-1])
        if node_id is None:
            return uuid, "", ""
        root = self.tree.find_node_id(object_rules.object_root(path, row_object.uuid_of))
        title = (self.tree.find_title(root) if root is not None else "") or self.tree.find_title(node_id)
        return uuid, self.tree.find_type(node_id) or "", title or ""

    def _loaded(self):
        """Whether a path's data is in the session (read, not only asked
        for): a representation, a property, a marker read; a calculator's
        property is computed when shown."""
        held = set()
        for key in ("ui_loaded_rep_paths", "ui_loaded_array_paths", "ui_loaded_marker_paths"):
            held.update(getattr(self.state, key, None) or [])
        return lambda path: path in held or node_facts.is_derived(path)

    def _objects(self, view_id, missing=()):
        """The objects answer: each object read, shown or not, loaded or not;
        `loading` while a read runs."""
        return {"view": view_id,
                "objects": object_rules.rows(self._selected(), self._eyes(view_id), self._describe, self._loaded()),
                "missing": list(missing),
                "loading": bool((getattr(self.state, "ui_load_progress", None) or {}).get("running"))}

    def _paths(self, uuids):
        """([the paths of `uuids` the data holds], [the uuids it does not])."""
        found = [(uuid, self.session_host.path_by_uuid(uuid)) for uuid in uuids]
        return [path for _uuid, path in found if path], [uuid for uuid, path in found if not path]

    def session_objects(self, view=None):
        """The objects the session reads, as the 3D view `view` shows them."""
        return self._objects(self._view(view))

    def session_show(self, uuids, replace=False, show=True, view=None):
        """`uuids` read and shown in the 3D view, added to what is there,
        or (`replace`) the whole of it."""
        view_id = self._view(view, open_one=show)
        want, missing = self._paths(uuids)
        selected = self._selected()
        if replace:
            read, shown = object_rules.replaced(want, show)
            _, others = object_rules.removed([path for path in selected if path not in read], selected,
                                             {other: self._eyes(other) for other in self._view_ids()
                                              if other != view_id})
        else:
            read, shown = object_rules.added(want, selected, self._eyes(view_id), show)
            others = {}
        self.controller.session_select(read, replace=True)
        self._set_eyes(view_id, shown)
        for other, eyes in others.items():
            self._set_eyes(other, eyes)
        return self._objects(view_id, missing)

    def session_remove(self, uuids=None, view=None):
        """`uuids` (every object when None) no longer read, nor shown in
        any view."""
        view_id = self._view(view)
        selected = self._selected()
        if uuids is None:
            gone, missing = selected, []
        else:
            found = [(uuid, self.session_host.path_by_uuid(uuid)) for uuid in uuids]
            gone = [path for _uuid, path in found if path in selected]
            missing = [uuid for uuid, path in found if path not in selected]
        read, eyes = object_rules.removed(gone, selected, {other: self._eyes(other) for other in self._view_ids()})
        self.controller.session_select(read, replace=True)
        for other, other_eyes in eyes.items():
            self._set_eyes(other, other_eyes)
        return self._objects(view_id, missing)

    def session_catalogue(self, kind="", text="", limit=500, view=None):
        """Every object of the data the session holds, read or not
        (engine/session_objects.catalogue): what a host lists to choose from
        before it shows anything."""
        view_id = self._view(view)
        objects, seen = [], set()
        for node_id, _children in (self.tree.iter_nodes() if self.tree is not None else ()):
            path = self.tree.find_path(node_id) or ""
            uuid = row_object.uuid_of(path.rsplit("/", 1)[-1])
            if not uuid or uuid in seen:
                continue
            seen.add(uuid)
            target = self.session_host.path_by_uuid(uuid) or path
            objects.append((target,) + tuple(self._describe(target)))
        rows, total = object_rules.catalogue(objects, self._selected(), self._eyes(view_id), kind, text, limit)
        return {"view": view_id, "objects": rows, "total": total, "truncated": total > len(rows)}

    def session_sources(self):
        """The files read and the ETP store, as the session holds them."""
        files = [{"name": entry.get("name"), "size_mb": entry.get("size_mb"), "failed": bool(entry.get("failed"))}
                 for entry in self.session_host.loaded_files()]
        end = dict(getattr(self.state, "ui_etp_endpoint", None) or {})
        etp = None
        if end.get("url"):
            now = self.session_host.etp_state() or {}
            etp = {"url": end["url"], "partition": end.get("partition") or "",
                   "connected": bool(now.get("connected")), "dataspaces": list(now.get("loaded") or []),
                   # what the store lists, loaded or not
                   "available": list(getattr(self.state, "etp_dataspaces", None) or []) if now.get("connected") else []}
        return {"files": files, "etp": etp}

    def session_load_file(self, path):
        """An EPC under the server's open directory read now: None, or why
        it was not."""
        self.state.load_error = ""
        if self.session_host.load_file(path):
            return None
        return getattr(self.state, "load_error", "") or f"{path}: not read."


def mount(server):
    """The page's query handed to the server once the client is mounted
    (inside the layout being built): `?epc=…`, `?uuid=…`, `?state=…`."""
    from trame.widgets import client
    client.ClientTriggers(mounted=(server.controller.session_open_from_url,
                                   "[window.location.search]"))


def enable_embed(server):
    """The page that embeds FESVIZ talks to it by postMessage with the
    same documents (widgets/embed): the plugin, with the origins it may
    hear (`FESPP_EMBED_ORIGINS`, comma-separated, "*" by default). Returns
    the module, for the www check."""
    from fesviz_embed import module as embed_module
    origins = [origin.strip() for origin in (os.environ.get(EMBED_ORIGINS_VAR) or "*").split(",") if origin.strip()]
    server.enable_module({"serve": dict(embed_module.serve),
                          "scripts": list(embed_module.scripts),
                          "vue_use": [("fesviz_embed", {"origins": origins})]})
    return [embed_module]
