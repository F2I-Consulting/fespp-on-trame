"""The OSDU tab of the Import data door: the connection to an ETP server,
its dataspaces and the ETP session watched while it lasts.

Coroutines: ParaView proxies are not thread-safe, so every call stays on the
server thread, but the waits (connect polled up to 30 s, the dataspace
fetched in two attempts) sleep on the loop, so a slow server never freezes
the other sessions of the process. trame awaits a trigger's coroutine. The
flush before the work pushes the "in flight" state first.

Last successful credentials, kept in session memory only: OSDU servers (ADME
notably) close idle WebSockets, and vtkETPSource's ConnectionTag never
reflects the drop. The only reliable signal is a select that yields nothing,
at which point etp_select reconnects and retries once."""
import asyncio
import sys
import time

from fesviz.engine import etp, repo_query, vtk_log
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit

# What the reader can do once the session is gone. On an OLD plugin a new
# connection in the same page is NOT offered: FESPP's objects already read
# keep a pointer to the session that read them (fetpapi FesapiHdfProxy), so a
# new session leaves them pointing at a dead one: a crash as soon as one of
# their arrays is read. A new page, resumed from the Session button, reads
# everything again through one live session. A plugin of 2026-10-10 or later
# REBINDS those proxies to the new session
# (ResqmlDataRepositoryToVtkPartitionedDataSetCollection::connect), so the
# same page reconnects — by itself when the token is still valid
# (`watch_session`), else from the Import dialog.
RELOAD_TO_READ_MORE = ("What is shown stays; to read more, reload the page and resume"
                       " from the Session button, which keeps the last state.")
CONNECT_TO_READ_MORE = ("What is shown stays; connect again from the Import dialog (a fresh"
                        " token if the old one expired): what was read is kept and reads on.")
#: how long before the token's end the reader is warned, in seconds
TOKEN_WARNING = 300


def widget_bindings(controller):
    """The attributes the upload door's two ETP / OSDU forms share (the
    import dialog's OSDU tab, a session's prefilled form): each binds the
    state key or the controller of its own name."""
    return dict(
        etp_connected=("etp_connected", False),
        etp_connecting=("etp_connecting", False),
        etp_step=("etp_step", ""),
        etp_dataspaces=("etp_dataspaces", []),
        etp_status=("etp_status", ""),
        etp_connect=(controller.etp_connect, "[$event]"),
        etp_select=(controller.etp_select, "[$event]"),
        etp_disconnect=controller.etp_disconnect,
        osdu_explorer=("osdu_explorer", {}),
        osdu_scan=controller.osdu_scan,
        osdu_search=(controller.osdu_search, "[$event]"),
        osdu_find=(controller.osdu_find, "[$event]"),
        osdu_kinds=(controller.osdu_kinds, "[$event]"),
    )


def time_left_text(expiry):
    """"57 min", "1 h 12 min": how long the token has left, said without a
    clock time — the server does not know the reader's zone."""
    minutes = max(0, int((expiry - time.time()) // 60))
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


class OsduEtp(Unit):
    """The server side of the OSDU tab of the Import data door (the widget
    `fesviz_upload`, its ETP / OSDU form bound by `widget_bindings` in
    fesviz/__main__): the connection, its token, the ETP session watched,
    and why a store closed reads nothing more (`ctx.store_closed`, which
    app/features/tick_question asks before a tick reads from the store).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx` and the ETP connector. The rest is named:

    - `list_dataspaces()`: the dataspace explorer's rows read once connected, a coroutine (units/osdu_explorer);
    - `say(text)`: the session-wide snackbar (app/features/node_helpers).
    """

    # what the OSDU tab's Connect button calls
    controllers = ("etp_connect",)
    # whether the store is connected, a connection under way and its step
    # ("Requesting new ETP session", "Reading the dataspace list": "" outside
    # a connection), the store's dataspace names and what the tab says
    owned_keys = {"etp_connected": False, "etp_connecting": False, "etp_step": "", "etp_dataspaces": [],
                  "etp_status": ""}

    def __init__(self, core, *, list_dataspaces, say):
        self.etp_connector = core.etp_connector
        self.list_dataspaces = list_dataspaces
        self.say = say
        # the last credentials that connected (url, partition, token,
        # token_type, expiry), in session memory only: the reconnections
        # read them, a disconnection clears them
        self.credentials = {}
        # The ETP session can die under the application: the server closes
        # the socket, fetpapi's own reconnection is refused, and from then on
        # every request fails; fetpapi says so on stderr only (engine/vtk_log
        # ETP_LOST). `lost_mark` is its count at the connection; `gen`
        # numbers the connections, so a watcher of an older one stops.
        self.connection = {"gen": 0, "lost_mark": 0, "lost_said": False}
        super().__init__(core)
        self.ctx.store_closed = self.store_closed

    # ---- what is known of the session ---------------------------------------------

    def token_expired(self):
        """The Bearer token of the connection is past its end (engine/etp
        token_expiry): the server refuses everything from then on."""
        expiry = self.credentials.get("expiry")
        return bool(expiry) and time.time() >= expiry

    def session_lost(self):
        """The ETP session of this connection is gone (fetpapi said so)."""
        return self.etp_connector.is_connected and vtk_log.ETP_LOST["count"] > self.connection["lost_mark"]

    def plugin_rebinds(self):
        """This plugin build rebinds the HDF proxies of the objects already
        read to a new session: the inventory property dates from the same
        build, so it is the probe (hasattr is blind on these proxies)."""
        try:
            return repo_query.has_inventory(self.etp_connector.get_source())
        except Exception as exc:
            print(f"[fespp] etp: the plugin probe failed ({exc!r}): read as an old plugin", flush=True)
            return False

    def next_after_loss(self):
        """What the reader can do once the session is gone."""
        return CONNECT_TO_READ_MORE if self.plugin_rebinds() else RELOAD_TO_READ_MORE

    def store_closed(self):
        """Why nothing more can be read from the store, "" while it can: the
        reader disconnected, the token ended or the server closed the
        session. What was read stays in the tree and in the views; a read
        asked of a closed store would wait on a session that is gone."""
        if not self.etp_connector.is_connected:
            return ("Disconnected from the OSDU server: what is shown stays; connect again"
                    " from the Import dialog to read more.")
        if self.token_expired():
            return ("The OSDU token has expired: nothing more can be read from the server."
                    " Connect again with a fresh token.")
        if self.session_lost():
            return "The connection to the OSDU server was lost. " + self.next_after_loss()
        return ""

    # ---- a session opened ------------------------------------------------------------

    async def open_session(self, url, partition, token, token_type="Bearer"):
        """Connect the store (engine/etp, the dataspace names with it): True
        when it is connected, the connections numbered on."""
        try:
            with capture_vtk_messages(self.state):
                await etp.connect_to_etp(self.state, self.etp_connector, url, partition, token,
                                         token_type=token_type)
        except Exception as exc:
            print("[fespp] etp_connect error:", exc, flush=True)
        self.state.etp_connected = self.etp_connector.is_connected
        if self.state.etp_connected:
            # a new session: what fetpapi said of the previous one is past
            self.connection["gen"] += 1
            self.connection["lost_mark"] = vtk_log.ETP_LOST["count"]
            self.connection["lost_said"] = False
        return self.state.etp_connected

    async def reopen(self):
        """A new session with the credentials in memory: True when it is open."""
        credentials = self.credentials
        return await self.open_session(credentials["url"], credentials.get("partition"),
                                       credentials["token"], credentials.get("token_type", "Bearer"))

    async def etp_connect(self, payload):
        """The Connect button: the ETP session first, then the dataspace
        list the explorer starts from, each step said on the button."""
        payload = payload or {}
        url = (payload.get("url") or "").strip()
        partition = (payload.get("partition") or "").strip()
        token, token_type = etp.credentials(payload)
        if not url or not token:
            return
        state = self.state
        state.etp_connecting = True
        state.etp_status = f"Connecting to {url} …"
        # the steps of the connection, on the Connect button (the PO's
        # manager, 13/10: "on voit juste Connecting"): the ETP session
        # first (TLS, RequestSession, the store's dataspace names: a few
        # seconds on a hosted store), then the REST list the explorer
        # starts from. The page adds "(waiting for server…)" by itself
        # when a step lasts. A flush and a turn of the loop: the step must
        # reach the browser before the plugin's call holds the loop.
        state.etp_step = "Requesting new ETP session"
        state.flush()
        await asyncio.sleep(0.05)
        started = time.monotonic()
        try:
            connected = await self.open_session(url, partition, token, token_type)
        finally:
            state.etp_connecting = False
        if not connected:
            state.etp_step = ""
            state.etp_status = ("Connection failed (timeout or refused) — check URL, data partition and "
                                + ("user and password." if token_type == "Basic" else "token."))
            return
        expiry = etp.token_expiry(token, token_type)
        self.credentials.update(url=url, partition=partition, token=token, token_type=token_type, expiry=expiry)
        state.ui_etp_endpoint = {"url": url, "partition": partition}
        await self._connected(expiry, started)

    async def _connected(self, expiry, started):
        """A connection made: said with the token's time left, its session
        watched, then the explorer's dataspace list read."""
        state = self.state
        state.etp_status = (
            f"Connected — {len(state.etp_dataspaces or [])} dataspace(s)"
            + (f" · token valid for {time_left_text(expiry)}" if expiry else ""))
        if expiry:
            # the end of the token only, in UTC: the token itself never
            # reaches a log
            print(f"[fespp] etp: token valid until "
                  f"{time.strftime('%H:%M', time.gmtime(expiry))} UTC "
                  f"({time_left_text(expiry)})", file=sys.stderr, flush=True)
        asyncio.ensure_future(self.watch_session(self.connection["gen"], expiry))
        state.etp_step = "Reading the dataspace list"
        state.flush()
        listed = time.monotonic()
        try:
            await self.list_dataspaces()
        finally:
            state.etp_step = ""
        print(f"[fespp] etp connect: session in {listed - started:.1f} s, dataspace list in "
              f"{time.monotonic() - listed:.1f} s", file=sys.stderr, flush=True)

    # ---- the session watched -----------------------------------------------------------

    async def watch_session(self, generation, expiry):
        """Tell the reader when the connection or its token ends.

        The loss of the connection is said within two seconds; the token's
        end five minutes before, and again when it has passed. Past either,
        every read fails: the reader must hear it from the application, not
        guess it from a load that never ends."""
        warned = False
        while self.connection["gen"] == generation and self.etp_connector.is_connected:
            if self.session_lost() and not self.connection["lost_said"]:
                self.connection["lost_said"] = True
                if await self._said_lost(expiry):
                    return
            if expiry:
                left = expiry - time.time()
                if left <= 0:
                    self.state.etp_status = ("The token has expired: connect again with a"
                                             " fresh one to keep reading from the server.")
                    self.say("The OSDU token has expired: nothing more can be read from the"
                             " server. Connect again with a fresh token.")
                    self.state.flush()
                    return
                if left <= TOKEN_WARNING and not warned:
                    warned = True
                    self.say(f"The OSDU token expires in {time_left_text(expiry)}: connect again"
                             " with a fresh one to keep reading from the server.")
                    self.state.flush()
            await asyncio.sleep(2.0)

    async def _said_lost(self, expiry):
        """The session is lost: a new one at once when it can be, the reader
        told otherwise. True when the watch of this session ends here."""
        state = self.state
        print(f"[fespp] etp: session lost ({vtk_log.ETP_LOST['line']})", file=sys.stderr, flush=True)
        # the plugin rebinds what was read and the token still holds: a new
        # session at once, while nothing is in flight (a load or a stepped
        # read handles its own loss)
        if (self.plugin_rebinds() and self.credentials and not self.token_expired()
                and not state.etp_connecting
                and not (state.ui_load_progress or {}).get("running")):
            if await self._reconnect(expiry):
                return True
            state.etp_status = ("The connection to the server was lost and could not be"
                                " reopened. " + self.next_after_loss())
            self.say("The connection to the OSDU server was lost and could not be reopened. "
                     + self.next_after_loss())
            state.flush()
            return True
        state.etp_status = "The connection to the server was lost. " + self.next_after_loss()
        self.say("The connection to the OSDU server was lost (the server closed it). "
                 + self.next_after_loss())
        state.flush()
        return False

    async def _reconnect(self, expiry):
        """A new session in the same page, with the credentials in memory,
        once the plugin is known to rebind what was read. True when the
        server is back."""
        self.state.etp_status = "The connection to the server was lost: reconnecting …"
        self.state.flush()
        try:
            self.etp_connector.disconnect()
        except Exception as exc:
            print(f"[fespp] etp: disconnect before the reconnection failed: {exc}", flush=True)
        reopened = await self.reopen()
        if reopened:
            self.state.etp_status = "Reconnected to the server (it had closed the session); what was read is kept."
            self.say("The OSDU server had closed the session: reconnected, what was read is kept.")
            self.state.flush()
            asyncio.ensure_future(self.watch_session(self.connection["gen"], expiry))
        return reopened
