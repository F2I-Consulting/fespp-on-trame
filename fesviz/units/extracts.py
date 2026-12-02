"""Selection extracts: a grid's highlighted cells KEPT or REMOVED as an
ExtractSelection of its block (the "+" on the grid's tree row, the PO
15/10), their rows in the session's tree (eye, name, remove), and their
specs saved with a session and made again when it is restored (D2)."""
from functools import partial

import numpy as np
from paraview import servermanager
from paraview import simple as pvsimple

from fesviz.engine import derived_props
from fesviz.engine.state_defaults import z_scale_of
from fesviz.engine.utils import numfmt
from fesviz.engine.utils.runs import from_runs, to_runs
from fesviz.units.base import Unit


class Extracts(Unit):
    """The server side of the selection extracts: the "+" of a grid's row
    and the eye, pencil and × of a session row in a 3D view's tree (the
    widget `fesviz_tree`, mounted by app/views/widgets/data_tree), and the
    session door's extracts (app/session_host).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, `ctx`, the active source, the eyes, the displays, the
    render scheduler, the derived-property store and the selection of the 3D
    views. The rest is named:

    - `derived_fanout(scrub_paths=paths)`: the panels told a formula is gone (units/calculator, made after this unit);
    - `derived_forget(path)`: a formula's values dropped (units/formulas);
    - `display_title(path, fallback)`: the name a node is shown by (units/node_words);
    - `extract_cells(extract)`: {source flat: cell ids} an extract holds (units/picking, made after this unit);
    - `globe_scene(view_id)`: the scene of a Globe view, None for any other view (units/globe, made after this unit);
    - `live_view_ids()`: the ids of the 3D views alive (units/formulas);
    - `nav_note(view_id, text)`: a line said under a 3D view (units/navigation, made after this unit);
    - `push_array_label(view_id)`: the view's "Colored by" said again (units/node_words);
    - `pv_view_of(view_id)`: the ParaView view of a 3D view, or None (units/navigation, made after this unit);
    - `refresh_calculator(panel_id)`: a calculator panel listed again (units/calculator, made after this unit);
    - `refresh_values(view_id)`: the view's Values page asked again as it stands (units/selection_state);
    - `rep_path_of(path)`: the representation a node belongs to (engine/blocks.Blocks);
    - `session_rows`: the session's rows in the trees, their colour and who draws a grid (units/session_rows).
    """

    # the tree's "+" and session rows, and the session door
    controllers = ("selection_extract", "session_view_extracts", "session_restore_extracts", "session_row_eye",
                   "extracts_step_aside", "session_row_rename", "session_row_remove")

    def __init__(self, core, *, derived_fanout, derived_forget, display_title, extract_cells, globe_scene,
                 live_view_ids, nav_note, push_array_label, pv_view_of, refresh_calculator, refresh_values,
                 rep_path_of, session_rows):
        self.active_data_source = core.active_data_source
        self.eyes = core.eyes
        self.displays = core.displays
        self.scheduler = core.scheduler
        self.derived_store = core.derived_store
        self.selection = core.selection
        self.derived_fanout = derived_fanout
        self.derived_forget = derived_forget
        self.display_title = display_title
        self.extract_cells = extract_cells
        self.globe_scene = globe_scene
        self.live_view_ids = live_view_ids
        self.nav_note = nav_note
        self.push_array_label = push_array_label
        self.pv_view_of = pv_view_of
        self.refresh_calculator = refresh_calculator
        self.refresh_values = refresh_values
        self.rep_path_of = rep_path_of
        self.session_rows = session_rows
        # the extracts made in the session, numbered on: x1, x2...
        self.made_count = 0
        super().__init__(core)

    # ---- the "+" of a grid's row -----------------------------------------------------

    def selection_extract(self, payload, view_id):
        """The "+" of a grid's tree row: {path, mode} — "keep" the cells
        highlighted in this view, or "remove" them."""
        view_id = str(view_id or "")
        if self.globe_scene(view_id) is not None:
            # an extract is drawn in local metres: never on the Earth (D13)
            self.nav_note(view_id, "No extract on the Earth: keep or remove cells in a 3D view")
            return
        payload = payload or {}
        mode = "remove" if payload.get("mode") == "remove" else "keep"
        row = str(payload.get("path") or "")
        rep_path = self.rep_path_of(row) or row
        pv_view = self.pv_view_of(view_id)
        if not rep_path or pv_view is None:
            self.nav_note(view_id, "This grid is not drawn in this view")
            return
        own = list(self.ctx.assembly_index.flat_indices(rep_path, subtree=False))
        chosen = self._cells_chosen(view_id, payload, mode, rep_path, own)
        if chosen is None:
            return
        self.made_count += 1
        extract_id = f"x{self.made_count}"
        made = self._extracted(view_id, extract_id, rep_path, own, chosen, pv_view)
        if made is None:
            return
        extract = self._entry(view_id, extract_id, mode, rep_path, own, chosen, made)
        said = extract["title"]
        if payload.get("title"):
            # a saved session's name for it
            extract["title"] = " ".join(str(payload["title"]).split())[:80]
            extract["named"] = True
        self._hold(view_id, extract, chosen["base"], pv_view)
        self.nav_note(view_id, said)

    def _cells_chosen(self, view_id, payload, mode, rep_path, own):
        """{picked: {source flat: cells}, base: the extract it is made from or
        None, invert, field} of the extract asked; None, said, when this
        view highlights no cell of the grid."""
        spec = payload.get("cells")
        if spec is not None:
            # a saved session's extract made again: its cells by the grid's
            # block ordinal, as runs (session_restore_extracts)
            picked = {own[ordinal]: from_runs(runs) for ordinal, runs in spec if 0 <= int(ordinal) < len(own)}
            return {"picked": picked, "base": None, "invert": bool(payload.get("invert")),
                    "field": "POINT" if payload.get("field") == "POINT" else "CELL"}
        picked = {flat: cells for flat, cells in (self.selection.cells.get(view_id) or {}).items() if flat in own}
        if not picked:
            self.nav_note(view_id, "No cell of this grid is highlighted in this view")
            return None
        # a point set's selection is of its points: they are what is kept
        # or taken out (app/scene/selection_sources)
        field = "POINT" if set(picked) <= self.selection.points_of(view_id) else "CELL"
        # a selection made ON an extract works from it: "remove" takes the
        # cells out of THAT extract, not out of the whole grid (the PO, 15/10)
        base = next((extract for extract in self.selection.extracts.get(view_id, [])
                     if extract["id"] == self.selection.origin.get(view_id) and extract["rep_path"] == rep_path),
                    None)
        if base is not None and field == "POINT":
            # an extract of points carries no cell ids to work from: the
            # points are kept or taken out of the whole point set
            base = None
        if base is not None and mode == "remove":
            held = self.extract_cells(base)
            picked = {flat: np.setdiff1d(cells, np.asarray(picked.get(flat, []), dtype="int64")).tolist()
                      for flat, cells in held.items()}
            invert = False
        else:
            invert = mode == "remove"
        return {"picked": picked, "base": base, "invert": invert, "field": field}

    def _extracted(self, view_id, extract_id, rep_path, own, chosen, pv_view):
        """{block, extracted, display, count, ids} of the extract drawn in the
        view: the grid's block, the cells chosen out of it, their number;
        None, said, when it cannot be made (its proxies deleted)."""
        block = extracted = None
        try:
            source = self.active_data_source.get_display_source()
            proxy = source if hasattr(source, "SMProxy") else servermanager._getPyProxy(source)
            block = pvsimple.ExtractBlock(registrationName=f"selection_{extract_id}_block__{view_id}", Input=proxy)
            self._set_on_grid(view_id, block, rep_path)
            ids = self._block_ids(block, rep_path, own, chosen)
            id_source = servermanager.sources.CompositeDataIDSelectionSource(
                IDs=ids, FieldType=chosen["field"], InsideOut=1 if chosen["invert"] else 0)
            extracted = pvsimple.ExtractSelection(registrationName=f"selection_{extract_id}__{view_id}",
                                                  Input=block, Selection=id_source)
            extracted.UpdatePipeline()
            information = extracted.GetDataInformation()
            count = int(information.GetNumberOfPoints() if chosen["field"] == "POINT"
                        else information.GetNumberOfCells())
            display = pvsimple.Show(extracted, pv_view)
            display.Representation = getattr(self.state, f"ui_rep_style__{view_id}", None) or "Surface"
            display.Scale = [1.0, 1.0, z_scale_of(self.state, view_id)]
        except Exception as exc:
            print(f"[fespp] selection extract ({view_id}):", exc, flush=True)
            for proxy in (extracted, block):
                try:
                    if proxy is not None:
                        pvsimple.Delete(proxy)
                except Exception as exc2:
                    print(f"[fespp] extract cleanup ({view_id}):", exc2, flush=True)
            self.nav_note(view_id, f"The selection could not be extracted: {exc}")
            return None
        return {"block": block, "extracted": extracted, "display": display, "count": count, "ids": ids}

    def _set_on_grid(self, view_id, block, rep_path):
        """The extract-block filter `block` set on the grid and updated (the
        assembly path IS the selector, engine/blockscope/assembly_index)."""
        try:
            block.Assembly = "Assembly"
        except Exception as exc:
            print(f"[fespp] extract block assembly ({view_id}):", exc, flush=True)
        block.Selectors = [rep_path]
        block.UpdatePipeline()

    def _block_ids(self, block, rep_path, own, chosen):
        """[flat, 0, cell, ...] of the chosen cells in the extracted block:
        the grid's datasets there, in the source's order, the selection's
        composite indices re-based on them."""
        output = block.GetClientSideObject().GetOutputDataObject(0)
        block_flats = self.session_rows.collection_flats(output, rep_path)
        mapping = dict(zip(own, block_flats)) if len(own) == len(block_flats) else {}
        ids = []
        for flat, cells in chosen["picked"].items():
            block_flat = mapping.get(flat)
            if block_flat is not None:
                for cell in cells:
                    ids += [block_flat, 0, int(cell)]
        if not ids:
            raise RuntimeError("the highlighted cells could not be matched to the grid's block"
                               if chosen["base"] is None else "nothing of the extract would be left")
        return ids

    def _entry(self, view_id, extract_id, mode, rep_path, own, chosen, made):
        """The extract as the view keeps it: its proxies, its row and title,
        and what a session keeps to make it again."""
        base, field = chosen["base"], chosen["field"]
        highlighted = (sum(len(cells) for cells in (self.selection.cells.get(view_id) or {}).values())
                       if base is not None else len(made["ids"]) // 3)
        grid = self.display_title(rep_path, rep_path.rsplit("/", 1)[-1])
        word = "points" if field == "POINT" else "cells"
        title = (f"Kept #{extract_id[1:]} · {numfmt.fmt_int(made['count'])} {word}" if mode == "keep"
                 else f"Removed #{extract_id[1:]} · {numfmt.fmt_int(made['count'])} {word} left")
        if base is not None:
            title += f" (from #{base['id'][1:]})"
        return {"id": extract_id, "vid": view_id, "path": f"session://{view_id}/{extract_id}",
                "row": self.session_rows.row_of_rep(rep_path), "rep_path": rep_path,
                # the assembly path IS the selector (engine/blockscope/assembly_index)
                "selector": rep_path, "mode": mode, "visible": True,
                "blk": made["block"], "ex": made["extracted"], "disp": made["display"], "title": title,
                # what a session keeps to make it again: the cells by the grid's
                # block ordinal (a composite index changes from one load to the
                # next), as runs, and whether they are kept or taken out
                "spec": {"cells": [[own.index(flat), to_runs(cells)] for flat, cells in chosen["picked"].items()
                                   if flat in own],
                         "invert": chosen["invert"], "field": field},
                "info": (f"{grid}: the {numfmt.fmt_int(highlighted)} highlighted {word[:-1]}(s) "
                         + ("kept" if mode == "keep" else "taken out")
                         + " — made in this session, not in the file; the grid comes back"
                           " when this is hidden or deleted")}

    def _hold(self, view_id, extract, base, pv_view):
        """The extract kept by the view, drawn in its grid's place, its row
        published."""
        self.selection.extracts.setdefault(view_id, []).append(extract)
        self.displays.add(view_id, f"extract:{extract['id']}", "extract", extract["disp"], follows_style=True,
                          close=partial(self._drop_extract, extract, publish=False))
        self.session_rows.extract_colour(extract)
        # the extract it was made from steps aside (kept in the tree, hidden)
        if base is not None and base["visible"]:
            base["visible"] = False
            try:
                pvsimple.Hide(base["ex"], pv_view)
            except Exception as exc:
                print(f"[fespp] extract: hide #{base['id']} ({view_id}):", exc, flush=True)
        # the selection stays: a Keep can be followed by a Remove of the same
        # cells, and the reader clears it
        self.session_rows.extract_layout(view_id, extract["selector"], extract["rep_path"])
        self.session_rows.publish_session_rows(view_id)

    def _drop_extract(self, extract, publish=True):
        """The extract deleted: its display and proxies, its place in the
        view; with `publish`, its grid drawn again and the rows said."""
        view_id = extract["vid"]
        self.displays.remove(view_id, f"extract:{extract['id']}")
        pv_view = self.pv_view_of(view_id)
        for proxy in (extract.get("ex"), extract.get("blk")):
            try:
                if proxy is extract.get("ex") and pv_view is not None:
                    pvsimple.Hide(proxy, pv_view)
                pvsimple.Delete(proxy)
            except Exception as exc:
                print(f"[fespp] extract drop ({view_id}):", exc, flush=True)
        extracts = self.selection.extracts.get(view_id, [])
        if extract in extracts:
            extracts.remove(extract)
        if self.selection.origin.get(view_id) == extract["id"]:
            self.selection.clear_origin(view_id)
        if publish:
            self.session_rows.extract_layout(view_id, extract["selector"], extract["rep_path"])
            self.session_rows.publish_session_rows(view_id)

    def _session_extract(self, view_id, path):
        """The extract of the view whose row is `path`, or None."""
        for extract in self.selection.extracts.get(view_id, []):
            if extract["path"] == path:
                return extract
        return None

    # ---- the session door -------------------------------------------------------------

    def session_view_extracts(self, view_id):
        """What a session keeps of this view's selection extracts, in the
        order they were made (04-verification D2); `path` is what the rest of
        the document names one by, it comes back under another."""
        return [{"path": extract["path"], "rep_path": extract["rep_path"], "row": extract["row"],
                 "mode": extract["mode"], "cells": extract["spec"]["cells"],
                 "invert": bool(extract["spec"]["invert"]), "field": extract["spec"].get("field", "CELL"),
                 # a name the reader gave it
                 "title": extract["title"] if extract.get("named") else None,
                 "visible": bool(extract["visible"])}
                for extract in self.selection.extracts.get(str(view_id), []) if extract.get("spec")]

    def session_restore_extracts(self, view_id, specs):
        """The view's selection extracts made as saved: the ones it holds
        go first, then each saved one is made again, shown or hidden. Returns
        {the path one was saved under: its path now}."""
        view_id = str(view_id or "")
        for extract in list(self.selection.extracts.get(view_id, [])):
            self._drop_extract(extract)
        back = {}
        for spec in specs or ():
            count_before = len(self.selection.extracts.get(view_id, []))
            self.selection_extract({"path": spec.get("row") or spec.get("rep_path") or "",
                                    "mode": spec.get("mode") or "keep",
                                    "cells": spec.get("cells") or [],
                                    "invert": bool(spec.get("invert")),
                                    "field": spec.get("field") or "CELL",
                                    "title": spec.get("title")}, view_id)
            extracts = self.selection.extracts.get(view_id, [])
            if len(extracts) > count_before:
                back[spec.get("path")] = extracts[-1]["path"]
                if not spec.get("visible", True):
                    self.session_row_eye({"path": extracts[-1]["path"]}, view_id)
        return back

    # ---- a session row's eye, pencil and × -------------------------------------------

    def session_row_eye(self, payload, view_id):
        """The eye of a session row: an extract shown or hidden in its view
        (the grid gives it its place, or takes it back)."""
        view_id = str(view_id or "")
        path = str((payload or {}).get("path") or "")
        if derived_props.is_derived(path):
            # an eye like any property's (app/scene/eyes)
            self.eyes.toggle(view_id, path)
            self.session_rows.publish_session_rows(view_id)
            # the geometry's Values card follows the formula's eye too, and
            # so does the Attributes card's "Colored by"
            self.refresh_values(view_id)
            self.push_array_label(view_id)
            return
        extract = self._session_extract(view_id, path)
        if extract is None:
            return
        self._extract_shown(view_id, extract, not extract["visible"])
        self.session_rows.extract_layout(view_id, extract["selector"], extract["rep_path"])
        self.session_rows.publish_session_rows(view_id)

    def _extract_shown(self, view_id, extract, shown):
        """The extract drawn in view `view_id`, or not."""
        extract["visible"] = shown
        pv_view = self.pv_view_of(view_id)
        try:
            if shown:
                pvsimple.Show(extract["ex"], pv_view)
            else:
                pvsimple.Hide(extract["ex"], pv_view)
        except Exception as exc:
            print(f"[fespp] extract eye ({view_id}):", exc, flush=True)

    def extracts_step_aside(self, rep_path, view_id):
        """The closed eye of a geometry an extract stands in for, opened:
        the grid drawn again, every extract shown in its place hidden (their
        rows stay, their eyes closed)."""
        view_id = str(view_id or "")
        shown = [extract for extract in self.selection.extracts.get(view_id, [])
                 if extract["rep_path"] == rep_path and extract["visible"]]
        for extract in shown:
            self._extract_shown(view_id, extract, False)
        if shown:
            self.session_rows.extract_layout(view_id, shown[0]["selector"], rep_path)
            self.session_rows.publish_session_rows(view_id)

    def session_row_rename(self, payload, view_id):
        """The pencil of an extract's row: its name, as the reader writes it
        (the PO, 20/10) — kept in a saved session. An empty name is no name:
        the row keeps the one it had. {path, title} (or `name`, a harness's
        word: its `title` would read as a node to find)."""
        view_id = str(view_id or "")
        payload = payload or {}
        extract = self._session_extract(view_id, str(payload.get("path") or ""))
        title = " ".join(str(payload.get("title") or payload.get("name") or "").split())[:80]
        if extract is None or not title or title == extract["title"]:
            return
        extract["title"] = title
        extract["named"] = True
        # the tree rows (and, through them, the Statistics rows), then the
        # view: its legends name the extract by its new name (the PO, 21/10)
        self.session_rows.publish_session_rows(view_id)
        self.scheduler.mark_dirty(view_id)
        self.scheduler.flush()

    def session_row_remove(self, payload, view_id):
        """The × of a session row: an extract deleted (its grid comes back),
        or a derived property dropped from the calculator."""
        view_id = str(view_id or "")
        path = str((payload or {}).get("path") or "")
        extract = self._session_extract(view_id, path)
        if extract is not None:
            self._drop_extract(extract)
            return
        if derived_props.is_derived(path):
            for other in self.live_view_ids():
                shown = self.eyes.get(other)
                if path in shown:
                    self.eyes.set(other, [eyed for eyed in shown if eyed != path])
            self.derived_forget(path)
            self.derived_store.delete(path)
            self.derived_store.publish(self.state)
            for panel_id in list(getattr(self.state, "ui_calc_panels", None) or []):
                self.refresh_calculator(panel_id)
            self.derived_fanout(scrub_paths=[path])
