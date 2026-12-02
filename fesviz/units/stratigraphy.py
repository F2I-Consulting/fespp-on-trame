"""The stratigraphic column of the loaded data, read through the reader's
query channel (engine/repo_query, engine/stratigraphy) when a view draws it:
the Stratigraphy view, and the Well log view with wells in it."""
from fesviz.engine import repo_query
from fesviz.engine import stratigraphy
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit


class Stratigraphy(Unit):
    """The server side of the Stratigraphy view's column (the widget
    `fesviz_stratigraphy`, mounted by app/views/stratigraphy_panel), the
    column the Well log view draws beside its wells, and what a load or a
    view's door asks of it.

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the sources and the multi-view. The rest is named:

    - `defer(name, fn, views)`: `fn` one turn later, the bar of `views` running until it is done (units/heavy);
    - `etp_on()`: whether an ETP server is read (units/globe).
    """

    # a load (units/epc_load), the views' doors (units/view_doors), and the
    # column's own gestures
    controllers = ("stratigraphy_on_demand", "ensure_stratigraphy", "refresh_stratigraphy", "strati_select",
                   "strati_pick")
    # the column ranks parsed from the loaded data and why it is empty when
    # it is; per view, the rank shown and the unit marked
    owned_keys = {"ui_strati_columns": [], "ui_strati_note": "", "ui_strati_selected_by_view": {},
                  "ui_strati_titles": {}}

    def __init__(self, core, *, defer, etp_on):
        self.active_data_source = core.active_data_source
        self.defer = defer
        self.etp_on = etp_on
        # what the column was read from last: ("channel", ETP on, the
        # reader's tag, the rank uuids), ("no-channel",); None while stale
        self.column_key = None
        super().__init__(core)

    def _strati_wanted(self):
        """Is a view that draws the stratigraphic column open: the
        Stratigraphy view, or the well-log panel with wells in it?"""
        multi_view = self.multi_view()
        if multi_view is None:
            return False
        try:
            if multi_view.panel_ids_of_kind("stratigraphy"):
                return True
            return bool(multi_view.panel_ids_of_kind("welllog")) and bool(
                getattr(self.state, "ui_welllog_wells", None))
        except Exception as exc:
            print("[fespp] stratigraphy: view lookup failed:", exc, flush=True)
            return False

    def stratigraphy_on_demand(self):
        """After a load the column is stale. Under ETP the lean load leaves
        the stratigraphic objects on the store and the first read of the
        column brings them over (785 objects, 2.6 to 3.8 s on a hosted
        store): that read happens now only when a view draws the column,
        and otherwise when such a view opens (`ensure_stratigraphy`)."""
        self.column_key = None
        if self._strati_wanted():
            self.refresh_stratigraphy()
        else:
            self.state.ui_strati_columns = []
            self.state.ui_strati_note = ""

    def ensure_stratigraphy(self):
        """A view that draws the column just opened or got a well: build it
        when it is stale, nothing otherwise."""
        if self.column_key is None:
            self.refresh_stratigraphy()

    def refresh_stratigraphy(self):
        """The column read again one turn later, behind the bars of the
        views that draw it."""
        multi_view = self.multi_view()
        views = ([*multi_view.panel_ids_of_kind("stratigraphy"), *multi_view.panel_ids_of_kind("welllog")]
                 if multi_view is not None else [])
        if views and self.column_key is None:
            self.state.ui_strati_note = "Reading the stratigraphic column…"
        self.defer("stratigraphy", self._refresh_now, views=views)

    def _refresh_now(self):
        """The column read now, what the reader says on the way kept."""
        with capture_vtk_messages(self.state):
            self._read_column()

    def _read_column(self):
        """The stratigraphic column of the loaded data, through the reader's
        query channel (engine/repo_query): fesapi is the source, so EPC and
        ETP behave alike. The XML is parsed in Python — the one field
        the column needs most, the chronostratigraphic bracket, is not in
        fesapi's typed API, and serializeIntoString hands it over for free.

        There is no zip fallback: the app reads RESQML through FESPP only, so
        an older plugin means no column and says so."""
        source = self.active_data_source.get_source()
        try:
            tag = repo_query.tag(source)
            ranks = tuple(repo_query.object_uuids(source, repo_query.TYPE_STRATI_RANK, cache_tag=tag))
            # update_data_information fires on far more than a new load;
            # the tag and the rank set are the whole question, and counting
            # ranks — never testing a string — is what keeps boot's
            # empty.epc (a valid, empty answer) from reading as data
            key = ("channel", self.etp_on(), tag, ranks)
            if key == self.column_key:
                return
            columns, note = _columns_of(source, ranks, tag)
        except repo_query.ChannelMissing:
            key, columns = ("no-channel",), []
            note = ("This FESPP build has no object query channel — rebuild "
                    "the plugin to read the stratigraphic column.")
        except Exception as exc:
            # say WHAT happened: a channel failure and a genuine absence look
            # identical to the user otherwise
            print("[fespp] stratigraphy error:", exc, flush=True)
            key, columns = None, []
            note = "The stratigraphic column could not be read (see the log)."
        self.column_key = key
        self._publish_column(columns, note)

    def _publish_column(self, columns, note):
        """The column and its note on screen; a panel whose rank is gone
        from the file shows the first one again."""
        self.state.ui_strati_columns = columns
        self.state.ui_strati_note = note
        uuids = {column["uuid"] for column in columns}
        chosen = dict(getattr(self.state, "ui_strati_selected_by_view", None) or {})
        kept = {panel_id: uuid for panel_id, uuid in chosen.items() if uuid in uuids}
        if kept != chosen:
            self.state.ui_strati_selected_by_view = kept

    def strati_select(self, uuid, view_id):
        """A rank was chosen in THIS panel's column: the other panels keep
        theirs (two ranks of one file read side by side)."""
        chosen = dict(getattr(self.state, "ui_strati_selected_by_view", None) or {})
        chosen[str(view_id or "")] = str(uuid or "")
        self.state.ui_strati_selected_by_view = chosen

    def strati_pick(self, unit_title, view_id):
        """A band was clicked: mark it in THIS view's column."""
        marks = dict(getattr(self.state, "ui_strati_titles", None) or {})
        view_id = str(view_id or "")
        marks[view_id] = "" if marks.get(view_id) == unit_title else (unit_title or "")
        self.state.ui_strati_titles = marks


def _columns_of(source, ranks, tag):
    """(columns, note): the columns of the ranks `ranks` and, when there is
    none, why."""
    columns, partial = [], ()
    if ranks:
        columns, partial = stratigraphy.build_columns_from_source(source, ranks, cache_tag=tag)
    if columns:
        return columns, ""
    if partial:
        # fesapi demotes a WHOLE rank to a stub over one reference it cannot
        # wrap — say so, or this reads as "the file has no column" when it
        # plainly has one
        return columns, (f"{len(partial)} stratigraphic column rank(s) are "
                         "reference stubs here: their objects are not "
                         "loaded, or fesapi could not read a reference "
                         "in them (see the log).")
    if ranks:
        return columns, "The stratigraphic column ranks carry no unit."
    return columns, "No stratigraphic column in the loaded data."
