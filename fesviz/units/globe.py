"""The Globe view (engine/blockscope/globe_scene.py): the projected CRS of the
data, the Globe card's state and its gestures, and whether the Globe is
offered at all.

The Earth texture ships INSIDE the package (assets/, declared in setup.cfg
package_data, found by engine/geo): in the container the code runs from the
venv site-packages, so a repo-relative path would resolve to nothing and the
Globe would silently lose its texture.
Earth imagery: several resolutions ship side by side and the Globe card
picks one. A whole-Earth texture can never be sharp at reservoir scale (even
16k is 2.4 km per pixel), so this buys the regional zooms, which is where the
context is actually read."""
import sys
from functools import partial

from fesviz.app.views import per_view_state
from fesviz.app.views.camera import FROM_THE_SOUTH, reset_camera_centered
from fesviz.engine import geo, repo_query
from fesviz.engine.blockscope.globe_scene import GlobeScene
from fesviz.engine.utils import numfmt
from fesviz.units.base import Unit

#: the one reason that is not the data's: the reader cannot be asked
CRS_NO_CHANNEL = ("the CRS could not be read: this FESPP build has no"
                  " object query channel — rebuild the plugin")
#: a well's own kinds, for a node the tree does not file under a Wellbore
WELL_KINDS = ("Trajectory", "WellboreTrajectory", "BlockedWellbore",
              "Frame", "SeismicWellboreFrame", "MarkerFrame")


class Globe(Unit):
    """The server side of the Globe view's card (the widget `fesviz_globe`,
    mounted by app/views/tools_config) and of what the rest of the app asks of
    the Globe: the projected CRS of the data, the scene of a Globe view, a
    view's first framing, the marks on the Earth, and whether the top bar
    offers the Globe.

    `core` (app/core/context.Core) gives the shared services: the state, the
    controller, `ctx`, the tree, the ETP connector, the sources, the render
    scheduler, the state batcher, the eyes and the multi-view. It takes
    nothing else."""

    # what the Globe card calls; `detect_crs` the well log too, `inherit_eyes`
    # a view split for the Globe (app/views/view_manager)
    controllers = ("detect_crs", "inherit_eyes", "globe_epsg", "globe_frame", "globe_texture", "globe_opacity")
    # the Earth imagery offered, the one chosen and why not finer (one for
    # the session); whether the top bar offers the Globe and why not — True
    # until proven otherwise, so an empty session does not hide it; per Globe
    # view, its card
    owned_keys = {"ui_globe_textures": [], "ui_globe_texture": geo.EARTH_TEXTURE_DEFAULT,
                  "ui_globe_texture_note": "", "ui_globe_ok": True, "ui_globe_why": "", "ui_globe__": None}

    def __init__(self, core):
        self.etp_connector = core.etp_connector
        self.active_data_source = core.active_data_source
        self.scheduler = core.scheduler
        self.batcher = core.batcher
        self.eyes = core.eyes
        # the CRS answers, kept by what the reader holds (`loaded_content`)
        self.crs_cache = {}
        # sticky: has ANY file loaded this session carried a usable projected CRS?
        self.crs_seen = False
        super().__init__(core)
        self.state.ui_globe_textures = geo.earth_textures_available()

    # ---- what the reader holds and its CRS ------------------------------------------

    def loaded_content(self):
        """What the reader holds, as a hashable key: whether a server is
        read, how many files the EPC collector was given, their names, the
        dataspaces loaded. A selection changes none of it, so what depends
        on the objects' definitions alone (a CRS, an array's name and codes)
        is kept under this key, never under the reader's AssemblyTag, which
        every step of a stepped read bumps."""
        source = self.active_data_source.get_source()
        # (the EPC collector's file list; the ETP source has no such property
        # and GetProperty answers None)
        files = source.GetProperty("Files") if hasattr(source, "GetProperty") else None
        file_count = files.GetNumberOfElements() if files is not None else -1
        names = sorted(str(entry.get("name")) for entry in (self.state.ui_loaded_files or [])
                       if isinstance(entry, dict))
        return (bool(self.etp_connector.is_connected), file_count, tuple(names),
                tuple(self.state.ui_etp_loaded_dataspaces or []))

    def etp_on(self):
        """Whether an ETP server is read."""
        try:
            connected = getattr(self.etp_connector, "is_connected", False)
            return bool(connected() if callable(connected) else connected)
        except Exception:
            return False

    def detect_crs(self, prefer="depth", codeless=False):
        """Projected EPSG of the loaded data (engine/geo.py), cached per CRS
        object set; `prefer` the vertical domain whose CRS answers when the
        data holds both ("time": a view switched to time names its axes
        after the time CRS, app/features/view_domain). Read through the reader query channel — fesapi's typed
        CRS accessors, not the part's XML — so it answers the same over a
        local EPC and over ETP, where there is no zip to look in. None —
        never an error — when no CRS object carries a code: the Globe card
        then asks for it. `codeless`: a CRS without a code answers too when
        none has one — what names the axes and their units needs no code
        (the PO, 29/10: drogon on ADME carries no EPSG, its axes went back
        to X Y Z while the file gives E (m) N (m))."""
        source = self.active_data_source.get_source()
        # The CRS objects come with the FILES and DATASPACES read, never with
        # a selection: the answer is kept by that content (`loaded_content`),
        # not by the reader's AssemblyTag, which every step of a stepped
        # read bumps — asking the channel for the CRS uuids again cost
        # 0.45 s a step on drogon (measured 12/10, the `step_cost` bench).
        want_time = prefer == "time"
        content = self.loaded_content() if not want_time else (self.loaded_content(), "time")
        if codeless:
            content = (content, "codeless")
        held = self.crs_cache.get(content)
        if held is not None and _still_held(held[1], source):
            return held[0]
        try:
            tag, uuids = _crs_uuids(source)
            own, fallback = _crs_of_domain(source, tag, uuids, want_time, codeless)
        except Exception:
            return None
        if not uuids:
            return None
        info = own or fallback
        self.crs_cache[content] = (info, None if own is not None else tag)
        return info

    def any_usable_crs(self):
        """(usable, first_info, n_crs, reason) over EVERY CRS object the
        reader holds. ``detect_crs`` stops at the first one carrying ANY
        code, so on its own a bad code would mask a good one loaded beside
        it. ``reason`` is the first projected-CRS "unknown" reason fesapi
        reports, for the card to quote when no code is found at all.

        Enumerated by fesapi TYPE, not by part name: the RESQML 2.2 CRS is a
        LocalEngineeringCompoundCrs, whose name carries no "3dCrs" at all, so
        a filename match would never see it."""
        source = self.active_data_source.get_source()
        try:
            tag, uuids = _crs_uuids(source)
            return _first_usable(source, tag, uuids) if uuids else (False, None, 0, "")
        except repo_query.ChannelMissing:
            # not "no CRS": the CRS could not be READ. The card must say
            # so, or the reader concludes the file has none.
            return False, None, 0, CRS_NO_CHANNEL
        except Exception:
            return False, None, 0, ""

    def publish_availability(self):
        """Can the loaded data be put on the Earth at all? The Globe is only
        offered when the answer is yes:

        - a projected CRS the projection accepts -> offer it
        - anything else (no CRS part, the fesapi 5215 placeholder, a
          geographic or vertical code)           -> hide it, with the reason
        - EXCEPT under ETP, kept offered: a dataspace is fetched without its
          secondary targets, so its CRS may still be a reference stub the
          reader cannot read, and the card is then the only place to supply
          the code

        A Globe view on unprojectable data can only ever come up empty, and
        silently — not offering it is the honest affordance.

        The question is asked of the WHOLE session, not of the last file: the
        collector's ``Files`` property only ever holds the most recent path, so
        looking there alone would make the answer depend on load ORDER — a bad
        CRS loaded after a good one would hide the Globe for data that
        projects fine."""
        usable, info, crs_count, reason = self.any_usable_crs()
        if usable or crs_count == 0 or self.etp_on():
            # Nothing LOCAL to judge — an ETP session (no CRS part is
            # reachable, the card asks for the code) or an empty one. Keyed on
            # the absence of CRS objects rather than on etp_on() alone: that
            # flag reads False while the connector is re-dialling, which would
            # make the button blink out mid-session.
            why = None
        elif not info:
            # what the data says about it, when it says anything — fesapi's
            # projected-CRS "unknown" reason, verbatim
            why = "no projected EPSG code in the loaded data" + _reason_text(reason)
        else:
            # A file whose ONLY CRS is a time one lands here with a perfectly
            # valid code: the Globe stays offered (the horizontal projection is
            # right, it is the vertical axis that is time) and the card's hint
            # is what says so. Deliberate — hiding the view would tell the user
            # less than showing it with the warning.
            why = geo.epsg_problem(info.get("epsg"))
        if not why:
            self.crs_seen = True
        elif self.crs_seen:
            # something already loaded DOES project — keep offering the Globe
            why = None
        self.state.ui_globe_ok = not why
        self.state.ui_globe_why = why or ""

    # ---- the Globe views ------------------------------------------------------------

    def _scenes(self):
        """{view: its scene} of the views drawn (engine/blockscope)."""
        return getattr(self.ctx, "blockscope_scenes", None) or {}

    def scene_of(self, view_id):
        """The scene of the Globe view `view_id`, None for any other view."""
        scene = self._scenes().get(view_id)
        return scene if isinstance(scene, GlobeScene) else None

    def push_state(self, view_id):
        """The Globe card of the view `view_id` (`ui_globe__<view>`): the CRS
        its data is projected with and where it comes from, the data's extent
        and where it lands on the Earth, and what looks wrong with them."""
        scene = self.scene_of(view_id)
        if scene is None:
            return
        crs = self.detect_crs()
        card = {"epsg": scene.epsg or "", "mode": scene.mode,
                "opacity": scene.earth_opacity, "where": "", "from_data": False}
        card.update(self._crs_line(scene, crs))
        # diagnostics a geoscientist can read: the extent as FESPP delivers
        # it (projected CRS) and where that lands — local (un-offset)
        # coordinates or a Z that is not in metres show up immediately
        hints = []
        problem = geo.epsg_problem(scene.epsg) if scene.epsg else None
        if problem:
            hints.append(problem + " — nothing is placed on the Earth until a "
                         "projected code is entered")
        if crs and crs.get("time") and scene.epsg == crs.get("epsg"):
            hints.append("time CRS: the vertical axis is time, not depth")
        self._add_extent(view_id, scene, crs, problem, card, hints)
        self._add_where(view_id, scene, problem, card, hints)
        card["hint"] = " · ".join(hints)
        self.state[f"ui_globe__{view_id}"] = card

    def _crs_line(self, scene, crs):
        """The card's CRS line, and whether its code is the data's: the card
        shows a declared code, and only opens the field when the data carries
        none — a code the file states is not the reader's to guess at."""
        if not scene.epsg:
            return {"crs": ("CRS: unknown — enter the projected EPSG code"
                            + _reason_text(self.any_usable_crs()[3]))}
        from_data = bool(crs) and crs.get("epsg") == scene.epsg
        line = f"CRS: EPSG:{scene.epsg}"
        if from_data and crs.get("title"):
            line += f" — {crs['title']}"
        line += " (from the data)" if from_data else " (typed)"
        return {"from_data": from_data, "crs": line}

    def _add_extent(self, view_id, scene, crs, problem, card, hints):
        """The data's extent put in `card` (its axes, the box in metres and in
        degrees) and what looks wrong with it in `hints`; nothing while the
        scene has no projected bounds."""
        bounds = scene.projected_bounds()
        if bounds is None:
            return
        # What the two horizontal ordinates are CALLED — "Easting" /
        # "Northing" and not "X" / "Y", which are only the reader's
        # guess. The FILE is asked first (RESQML's ProjectedAxisOrder),
        # the EPSG registry second, and X/Y is what is left when neither
        # answers: a wrong name is worse than a vague one, and where the
        # name comes from is said on screen rather than assumed.
        x_name, y_name, named_by = geo.axis_names_of(crs, scene.epsg)
        card["axes"] = f"{x_name} / {y_name} — named by {named_by}" if named_by else ""
        # Z is an ELEVATION here, whatever the file calls it: VTK has no
        # other vertical, so a depth has been negated on the way in.
        card["extent"] = (f"{x_name} {_metres(bounds[0], bounds[1])}\n{y_name} {_metres(bounds[2], bounds[3])}"
                          f"\nElevation {_metres(bounds[4], bounds[5])}")
        # ... and the SAME box read on the globe. X and Y in metres look
        # wrong to anyone expecting a position on the Earth, and they are
        # not: a projected CRS measures the ground in metres from its own
        # origin, which is exactly why it can be mapped. The degrees are
        # the reading the question asks for, so both are shown — and the
        # pair is also the check: metric X/Y that land on the wrong
        # continent name their EPSG as the culprit.
        if scene.epsg and not problem:
            try:
                card["geo_extent"] = _degrees(scene.epsg, bounds)
            except Exception as exc:
                hints.append(f"the corners do not convert to lon/lat ({exc})")
                print(f"[fespp] globe {view_id}: geographic extent:",
                      exc, file=sys.stderr, flush=True)
        if max(abs(bounds[0]), abs(bounds[1])) < 50000 and max(abs(bounds[2]), abs(bounds[3])) < 50000:
            hints.append(f"{x_name}/{y_name} look LOCAL (not projected): the local"
                         " CRS offsets are not applied or are zero")

    def _add_where(self, view_id, scene, problem, card, hints):
        """Where the data lands on the Earth, put in `card`, and what looks
        wrong with it in `hints`; a trace when visible blocks with a usable
        code project to nothing."""
        center = scene.geographic_center()
        if center is not None:
            # The height is not an altitude: it is the height above the
            # WGS84 ELLIPSOID, what the ECEF -> geodetic conversion yields.
            # The difference with a height above sea level is the geoid
            # undulation — some 40 m in the North Sea — so the word matters
            # to whoever reads a depth here.
            card["where"] = (f"data at lat {numfmt.fmt_fixed(center[1], 3)}°,"
                             f" lon {numfmt.fmt_fixed(center[0], 3)}° —"
                             f" {numfmt.fmt_fixed(center[2], 0)} m"
                             " above the WGS84 ellipsoid")
            if abs(center[2]) > 20000:
                hints.append("the height above the ellipsoid exceeds 20 km: "
                             "the vertical is not in meters, or its unit / "
                             "direction is off")
        elif scene.epsg and not problem and scene.visible_selectors():
            # visible blocks, usable code, yet nothing projected: worth a trace
            try:
                information = scene.geo.get_source().GetDataInformation()
                print(f"[fespp] globe {view_id}: no data bounds (points={information.GetNumberOfPoints()}"
                      f" epsg={scene.epsg} visible={len(scene.visible_selectors())})",
                      file=sys.stderr, flush=True)
            except Exception as exc:
                print(f"[fespp] globe {view_id}: no data bounds ({exc!r})", file=sys.stderr, flush=True)

    def refresh_marks(self, view_id):
        """Globe view: one locator + name per markable grid or well head (the
        scene knows selectors, the tree knows kinds and titles — a grid's
        geometry leaf is titled 'SolidColor', its grid folder carries the
        name).

        Marks are built for everything LOADED and merely toggled by the eyes:
        building one costs 4 ParaView proxies, so tying their existence to
        visibility would rebuild them on every click."""
        scene = self.scene_of(view_id)
        if scene is None:
            return
        # minus the isolated: an isolated block is not drawn, so offering it as
        # a mark and a zoom target would fly the camera at nothing
        shown = set(scene.shown_selectors()) - set(scene.isolated)
        labels = {}
        for selector in set(scene.block_state) | shown:
            mark = self._mark_of(selector)
            if mark is not None:
                labels[selector] = mark
        try:
            scene.set_marks(labels, shown)
        except Exception as exc:
            print(f"[fespp] globe marks error ({view_id}): {exc!r}", file=sys.stderr, flush=True)

    def _mark_of(self, selector):
        """(name, a grid's) of the mark of the block `selector`: a well head
        or a grid; None for anything else."""
        tree = self.tree
        node_id = tree.find_node_id(selector)
        kind = tree.find_type(node_id) if node_id is not None else None
        if kind in ("Trajectory", "WellboreTrajectory"):
            # a borehole is a few km long — at Earth scale its marker IS
            # the well head; the name lives on the parent Wellbore
            return self._title_of(tree.find_parent_node_id_with_type(node_id, "Wellbore"), node_id), False
        if kind in ("IjkGrid", "UnstructuredGrid"):
            name_path = selector.split("/_propsfolder_", 1)[0] if "/_propsfolder_" in selector else selector
            return self._title_of(tree.find_node_id(name_path), node_id), True
        return None

    def _title_of(self, holder_id, node_id):
        """The title of the node `holder_id` (None: no such node), else the
        one of `node_id`, else ""."""
        tree = self.tree
        return (tree.find_title(holder_id) if holder_id is not None else None) or tree.find_title(node_id) or ""

    def frame_first(self, view_id):
        """One-shot first-data framing: the whole Earth (locator on the data)
        for a Globe view, the data bounds otherwise, seen from the South when
        they are wells alone (`_wells_only`). Returns True when the
        view was framed on something with an extent (camera.py refuses to
        frame objects whose points all sit at one place): a view it returns
        False for must not count as framed, so the next object with an
        extent frames it."""
        scene = self.scene_of(view_id)
        if scene is not None:
            scene.frame("earth")
            self.push_state(view_id)
            return True
        multi_view = self.multi_view()
        return reset_camera_centered(multi_view.get_pv_view(view_id) if multi_view is not None else None,
                                     look=FROM_THE_SOUTH if self._wells_only(view_id) else None)

    def _wells_only(self, view_id):
        """True when everything the view draws belongs to wells: seen from
        above a borehole is a dot, so a view whose first objects are wells
        looks at them from the side."""
        scene = self._scenes().get(view_id)
        shown = set(scene.shown_selectors()) if scene is not None else set()
        for selector in shown:
            node_id = self.tree.find_node_id(selector)
            if node_id is None:
                return False
            if (self.tree.find_type(node_id) not in WELL_KINDS
                    and self.tree.find_parent_node_id_with_type(node_id, "Wellbore") is None):
                return False
        return bool(shown)

    # ---- what the card and the views call ---------------------------------------------

    def inherit_eyes(self, view_id, ref_view_id):
        """A view split from another with `inherit_eyes` (the Globe) starts
        showing what its reference view shows — 'where are THESE on the
        Earth' — instead of the usual empty eye set, through the eye service
        (app/scene/eyes)."""
        if not per_view_state.is_live(view_id):
            return
        try:
            self.eyes.inherit(view_id, ref_view_id)
        except Exception as exc:
            print(f"[fespp] inherit eyes error ({view_id}): {exc!r}", file=sys.stderr, flush=True)

    def globe_epsg(self, code, view_id):
        """The EPSG code typed in the card: the view's data projected with it
        ("EPSG:" or not; anything but a number is no code)."""
        scene = self.scene_of(view_id)
        if scene is None:
            return
        try:
            epsg = int(str(code).strip().upper().replace("EPSG:", "").strip() or 0)
        except ValueError:
            epsg = 0
        if epsg != scene.epsg:
            scene.set_epsg(epsg)
            if epsg:
                # The data MOVED, so re-fly to the object we were on — not to
                # `mode` alone: a bare "data" mode would re-frame the union of
                # everything visible, putting back through this text field
                # exactly the framing the per-grid zoom exists to replace.
                scene.frame(scene.mode, scene._framed)
            pins = getattr(self.ctx, "time_depth_pins_refresh", None)
            if pins is not None:
                pins(view_id)
        self.push_state(view_id)
        self.scheduler.flush()

    def globe_frame(self, mode, view_id, selector=None):
        """"earth" = the whole planet; anything else = fly onto `selector`.

        There is deliberately no "everything visible" framing: with two
        reservoirs loaded it would aim at the midpoint between them and show
        neither."""
        scene = self.scene_of(view_id)
        if scene is None:
            return
        scene.frame("earth" if mode == "earth" else "block", selector)
        self.push_state(view_id)
        self.scheduler.flush()

    def globe_texture(self, quality):
        """Earth imagery quality — a session preference, not a per-view one:
        two Globe views of the same session showing different sharpness would
        read as a bug."""
        # Every session is its own process and nothing caps how many run, so
        # the finest imagery is granted only if the machine can still spare
        # it — otherwise the OOM killer takes the fattest process, which is
        # somebody else's session.
        granted, note = geo.earth_texture_affordable(quality)
        self.state.ui_globe_texture = granted
        self.state.ui_globe_texture_note = note
        path = geo.earth_texture_path(granted)
        for scene in self._scenes().values():
            if isinstance(scene, GlobeScene):
                scene.set_texture(path)
        self.scheduler.flush()

    def globe_opacity(self, value, view_id):
        """The Earth's opacity in the Globe view `view_id`, applied once the
        slider rests (the state batcher)."""
        self.batcher.schedule(f"globe_opacity_{view_id}", partial(self._earth_opacity, view_id, value))

    def _earth_opacity(self, view_id, value):
        """The Earth of the Globe view `view_id` at the opacity `value`."""
        scene = self.scene_of(view_id)
        if scene is None:
            return
        scene.set_earth_opacity(value)
        self.push_state(view_id)
        self.scheduler.flush()


def _crs_uuids(source):
    """(the reader's assembly tag, the uuids of its CRS objects), read
    through its query channel."""
    tag = repo_query.tag(source)
    return tag, tuple(repo_query.object_uuids(source, "AbstractLocal3dCrs", cache_tag=tag))


def _crs_info(source, uuid, tag):
    """What the CRS object `uuid` says (engine/geo.crs_info_from_fields)."""
    return geo.crs_info_from_fields(repo_query.object_fields(source, uuid, cache_tag=tag))


def _still_held(read_at, source):
    """Whether a kept CRS answer stands: one of the domain asked (`read_at`
    None) for the content it was kept for; one of the other domain, taken
    for want of it, only while the reader holds what it held at `read_at` —
    asked while a file was being read, it was the answer of the files before
    it."""
    try:
        return read_at is None or read_at == repo_query.tag(source)
    except Exception as exc:
        print(f"[fespp] crs: what the reader holds could not be asked ({exc!r})", flush=True)
        return True


def _crs_of_domain(source, tag, uuids, want_time, codeless):
    """(own, fallback) among the CRS objects `uuids`: `own` the first of the
    vertical domain asked (time with `want_time`) carrying a code — with
    `codeless`, else the first of that domain carrying none —, `fallback` the
    first of the other domain carrying a code."""
    # A file can carry BOTH a depth and a time CRS, both answering
    # with the same code. Taking whichever came first would make the
    # answer depend on load order, and a time CRS puts TIME on the
    # vertical axis: the data would be placed on the Earth with a
    # height in milliseconds. Prefer depth; fall back to a time CRS
    # only when there is nothing else, so the card can still warn —
    # unless the time one is asked for.
    fallback = None
    no_code = None      # the first codeless CRS of the domain asked
    for uuid in uuids:
        found = _crs_info(source, uuid, tag)
        if not found:
            continue
        if found.get("epsg") is None:
            if codeless and no_code is None and bool(found.get("time")) == want_time:
                no_code = found
            continue
        if bool(found.get("time")) == want_time:
            return found, fallback
        fallback = fallback or found
    return no_code, fallback


def _first_usable(source, tag, uuids):
    """`Globe.any_usable_crs` over the CRS objects `uuids`: the first whose
    code the projection accepts, else the first carrying a code; the first
    reason fesapi gives for a code it does not know."""
    first, reason = None, ""
    for uuid in uuids:
        info = _crs_info(source, uuid, tag)
        if not info:
            continue
        reason = reason or info.get("reason") or ""
        if info.get("epsg") is None:
            continue
        if first is None:
            first = info
        if not geo.epsg_problem(info.get("epsg")) and not info.get("time"):
            return True, info, len(uuids), reason
    return False, first, len(uuids), reason


def _reason_text(reason):
    """The parenthesis the Globe card adds after 'CRS: unknown': the
    data's own reason, or the fact that it could not be asked."""
    if not reason:
        return ""
    if reason == CRS_NO_CHANNEL:
        return f" ({reason})"
    return f" (the data's CRS says: {reason})"


def _metres(low, high):
    """A span of the card's extent: "to" rather than an arrow, and the unit
    said — a projected CRS is metric, and the hints are written on that very
    assumption ("Z is not in metres"), so the reader must see it."""
    return f"{numfmt.fmt_fixed(low, 0)} to {numfmt.fmt_fixed(high, 0)} m"


def _degrees(epsg, bounds):
    """The horizontal box of `bounds` (projected with `epsg`) read on the
    globe: its corners' longitudes and latitudes."""
    lon, lat = geo.geographic_of(epsg, [bounds[0], bounds[1], bounds[0], bounds[1]],
                                 [bounds[2], bounds[2], bounds[3], bounds[3]])
    return (f"lon {numfmt.fmt_fixed(min(lon), 3)} to "
            f"{numfmt.fmt_fixed(max(lon), 3)}°   "
            f"lat {numfmt.fmt_fixed(min(lat), 3)} to "
            f"{numfmt.fmt_fixed(max(lat), 3)}°")
