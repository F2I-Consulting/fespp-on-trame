"""The XML explorer view.

A reference chain is a graph, and a 420 px card is the wrong room for
walking one. The explorer is its own view: per PANEL, a list of tabs, each
tab a navigation STACK. Descending is a click; coming back is the
breadcrumb, and keeping several places open at once is what the tabs are
for — a single stack loses the branch you left."""
from fesviz.engine import repo_query, row_object
from fesviz.units.base import Unit

#: the repeated properties whose indices one relations answer reads
SERIES_MAX = 400


class XmlExplorer(Unit):
    """The server side of the XML explorer view (the widget
    `fesviz_xmlviewer`, mounted by app/views/xml_panel) and of the doors that
    open it on an object: a row of a tree, a pick in a 3D view, the
    Attributes card's Explore, the assistant.

    `core` (app/core/context.Core) gives the shared services: the state, the
    controller, the tree, the sources and the multi-view. It takes nothing
    else."""

    # what the explorer, the Attributes card, the session and the assistant call
    controllers = ("xml_open", "xml_open_active", "xml_raw", "xml_relations", "xml_follow", "xml_back",
                   "xml_select_tab", "xml_close_tab", "xml_search", "xml_pick", "xml_new_tab")
    # whether this plugin build answers the relationship query; per explorer
    # panel, its tabs and the active one, the XML of the object the tab is on
    # and the note above it, the Graph reading's relationships and the raw
    # XMLs beside it, the hits of its own find
    owned_keys = {"ui_xml_relations_ok": False, "xml_tabs__": None, "xml_tab__": None, "xml_xml__": None,
                  "xml_note__": None, "xml_relations__": None, "xml_raws__": None, "xml_hits__": None}

    def __init__(self, core):
        self.active_data_source = core.active_data_source
        super().__init__(core)

    # ---- the panel's tabs -----------------------------------------------------------

    def _tabs_of(self, view_id):
        """(tabs, the active one's index) of the explorer panel `view_id`, the
        index kept within the tabs."""
        tabs = list(getattr(self.state, f"xml_tabs__{view_id}", None) or [])
        index = int(getattr(self.state, f"xml_tab__{view_id}", 0) or 0)
        if tabs:
            index = max(0, min(index, len(tabs) - 1))
        return tabs, index

    def _show(self, view_id, tabs, index, note="", with_note=False):
        """Publish a panel's state and fetch what its active tab points at.
        A note alone says why a follow led nowhere and the body stays
        empty; `with_note` shows the object under the note (a row that
        opened something other than what it names)."""
        self.state[f"xml_tabs__{view_id}"] = tabs
        self.state[f"xml_tab__{view_id}"] = index
        self.state[f"xml_note__{view_id}"] = note
        # Does this plugin build answer the relationship query at all? On an
        # older one both directions come back empty, which reads exactly like
        # "this object is related to nothing" — the Graph reading says which
        # of the two it is showing instead of letting the reader guess.
        try:
            self.state.ui_xml_relations_ok = repo_query.has_relations(self.active_data_source.get_source())
        except Exception as exc:
            self.state.ui_xml_relations_ok = False
            print("[fespp] xml relations probe:", exc, flush=True)
        text = ""
        if tabs and (with_note or not note):
            stack = tabs[index].get("stack") or []
            if stack:
                try:
                    text = repo_query.object_xml(self.active_data_source.get_source(), stack[-1]["uuid"])
                except repo_query.ChannelMissing:
                    self.state[f"xml_note__{view_id}"] = _no_channel("to browse objects")
                except Exception as exc:
                    print("[fespp] xml explorer error:", exc, flush=True)
        self.state[f"xml_xml__{view_id}"] = text

    def _explorer_panel(self):
        """The one explorer panel's id, the panel opened when there is none
        and brought to the front otherwise; None when it cannot be."""
        multi_view = self.multi_view()
        if multi_view is None:
            return None
        try:
            return str(multi_view.add_view(kind="xml"))
        except Exception as exc:
            print("[fespp] open xml explorer error:", exc, flush=True)
            return None

    # ---- its doors --------------------------------------------------------------------

    def xml_open(self, uuid, title, note=""):
        """The explorer on one object: a new TAB of the one explorer panel
        (opened when there is none, brought to the front otherwise).

        A tab per click, deliberately: following a reference from a 3D
        view's Attributes card is a branch of the exploration, not a
        replacement of it, and the tabs keep every branch at hand.
        """
        uuid = (uuid or "").strip()
        if not uuid:
            return
        view_id = self._explorer_panel()
        if view_id is None:
            return
        tab = {"title": title or uuid[:8],
               "stack": [{"uuid": uuid, "title": title or uuid[:8]}]}
        # the one explorer panel (views_config): the object opens as a new
        # tab of it, the branches already open kept
        tabs, _index = self._tabs_of(view_id)
        tabs = tabs + [tab]
        self._show(view_id, tabs, len(tabs) - 1, note, with_note=bool(note))

    def open_from_path(self, path):
        """The XML explorer on the object a row of the tree, a pick in the
        3D view or the active node stands for (engine/row_object says
        which: the row itself, the grid of a grid folder, the TimeSeries
        of a series row, the completion of a perforation). A row that
        opens something other than what it names says so above the
        object; a row with no object of its own, or nothing active, still
        opens an explorer panel — one that says so, instead of a click
        that does nothing."""
        path = path or ""
        title, holder = self._row_names(path)
        uuid, note = row_object.resolve(path.rsplit("/", 1)[-1], title, holder) if path else ("", "")
        if uuid:
            self.xml_open(uuid, title or uuid[:8], note)
            return
        view_id = self._explorer_panel()
        if view_id is None:
            return
        if not path:
            note = ("Nothing is active in this view: click a row of the"
                    " tree, or right-click an object, and explore from there.")
        # the one explorer panel keeps its tabs under the note
        tabs, index = self._tabs_of(view_id)
        self._show(view_id, tabs, index, note, with_note=bool(tabs))

    def _row_names(self, path):
        """(title, holder) of the tree row `path`: the name the reader knows
        its object by, and the title of the completion holding it ("" for
        either when there is none)."""
        tree = self.tree
        node_id = tree.find_node_id(path) if path else None
        if node_id is None:
            return "", ""
        # the name the reader knows the object by: a grid's geometry
        # leaf (a pick on a grid shown without a property) is titled
        # "SolidColor" by FESPP and its properties folder "properties";
        # both open the grid, whose folder carries the grid's name
        title = tree.find_rep_title(node_id) or tree.find_label(node_id) or ""
        if (tree.find_type(node_id) or "") == "PropertiesFolder":
            grid_id = tree.find_parent_node_id_with_type(node_id, "GridContainer")
            title = (tree.find_title(grid_id) if grid_id is not None else "") or title
        completion_id = tree.find_parent_node_id_with_type(node_id, "Completion")
        holder = (tree.find_title(completion_id) or "") if completion_id is not None else ""
        return title, holder

    def xml_open_active(self, view_id):
        """The Attributes card's Explore: the explorer on the node the card
        shows — this view's active node."""
        view_id = str(view_id or "")
        self.open_from_path(getattr(self.state, f"active_path__{view_id}", "") or "")

    # ---- the Graph reading ------------------------------------------------------------

    def xml_raw(self, payload, view_id):
        """The Graph reading's right-click "View raw": an object's XML shown
        beside the graph, without leaving the object the tab is on (the PO,
        16/10). `payload` = {uuid, title, type, action}: "show" (the raw
        replaces the unpinned one), "pin" (kept when the next one comes, or
        released), "close"."""
        view_id = str(view_id or "")
        payload = payload or {}
        uuid = str(payload.get("uuid") or "").strip()
        action = str(payload.get("action") or "show")
        raws_key = f"xml_raws__{view_id}"
        raws = [dict(raw) for raw in (getattr(self.state, raws_key, None) or [])]
        if not view_id or not uuid:
            return
        if action == "close":
            self.state[raws_key] = [raw for raw in raws if raw["uuid"] != uuid]
            return
        if action == "pin":
            for raw in raws:
                if raw["uuid"] == uuid:
                    raw["pinned"] = not raw.get("pinned")
            self.state[raws_key] = raws
            return
        if any(raw["uuid"] == uuid for raw in raws):
            return          # already beside the graph
        source = self.active_data_source.get_source()
        try:
            xml = repo_query.object_xml(source, uuid)
        except Exception as exc:
            print(f"[fespp] xml raw ({uuid}):", exc, flush=True)
            self.state[f"xml_note__{view_id}"] = f"The XML of this object could not be read ({exc})."
            return
        kept = [raw for raw in raws if raw.get("pinned")]
        self.state[raws_key] = kept + [{"uuid": uuid, "title": str(payload.get("title") or uuid[:8]),
                                        "type": str(payload.get("type") or ""), "xml": xml or "",
                                        "pinned": False}]

    def xml_relations(self, uuid, view_id):
        """The Graph reading asks for one object's relationships; the answer
        is merged into this panel's map so the walk keeps what it already
        has, and a row already answered is never asked again.

        The map is keyed by the reader's assembly TAG: another file loaded is
        another repository, and a uuid that meant something there means
        something else — or nothing — here."""
        view_id = str(view_id or "")
        uuid = str(uuid or "").strip()
        if not view_id or not uuid:
            return
        relations_key = f"xml_relations__{view_id}"
        source = self.active_data_source.get_source()
        try:
            tag = repo_query.tag(source)
        except Exception as exc:
            print(f"[fespp] xml relations tag ({view_id}):", exc, flush=True)
            tag = 0
        have = dict(getattr(self.state, relations_key, None) or {})
        if have.get("__tag") != tag:
            have = {"__tag": tag}
        if uuid in have:
            return
        try:
            relations = repo_query.object_relations(source, uuid, cache_tag=tag)
            _mark_series(source, tag, relations)
            have[uuid] = relations
        except repo_query.ChannelMissing:
            self.state[f"xml_note__{view_id}"] = _no_channel("to walk the object graph")
            return
        except Exception as exc:
            print(f"[fespp] xml relations ({uuid}):", exc, flush=True)
            self.state[f"xml_note__{view_id}"] = (
                f"The relationships of this object could not be read ({exc}).")
            return
        self.state[relations_key] = have

    # ---- the walk ---------------------------------------------------------------------

    def xml_follow(self, ref, view_id):
        """A DataObjectReference was clicked INSIDE the explorer: push it onto
        the active tab's stack. The referenced object need not be in the tree
        — most are not — only in the reader's repository."""
        view_id = str(view_id or "")
        ref = ref or {}
        uuid = (ref.get("uuid") or "").strip()
        if not view_id or not uuid:
            return
        tabs, index = self._tabs_of(view_id)
        if not tabs:
            return
        title = ref.get("title") or uuid[:8]
        try:
            text = repo_query.object_xml(self.active_data_source.get_source(), uuid)
        except Exception:
            text = ""
        if not text:
            self._show(view_id, tabs, index,
                       "This object is not in the loaded data — the reference "
                       "points outside it.")
            return
        tabs[index] = dict(tabs[index])
        tabs[index]["stack"] = list(tabs[index].get("stack") or []) + [
            {"uuid": uuid, "title": title}]
        tabs[index]["title"] = title
        self._show(view_id, tabs, index)

    def xml_back(self, depth, view_id):
        """Walk the active tab's stack back; depth = entries to keep."""
        view_id = str(view_id or "")
        if not view_id:
            return
        tabs, index = self._tabs_of(view_id)
        if not tabs:
            return
        stack = list(tabs[index].get("stack") or [])
        keep = max(1, min(int(depth or 1), len(stack)))
        tabs[index] = dict(tabs[index])
        tabs[index]["stack"] = stack[:keep]
        tabs[index]["title"] = stack[keep - 1]["title"]
        self._show(view_id, tabs, index)

    def xml_select_tab(self, index, view_id):
        """The tab `index` of the panel brought to the front."""
        view_id = str(view_id or "")
        tabs, _index = self._tabs_of(view_id)
        if not view_id or not tabs:
            return
        self._show(view_id, tabs, max(0, min(int(index or 0), len(tabs) - 1)))

    def xml_close_tab(self, index, view_id):
        """The tab `index` of the panel closed, the last one kept."""
        view_id = str(view_id or "")
        tabs, active = self._tabs_of(view_id)
        if not view_id or len(tabs) <= 1:
            return          # the last tab stays: an empty explorer says nothing
        tabs.pop(max(0, min(int(index or 0), len(tabs) - 1)))
        self._show(view_id, tabs, min(active, len(tabs) - 1))

    def xml_new_tab(self, view_id):
        """Duplicate the active tab, so a branch can be explored without
        losing where you were."""
        view_id = str(view_id or "")
        tabs, index = self._tabs_of(view_id)
        if not view_id or not tabs:
            return
        clone = {"title": tabs[index].get("title", ""),
                 "stack": list(tabs[index].get("stack") or [])}
        tabs.append(clone)
        self._show(view_id, tabs, len(tabs) - 1)

    # ---- its own find -----------------------------------------------------------------

    def xml_search(self, text, view_id):
        """The explorer's own door: the objects of the repository whose
        title, type or uuid carry every word typed — at most sixty, the
        panel says how many there were. An empty text clears the list."""
        view_id = str(view_id or "")
        if not view_id:
            return
        text = (text or "").strip()
        if not text:
            self.state[f"xml_hits__{view_id}"] = _no_hits()
            return
        note = ""
        try:
            index = repo_query.object_index(self.active_data_source.get_source())
        except repo_query.ChannelMissing:
            index, note = [], _no_channel("to find objects here")
        except Exception as exc:
            print("[fespp] xml search error:", exc, flush=True)
            index, note = [], f"The repository could not be listed: {exc}"
        if not index and not note:
            note = ("Nothing to find: no file is loaded, or this FESPP build"
                    " does not list its objects (rebuild the plugin).")
        hits, total = repo_query.search_index(index, text)
        self.state[f"xml_hits__{view_id}"] = {
            "query": text, "total": total, "note": note,
            "hits": [{"uuid": hit["uuid"], "title": hit["title"] or hit["uuid"][:8],
                      "type": hit["type"], "partial": bool(hit.get("partial"))} for hit in hits]}

    def xml_pick(self, ref, view_id):
        """An object picked in the explorer's own list: a new tab of THIS
        panel (the user is already where the reading happens), the list
        cleared."""
        view_id = str(view_id or "")
        uuid = str((ref or {}).get("uuid") or "").strip()
        if not view_id or not uuid:
            return
        title = (ref or {}).get("title") or uuid[:8]
        tabs, _index = self._tabs_of(view_id)
        tabs.append({"title": title, "stack": [{"uuid": uuid, "title": title}]})
        self.state[f"xml_hits__{view_id}"] = _no_hits()
        self._show(view_id, tabs, len(tabs) - 1)


def _mark_series(source, tag, relations):
    """The properties a relations answer lists several times under one
    title (one per time step, one per realization: Volve's GasSat, once
    per step) carry their index — `ts`, `real` — read from their own XML
    in ONE round trip, so the Graph reading draws them as ONE time series
    or realization set (the PO, 16/10)."""
    for side in ("target", "source"):
        repeated = _repeated_properties(relations.get(side) or [])
        if not repeated:
            continue
        if len(repeated) > SERIES_MAX:
            print(f"[fespp] xml relations: {len(repeated)} repeated properties,"
                  f" the indices of the first {SERIES_MAX} read", flush=True)
            repeated = repeated[:SERIES_MAX]
        xmls = repo_query.object_xml(source, [item["uuid"] for item in repeated], cache_tag=tag)
        marked = 0
        for item, xml in zip(repeated, xmls):
            time_step, realization = repo_query.series_indices(xml)
            if time_step is not None:
                item["ts"] = time_step
            if realization is not None:
                item["real"] = realization
            marked += time_step is not None or realization is not None
        print(f"[fespp] xml relations: {len(repeated)} repeated properties ({side}),"
              f" {marked} with a time step or a realization", flush=True)


def _repeated_properties(items):
    """The properties among `items` listed more than once under one type
    and title."""
    seen = {}
    for item in items:
        if "Property" in (item.get("type") or ""):
            key = (item.get("type"), item.get("title") or "")
            seen[key] = seen.get(key, 0) + 1
    return [item for item in items if seen.get((item.get("type"), item.get("title") or ""), 0) > 1]


def _no_channel(purpose):
    """What the panel says on a plugin build without the query channel."""
    return f"This FESPP build has no query channel — rebuild the plugin {purpose}."


def _no_hits():
    """The find's list, empty."""
    return {"query": "", "hits": [], "total": 0, "note": ""}
