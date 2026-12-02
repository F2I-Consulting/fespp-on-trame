"""The dataspace explorer of the OSDU tab (engine/osdu_explorer), a
dataspace loaded from it, and the objects a lazy load left on the store.

The REST facade beside the ETP endpoint and the OSDU Search, with the
connection's credentials: the rows right after the connection, then the
facts of each dataspace by a background task the state mirrors as it goes,
and the catalogue on demand. Plain HTTP in threads: nothing of ParaView
there; ParaView is called from the server thread only."""
import asyncio
import sys
import time

from fesviz.engine import etp, osdu_explorer, repo_query
from fesviz.engine.etp_debug import etp_debug
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit
from fesviz.units.osdu_explorer.lazy_reads import LazyReads

# the views that weigh EVERY property (the assistant names them by kind,
# Compare files them by kind): while one is open, all is read
READS_ALL_KINDS = ("assistant", "compare")


def say_etp_timing(messages):
    """The plugin times each step of a dataspace load ("[fespp] etp load
    <ds>: N resources in a s; M data objects (x MB) in b s; deserialized
    in c s; tree in d s; total t s") and of an inventory: what tells a
    slow network from the work done in FESPP, put in the session log
    where the warnings of a large dataspace would bury it."""
    for message in messages or ():
        text = str((message or {}).get("text") or "")
        if text.startswith("[fespp] etp load") or text.startswith("[fespp] etp inventory"):
            print(text.strip(), file=sys.stderr, flush=True)


class OsduExplorer(Unit):
    """The server side of the dataspace explorer of the OSDU tab (the widget
    `fesviz_upload`, its explorer bound by units/osdu_etp.widget_bindings):
    the rows and their facts, the search box, the catalogue, the property
    kinds of a dataspace, its Load and the Disconnect; and of the objects a
    lazy dataspace load left on the store, read when a tree node opens
    (the tree widget) or all of them while a view weighs every property
    (the assistant's door, Compare).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the ETP connector and the multi-view. The
    rest is named:

    - `osdu_etp`: the OSDU tab's connection, its credentials, a session reopened and watched (units/osdu_etp);
    - `progress(**fields)`: the stepped read's progress bar written (app/features/stepped_read);
    - `progressive`: the stepped read's state, {gen, stop, stepping, disconnected, ...} (a dict of app/boot);
    - `publish_lazy_read(xml=True)`: the trees told what a lazy read brought (app/boot).
    """

    # what the explorer, the Import dialog, the tree widget and the
    # assistant's door call
    controllers = ("osdu_scan", "osdu_kinds", "osdu_find", "osdu_search", "lazy_read_all", "tree_node_open",
                   "etp_select", "etp_disconnect")
    # the explorer: the server's dataspaces with their dates, sizes and
    # facts, filled by a background scan, and the catalogue search; the
    # widget renders it
    owned_keys = {"osdu_explorer": osdu_explorer.empty_state()}

    def __init__(self, core, *, osdu_etp, progress, progressive, publish_lazy_read):
        self.etp_connector = core.etp_connector
        self.osdu_etp = osdu_etp
        self.progress = progress
        self.progressive = progressive
        self.publish_lazy_read = publish_lazy_read
        # the REST facade of the current connection and its facts scan
        self.rest = None
        self.scan_task = None
        # path -> the facade's (type, name) rows; path -> the plugin's (type,
        # name, kind) rows of the properties, read over ETP on demand
        # (osdu_kinds), one inventory at a time
        self.inventory = {}
        self.kinds = {}
        self.kinds_busy = False
        # the catalogue answer the search box waits for: a newer text
        # supersedes the one on its way
        self.find_ticket = None
        # `base`: the REST facade of the current server; `memory`: what this
        # process read of each server before, by facade then dataspace path
        # ({last_write, facts, inventory, kinds, kinds_summary}) — a
        # connection that ended, a token renewed, and the next listing keeps
        # the facts of every dataspace the store has not written since (no
        # second scan), and marks the others `changed` (the search's
        # "modified" / "new" words)
        self.base = ""
        self.memory = {}
        # what the lazy loads left on the store, read when opened or all in
        # the background (units/osdu_explorer/lazy_reads)
        self.lazy = LazyReads(state=core.state, etp_connector=core.etp_connector, tree=core.tree,
                              progressive=progressive)
        super().__init__(core)

    # ---- the explorer's state --------------------------------------------------------

    def _remember(self, path, **fields):
        """Keep `fields` of the dataspace at `path` for the current server."""
        if self.base and path:
            self.memory.setdefault(self.base, {}).setdefault(path, {}).update(fields)

    def _publish(self, **changes):
        """The explorer's state with `changes`, pushed at once."""
        explorer = dict(self.state.osdu_explorer or osdu_explorer.empty_state())
        explorer.update(changes)
        # the rows this session has read are marked: the widget shows them
        # in the green of the logo
        loaded = set(self.state.ui_etp_loaded_dataspaces or [])
        explorer["dataspaces"] = [dict(row, loaded=row.get("uri") in loaded)
                                  for row in (explorer.get("dataspaces") or [])]
        self.state.osdu_explorer = explorer
        self.state.flush()

    def _rows_with(self, key, value, **fields):
        """The explorer's rows, `fields` set on the one whose `key` is `value`."""
        return [dict(row, **fields) if row.get(key) == value else row
                for row in (self.state.osdu_explorer.get("dataspaces") or [])]

    def _forget_reads(self):
        """No facade, nothing of its dataspaces read: a new listing or a
        disconnection."""
        self.rest = None
        self.inventory = {}
        self.kinds = {}

    # ---- the rows and their facts ----------------------------------------------------

    async def list_dataspaces(self):
        """The rows right after the connection: the names at once, then the
        facade's dates and sizes, and the facts scan started."""
        uris = list(self.state.etp_dataspaces or [])
        self._forget_reads()
        fresh = osdu_explorer.empty_state()
        fresh.update(status="listing", dataspaces=osdu_explorer.names_only(uris), total=len(uris))
        self._publish(**fresh)
        credentials = self.osdu_etp.credentials
        base = osdu_explorer.rest_base(credentials.get("url"))
        if not base:
            print(f"[fespp] osdu explorer: no REST facade for {credentials.get('url')}: names only", flush=True)
            self._publish(status="done", message="No REST facade beside this ETP endpoint: names only.")
            return
        rest = osdu_explorer.Rest(base, osdu_explorer.search_url(credentials["url"]), credentials.get("partition"),
                                  credentials["token"], credentials.get("token_type", "Bearer"))
        try:
            rows = await asyncio.to_thread(osdu_explorer.list_dataspaces, rest, uris)
        except osdu_explorer.OsduError as exc:
            print(f"[fespp] osdu explorer: facade {base} refused: {exc}", flush=True)
            self._publish(status="done", message=f"REST facade not reachable ({exc}): names only.")
            return
        self.base = base
        kept = self._recall(rows, self.memory.get(base) or {})
        self.rest = rest
        print(f"[fespp] osdu explorer: {len(rows)} dataspaces from {base}, facts scan starts"
              + (f" ({kept} unchanged since the last visit: facts kept)" if kept else ""), flush=True)
        self._publish(status="idle", rest=True, dataspaces=rows, total=len(rows))
        self.osdu_scan()

    def _recall(self, rows, known):
        """The facts, names and kinds read of this server before (`known`),
        for every dataspace the store has not written since: kept, not
        scanned again; a dataspace written since, or new, is marked
        `changed`. Gives how many rows kept their facts."""
        kept = 0
        for row in rows:
            old = known.get(row.get("path"))
            # the seconds its last read took, whatever the store wrote since:
            # the Load button says them, the bar fills at that pace
            if old and old.get("load_seconds"):
                row["load_seconds"] = old["load_seconds"]
            if old is None:
                row["changed"] = bool(known)          # new since the last visit, when there was one
            elif (old.get("last_write") == row.get("last_write") and old.get("facts")
                  and not old["facts"].get("error")):
                row.update(facts=old["facts"], scan="done", progress=1.0, changed=False)
                self.inventory[row["path"]] = old.get("inventory") or []
                if old.get("kinds"):
                    self.kinds[row["path"]] = old["kinds"]
                    row["kinds"] = old.get("kinds_summary")
                kept += 1
            else:
                row["changed"] = True
        return kept

    def osdu_scan(self):
        """The facts scan of the rows listed, one at a time."""
        rest = self.rest
        if rest is None or (self.scan_task is not None and not self.scan_task.done()):
            return
        self.scan_task = asyncio.ensure_future(self._scan(rest))

    async def _scan(self, rest):
        """The facts of every row not read yet, SCAN_PARALLEL dataspaces at
        a time, the most recent first."""
        # (a row whose facts the memory of the server gave is done already)
        rows = [row if (row.get("scan") == "done" and row.get("facts")) else dict(row, scan="pending", progress=0.0)
                for row in (self.state.osdu_explorer.get("dataspaces") or [])]
        done = {"n": sum(1 for row in rows if row.get("scan") == "done")}
        self._publish(status="scanning", scanned=done["n"], total=len(rows), dataspaces=rows)
        # SCAN_PARALLEL dataspaces at a time, the most recent first: one
        # dataspace takes several seconds (three calls) and the server
        # answers several side by side; the loop only stitches the answers in
        gate = asyncio.Semaphore(osdu_explorer.SCAN_PARALLEL)
        started = time.monotonic()
        order = sorted((row for row in rows if row.get("scan") != "done"),
                       key=lambda row: row.get("last_write") or "", reverse=True)
        await asyncio.gather(*(self._scan_row(rest, row, gate, done) for row in order))
        if self.rest is rest:
            print(f"[fespp] osdu explorer: facts of {len(rows)} dataspaces read in "
                  f"{time.monotonic() - started:.0f} s", flush=True)
            self._publish(status="done")

    def _mark(self, path, **fields):
        """One row's scan state, what the widget draws it with: "pending" (a
        blue line), "scanning" with a progress 0..1 (a bar from blue to
        green), "done" (a green dot), "error"."""
        self._publish(dataspaces=self._rows_with("path", path, **fields))

    async def _scan_row(self, rest, row, gate, done):
        """The facts and the names of the objects of one row, said as they
        come; nothing once the facade is not the current one any more.
        `done` counts the rows scanned."""
        async with gate:
            if self.rest is not rest:       # disconnected meanwhile
                return
            self._mark(row["path"], scan="scanning", progress=0.15)
            try:
                facts = await asyncio.to_thread(osdu_explorer.dataspace_facts, rest, row["path"])
                if self.rest is not rest:
                    return
                # the facts are on screen at once; the names of its objects
                # (what the search box finds a well, a property or a horizon
                # by) come second
                self._mark(row["path"], facts=facts, scan="scanning", progress=0.6)
                self.inventory[row["path"]] = await asyncio.to_thread(
                    osdu_explorer.dataspace_inventory, rest, row["path"])
                outcome = "done"
            except osdu_explorer.OsduError as exc:
                facts, outcome = {"error": str(exc)}, "error"
            except Exception as exc:            # a thread's surprise never kills the loop
                facts, outcome = {"error": repr(exc)}, "error"
        if self.rest is not rest:
            return
        done["n"] += 1
        if outcome == "done":
            self._remember(row["path"], last_write=row.get("last_write"), facts=facts,
                           inventory=self.inventory.get(row["path"]) or [])
        self._publish(dataspaces=self._rows_with("path", row["path"], facts=facts, scan=outcome, progress=1.0),
                      scanned=done["n"])
        if facts.get("error"):
            print(f"[fespp] osdu explorer: {row['path']}: {facts['error']}", flush=True)

    # ---- the property kinds, the search box and the catalogue ------------------------

    def _mark_kinds(self, uri, kinds):
        """One row's `kinds`: "reading", {total, kinds, unknown} or {error}."""
        self._publish(dataspaces=self._rows_with("uri", uri, kinds=kinds))

    async def osdu_kinds(self, payload):
        """The property KINDS of one dataspace — porosity, permeability…,
        what no resource list carries — read by the plugin over the ETP
        session into a scratch repository, nothing loaded in the tree
        (repo_query.inventory_lines, the properties and their PropertyKind
        objects only). The row's `kinds` goes "reading", then {total, kinds,
        unknown} or {error}; the search box then finds a kind. The plugin
        answers synchronously, seconds on a hosted store, on the server
        loop: one at a time, never while a dataspace loads."""
        uri = ((payload or {}).get("uri") or "").strip()
        rows = list(self.state.osdu_explorer.get("dataspaces") or [])
        row = next((row for row in rows if row.get("uri") == uri), None)
        if row is None or not self.etp_connector.is_connected:
            return
        if self.state.etp_connecting or self.kinds_busy:
            self._mark_kinds(uri, {"error": "a dataspace is being read: ask again when it is done"})
            return
        source = self.etp_connector.get_source()
        if not repo_query.has_inventory(source):
            self._mark_kinds(uri, {"error": "the FESPP plugin of this server predates the dataspace inventory"})
            return
        self.kinds_busy = True
        self._mark_kinds(uri, "reading")
        await asyncio.sleep(0.05)       # the "reading" state reaches the browser before the loop blocks
        started = time.monotonic()
        parsed = self._read_kinds(source, row, (payload or {}).get("refresh"))
        if parsed.get("error"):
            self._mark_kinds(uri, {"error": parsed["error"]})
            return
        self._kinds_read(row, parsed, started)
        # a search typed meanwhile ranks with the kinds now
        typed = ((self.state.osdu_explorer.get("find") or {}).get("text") or "").strip()
        if typed:
            await self.osdu_find({"text": typed})

    def _read_kinds(self, source, row, refresh):
        """The plugin's inventory of the properties of `row`, parsed
        (engine/osdu_explorer.parse_inventory), {error} when it failed."""
        uri = row.get("uri")
        try:
            # the plugin answers an unchanged tag from its cache (and checks
            # the store's stamp behind a changed one): a refresh asked for
            # is a new tag
            tag = (f"{self.osdu_etp.connection['gen']}:{row.get('last_write') or '-'}:"
                   f"{int(time.time()) if refresh else 0}")
            with capture_vtk_messages(self.state) as messages:
                lines = repo_query.inventory_lines(source, uri, ",".join(osdu_explorer.KIND_TYPES), tag)
            say_etp_timing(messages)
            return osdu_explorer.parse_inventory(lines)
        except Exception as exc:
            print(f"[fespp] osdu kinds: {uri}: {exc!r}", flush=True)
            return {"error": str(exc) or repr(exc), "objects": [], "info": {}}
        finally:
            self.kinds_busy = False

    def _kinds_read(self, row, parsed, started):
        """The kinds read of `row`: on its row, in the memory of the server,
        in the session log."""
        path = row.get("path")
        summary = osdu_explorer.kinds_summary(parsed["objects"])
        self.kinds[path] = osdu_explorer.kind_rows(parsed["objects"])
        self._remember(path, last_write=row.get("last_write"), kinds=self.kinds[path], kinds_summary=summary)
        self._mark_kinds(row.get("uri"), summary)
        info = parsed.get("info") or {}
        print(f"[fespp] osdu kinds: {path}: {summary['total']} properties, {len(summary['kinds'])} kinds"
              f" ({info.get('fetched', '?')} fetched, from_cache={info.get('from_cache', '?')},"
              f" plugin {info.get('seconds', '?')} s) in {time.monotonic() - started:.1f} s",
              file=sys.stderr, flush=True)

    async def osdu_find(self, payload):
        """The search box: ranked at once from what the scan inventoried
        (every dataspace of the server), then completed by the OSDU
        catalogue when it answers (the published ones); a newer text
        supersedes a catalogue answer still on its way."""
        text = ((payload or {}).get("text") or "").strip()
        rows = list(self.state.osdu_explorer.get("dataspaces") or [])
        # the facade's rows, the properties among them replaced by the
        # plugin's once their kinds were read
        inventories = {path: osdu_explorer.merge_inventories(self.inventory.get(path), self.kinds.get(path))
                       for path in set(self.inventory) | set(self.kinds)}
        found = osdu_explorer.find(text, rows, inventories)
        self._publish(find=found)
        rest = self.rest
        if rest is None or len(text) < 3:
            return
        ticket = object()
        self.find_ticket = ticket
        try:
            catalogue = await asyncio.to_thread(osdu_explorer.catalogue_search, rest, text)
        except osdu_explorer.OsduError as exc:
            print(f"[fespp] osdu explorer: catalog for {text!r}: {exc}", flush=True)
            return
        if self.find_ticket is ticket:
            self._publish(find=osdu_explorer.merge_catalogue(found, catalogue, rows))

    async def osdu_search(self, payload):
        """The catalogue searched for `text` (the OSDU Search)."""
        text = ((payload or {}).get("text") or "").strip()
        rest = self.rest
        if rest is None:
            return
        self._publish(search={"text": text, "status": "searching", "total": 0, "dataspaces": [], "components": [],
                              "message": ""})
        try:
            catalogue = await asyncio.to_thread(osdu_explorer.catalogue_search, rest, text)
            self._publish(search={"text": text, "status": "done", "message": "", **catalogue})
        except osdu_explorer.OsduError as exc:
            self._publish(search={"text": text, "status": "error", "total": 0, "dataspaces": [], "components": [],
                                  "message": str(exc)})

    # ---- what a lazy load left on the store --------------------------------------------

    def lazy_read_all(self):
        """Read in the background every object the lazy loads left on the
        store (the assistant's door asks it, and a load while an assistant
        view is open). A no-op when nothing waits or the read already runs."""
        self.lazy.read_all(self.publish_lazy_read)

    def tree_node_open(self, path):
        """A tree node the user expanded: the objects it and its children
        name, and what they hold (a grid's properties, a well's frames and
        channels), read from the store in ONE request when a lazy load left
        them there. A no-op on a file, or once nothing waits."""
        self.lazy.node_open(path, self.publish_lazy_read)

    def _reader_of_all_open(self):
        """Whether a view that weighs every property is open."""
        multi_view = self.multi_view()
        try:
            return bool(multi_view is not None
                        and any(multi_view.panel_ids_of_kind(kind) for kind in READS_ALL_KINDS))
        except Exception as exc:
            print("[fespp] lazy fetch: open views unknown, nothing read in the background:", exc, flush=True)
            return False

    # ---- a dataspace loaded, the server let go -----------------------------------------

    async def etp_select(self, payload):
        """The explorer's Load: one dataspace read into the tree, once more
        over a new session when the first read gave nothing."""
        dataspace = ((payload or {}).get("dataspace") or "").strip()
        if not dataspace or not self.etp_connector.is_connected:
            return
        state = self.state
        state.etp_connecting = True
        state.etp_status = f"Loading dataspace {dataspace} …"
        state.flush()
        # the flush only queues the message: the loop must turn once for it
        # to reach the browser BEFORE the plugin's call blocks the loop for
        # the whole load (minutes on a hosted store). Without this turn the
        # explorer's Load bar, which waits ten seconds for "busy", gave up
        # and the row looked idle while the dataspace was still being read
        # (the PO, 12/10, a Load clicked during the facts scan).
        await asyncio.sleep(0.05)
        # how long a dataspace takes to reach the tree, in the session log:
        # what tells a slow server from a large dataspace
        started = time.monotonic()
        # the verdict of the reads as far as they went: the log line says it
        # whatever ends the load
        verdict = {"ok": False}
        try:
            await self._load(dataspace, verdict, started)
        except Exception as exc:
            print("[fespp] etp_select error:", exc, flush=True)
            state.etp_status = f"Failed to load dataspace {dataspace}."
        finally:
            state.etp_connecting = False
            print(f"[fespp] etp_select: {dataspace} {'loaded' if verdict['ok'] else 'not loaded'} "
                  f"in {time.monotonic() - started:.1f} s", file=sys.stderr, flush=True)

    async def _load(self, dataspace, verdict, started):
        """Read `dataspace`, again over a new session when nothing came and
        one may help, and say how it went."""
        empty, lost = await self._read(dataspace, verdict)
        etp_debug(f"etp_select: first attempt ok={verdict['ok']} empty={empty} lost={lost}; vtk tail="
                  f"{self._vtk_tail()}")
        expired = not verdict["ok"] and self.osdu_etp.token_expired()
        # A new session only while no object of this connection is in
        # memory — on an old plugin, where the objects already read would
        # keep the dead session (see units/osdu_etp RELOAD_TO_READ_MORE); a
        # plugin that rebinds them reconnects whatever is in memory. The
        # first dataspace of a session that died before anything was read
        # is the case this retry was first for.
        fresh_start = not self.state.ui_etp_loaded_dataspaces or self.osdu_etp.plugin_rebinds()
        if not verdict["ok"] and self.osdu_etp.credentials and not expired and fresh_start:
            lost = await self._read_again(dataspace, verdict, lost)
        if verdict["ok"]:
            self._loaded(dataspace, started)
        else:
            self.state.etp_status = self._not_loaded_text(dataspace, expired, lost)

    async def _read(self, dataspace, verdict):
        """One read of `dataspace` into the tree: (whether FESPP said it was
        empty, whether the session is lost); `verdict["ok"]` its outcome."""
        with capture_vtk_messages(self.state) as messages:
            # On success this ends with controller.update_data_information()
            # -> tree + assembly_xml refresh, same path as an EPC load.
            verdict["ok"] = await etp.select_etp_dataspace(self.etp_connector, dataspace)
        # The connector's verdict counts the tree's children: a tree that
        # already holds another dataspace has some, so a dataspace that
        # gave nothing would pass as loaded. FESPP's own warning, and
        # fetpapi's, decide.
        say_etp_timing(messages)
        empty = etp.said_empty(messages, dataspace)
        lost = self.osdu_etp.session_lost()
        verdict["ok"] = verdict["ok"] and not empty and not lost
        return empty, lost

    async def _read_again(self, dataspace, verdict, lost):
        """The read of `dataspace` once more, over a new session: whether
        the session is lost after it (`lost` when no session opened)."""
        self.state.etp_status = ("Nothing received — the server probably "
                                 "closed the session. Reconnecting …")
        self.state.flush()
        # Close the old fetpapi session BEFORE opening a new one:
        # reconnecting over a still-live session leaves its asio
        # handlers orphaned, and the process crashes seconds later.
        try:
            self.etp_connector.disconnect()
            etp_debug("etp_select: old session closed before reconnect")
        except Exception as exc:
            etp_debug(f"etp_select: disconnect before reconnect failed: {exc}")
        if not await self.osdu_etp.reopen():
            etp_debug("etp_select: reconnect FAILED")
            return lost
        asyncio.ensure_future(self.osdu_etp.watch_session(self.osdu_etp.connection["gen"],
                                                          self.osdu_etp.credentials.get("expiry")))
        _empty, lost = await self._read(dataspace, verdict)
        etp_debug(f"etp_select: retry after reconnect ok={verdict['ok']}; vtk tail={self._vtk_tail()}")
        return lost

    def _vtk_tail(self):
        """The last VTK messages, cut short: what the ETP trace quotes."""
        return [str((message or {}).get("text") or "")[:200]
                for message in (self.state.vtk_log_messages or [])[-5:]]

    def _loaded(self, dataspace, started):
        """`dataspace` in the tree: said, its lazy objects read when opened,
        it and the seconds it took on its row."""
        state = self.state
        state.etp_status = f"Dataspace {dataspace} loaded."
        # what this load left on the store is read when opened; all of
        # it in the background only while an assistant view is open
        self.lazy.new_load()
        if self._reader_of_all_open():
            self.controller.lazy_read_all()
        loaded = list(state.ui_etp_loaded_dataspaces or [])
        if dataspace not in loaded:
            state.ui_etp_loaded_dataspaces = loaded + [dataspace]
        # how long this dataspace took, on the row and in the memory
        # of this server: the next Load of it shows a bar filling at
        # that pace, and the Load button says "about N s last time"
        seconds = round(time.monotonic() - started, 1)
        rows = []
        for row in (state.osdu_explorer or {}).get("dataspaces") or []:
            if row.get("uri") == dataspace:
                row = dict(row, load_seconds=seconds)
                self._remember(row.get("path"), load_seconds=seconds)
            rows.append(row)
        self._publish(dataspaces=rows)

    def _not_loaded_text(self, dataspace, expired, lost):
        """Why `dataspace` did not reach the tree, as the OSDU tab says it."""
        if expired:
            # a reconnection with the same token would be refused too
            return ("The token has expired: connect again with a"
                    " fresh one to read this dataspace.")
        if lost:
            return (f"Nothing received for {dataspace}: the connection"
                    " to the server was lost. " + self.osdu_etp.next_after_loss())
        if self.state.etp_connected:
            return (f"Nothing received for {dataspace}: it holds nothing this"
                    " application reads, or the server dropped the session. If"
                    " another dataspace gives nothing too, reload the page and"
                    " resume from the Session button.")
        return ("Reconnection failed — the token may have "
                "expired. Connect again with a fresh one.")

    def etp_disconnect(self):
        """The Disconnect button: the server let go, the explorer emptied."""
        state = self.state
        # a stepped read from this server ends here: no step after the
        # session. It STOPS (not a newer generation, which would skip its
        # catch-up): what was not read is unticked, and the reason is said
        if (state.ui_load_progress or {}).get("running"):
            self.progressive["stop"] = True
            self.progressive["disconnected"] = True
            self.progress(**dict(state.ui_load_progress, stopping=True))
        try:
            self.etp_connector.disconnect()
        except Exception as exc:
            print("[fespp] etp_disconnect error:", exc, flush=True)
        state.etp_connected = self.etp_connector.is_connected
        if state.etp_connected:
            return
        self.osdu_etp.credentials.clear()
        self._forget_reads()
        if self.scan_task is not None and not self.scan_task.done():
            self.scan_task.cancel()
        state.osdu_explorer = osdu_explorer.empty_state()
        state.etp_dataspaces = []
        state.etp_status = ""
        state.ui_etp_endpoint = {}
        state.ui_etp_loaded_dataspaces = []
