"""The objects a lazy dataspace load left on the store (FESPP, 2026-10-14):
in the tree from the discovery's edges, their XML read when OPENED: a node
selected (the plugin reads it with what it holds: a grid with its
properties), a tree node expanded (`tree_node_open`), a query on its uuid.
Everything is read in the background only while an assistant view is open
(`lazy_read_all`): the assistant names properties by their kind. LAZY_BATCH
at a time (about 0.3 s on ADME), never during a load, never while a camera
is moved: the views are rendered on this loop, and a read froze their frames
(the PO, 14/10, a grid turning by jerks for the 20 s of the read). Once all
are in, the tree is refreshed. `gen` numbers the loads: a newer one takes
the loop over."""
import asyncio
import time

from fesviz.engine import repo_query, row_object

#: the objects read in the background per request
LAZY_BATCH = 40
#: the objects a tree node opened may read in one request
NODE_OPEN_MAX = 3000


def node_uuids(path, node_id, assembly):
    """The uuids the tree node `path` (`node_id` in `assembly`) and its
    children name, each once, in the order of the tree."""
    names = [path.rsplit("/", 1)[-1]]
    try:
        names += [assembly.GetNodeName(assembly.GetChild(node_id, index))
                  for index in range(assembly.GetNumberOfChildren(node_id))]
    except Exception as exc:
        print(f"[fespp] lazy fetch (opened node): children of {path} not listed:", exc, flush=True)
    uuids = []
    for name in names:
        uuid = row_object.uuid_of(name)
        if uuid and uuid not in uuids:
            uuids.append(uuid)
    return uuids


def holds_vector(assembly, node_id):
    """Whether a child of the node `node_id` is a vector property (more
    than one component); False when the counts cannot be read."""
    try:
        for index in range(assembly.GetNumberOfChildren(node_id)):
            child = assembly.GetChild(node_id, index)
            if int(assembly.GetAttributeOrDefault(child, "componentCount", "1") or 1) > 1:
                return True
    except Exception as exc:
        print("[fespp] lazy fetch (opened node): component counts unread, tree not sent:", exc, flush=True)
    return False


class LazyReads:
    """What the lazy loads of the session left on the store, read when a
    tree node opens or all in the background (units/osdu_explorer).

    - `state`: the trame state: the loads, the connection and the dataspaces loaded are read in it;
    - `etp_connector`: the store's connector (engine/sources/etp_connector);
    - `tree`: the assembly mirror (engine/tree);
    - `progressive`: the stepped read's state, its `stepping` read (a dict of app/boot).

    What a read brought is told by the `publish_lazy_read(xml=True)` each
    read is given (app/boot, through units/osdu_explorer).
    """

    def __init__(self, *, state, etp_connector, tree, progressive):
        self.state = state
        self.etp_connector = etp_connector
        self.tree = tree
        self.progressive = progressive
        # `gen` numbers the loads, `nonce` the requests; `running`: the load
        # whose objects are read in the background; `remaining`: how many
        # objects wait on the store, None while unknown
        self.gen = 0
        self.nonce = 0
        self.running = None
        self.remaining = None

    def new_load(self):
        """A dataspace loaded: what it left on the store waits to be read."""
        self.gen += 1
        self.remaining = None

    def source(self):
        """The ETP source when its plugin reads lazy objects, else None."""
        try:
            source = self.etp_connector.get_source() if self.etp_connector.is_connected else None
            return source if source is not None and repo_query.has_lazy_fetch(source) else None
        except Exception as exc:
            print("[fespp] lazy fetch: no channel:", exc, flush=True)
            return None

    def busy(self):
        """A load, a connection, a stepped read, or a hand on a camera."""
        from fesviz.app.views.camera import ACTIVITY
        return (self.state.ui_loading or self.state.etp_connecting or self.progressive["stepping"]
                or bool((self.state.ui_load_progress or {}).get("running"))
                or not ACTIVITY.quiet())

    def read_all(self, publish_lazy_read):
        """Read in the background every object the lazy loads left on the
        store, the trees then told by `publish_lazy_read()`. A no-op when
        nothing waits or the read already runs."""
        if self.remaining == 0 or self.running == self.gen:
            return
        if not self.state.ui_etp_loaded_dataspaces or self.source() is None:
            return
        asyncio.ensure_future(self._read_in_background(self.gen, publish_lazy_read))

    async def _read_in_background(self, generation, publish_lazy_read):
        """Every object the load `generation` left on the store, LAZY_BATCH
        at a time while nothing else holds the loop, then the trees told; a
        newer load stops it."""
        source = self.source()
        if source is None:
            return
        self.running = generation
        try:
            started = time.monotonic()
            fetched_all = 0
            while self.gen == generation and self.etp_connector.is_connected:
                if self.busy():
                    await asyncio.sleep(0.3)
                    continue
                self.nonce += 1
                try:
                    answer = repo_query.lazy_fetch(source, LAZY_BATCH, self.nonce)
                except Exception as exc:
                    print("[fespp] lazy fetch error:", exc, flush=True)
                    return
                if answer is None:
                    return
                remaining, fetched, _seconds = answer
                self.remaining = remaining
                fetched_all += fetched
                if remaining == 0 or fetched == 0:
                    break
                # a turn of the loop between batches: a frame, a click
                await asyncio.sleep(0.05)
            if self.gen != generation or not fetched_all:
                return
            print(f"[fespp] lazy fetch: {fetched_all} objects read in the background"
                  f" in {time.monotonic() - started:.1f} s", flush=True)
            while self.busy():
                await asyncio.sleep(0.5)
                if self.gen != generation:
                    return
            publish_lazy_read()
            self.state.flush()
        finally:
            if self.running == generation:
                self.running = None

    def node_open(self, path, publish_lazy_read):
        """The objects the tree node `path` and its children name, and what
        they hold, read from the store in ONE request when a lazy load left
        them there, the trees then told by `publish_lazy_read(xml)`. A no-op
        on a file, or once nothing waits."""
        if not path or self.remaining == 0 or not self.state.ui_etp_loaded_dataspaces:
            return
        source = self.source()
        node_id = self.tree.find_node_id(path) if source is not None else None
        if node_id is None:
            return
        assembly = getattr(self.tree, "_data_assembly", None)
        uuids = node_uuids(path, node_id, assembly)
        if not uuids:
            return
        self.nonce += 1
        try:
            answer = repo_query.lazy_fetch(source, NODE_OPEN_MAX, self.nonce, uuids)
        except Exception as exc:
            print("[fespp] lazy fetch (opened node):", exc, flush=True)
            return
        if answer is None:
            return
        self.remaining = answer[0]
        if answer[1]:
            # the browser tree only shows the ×N of a vector property: the
            # 2.6 MB of XML go again only when one was just read
            publish_lazy_read(xml=holds_vector(assembly, node_id))
