"""What is drawn over the wells of a 3D view besides the filters' blocks
(units/log_tracks): plain functions of the objects they are given.

The flag at the head of each well (engine/wellhead) shows a pictogram
instead of the letter A: a glyph of the font `assets/wellhead.ttf` (U+E000 a
pumpjack, U+E001 a platform at sea), fixed on screen as the letter was. A
RESQML document does not say whether a well is on land or at sea: the
platform is drawn, a product decision. It faces the screen and gets smaller
by steps as the view draws its well smaller (PICTOGRAM_STEPS), checked with
the camera as the sections are.

A marker's NAME is written beside it on demand ("Show name" / "Hide name" on a
marker, "Show names" / "Hide names" on a marker set, in the right-click menus
of the trees and of the 3D view; ``ui_marker_labels``, the markers named, for
the session), facing the screen, in the marker's colour; so are the labels
of the graphs' scales, in the rails' grey. The samples highlighted on the
graphs and tubes are drawn apart, each kind in its colour, and a property
whose logs are all drawn as curves has no colour bar."""
import os

import numpy as np
from paraview import simple as pvsimple

from fesviz.units.log_tracks import looks
from fesviz.units.log_tracks.graphs import SCALE_VALUE

#: the font of the wellhead's pictograms, its two glyphs and the size they are drawn at
WELLHEAD_FONT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "assets", "wellhead.ttf")
PUMPJACK, PLATFORM = "", ""
PICTOGRAM_SIZE = 20
#: the pictogram's sizes as the view draws its well smaller: (the well's size on screen in pixels — the diagonal
#: of its trajectory's box — from which a size holds, that size), largest first
PICTOGRAM_STEPS = ((250.0, PICTOGRAM_SIZE), (80.0, 13), (0.0, 8))
#: the labels of a graph's scale: their font size and how far they stand from their point on screen
SCALE_FONT, SCALE_BESIDE = 13, (6, 2)
#: a marker's name as written at rest: its font size, and how far it stands from the marker on screen
MARKER_NAME_FONT, MARKER_NAME_BESIDE = 18, (12, 4)


# ---- texts facing the screen ----------------------------------------------------------

def new_text(name, pv_view, text=None):
    """(source, representation) of a text written in the view `pv_view`,
    facing the screen, left-justified on its point; its `text` set before it
    is shown, when given."""
    from fesviz.engine.sources import leaf_rep
    source = pvsimple.Text(registrationName=name)
    if text is not None:
        source.Text = text
    rep = leaf_rep.show_composite(source, pv_view)
    rep.TextPropMode = "Billboard 3D Text"
    rep.Justification = "Left"
    return source, rep


def scale_texts(parts, selectors, unit_of):
    """{(selector, point): (its label, where it stands)} of the points of
    the scales of the graphs of `selectors` (`parts`: what the graphs'
    filter made of them; `unit_of(selector)`: the log's unit)."""
    wanted = {}
    for selector in selectors:
        dataset = (parts.get(selector) or {}).get("scale")
        said = dataset.GetPointData().GetArray(SCALE_VALUE) if dataset is not None else None
        if said is None:
            continue
        unit = unit_of(selector)
        for point in range(dataset.GetNumberOfPoints()):
            wanted[(selector, point)] = (looks.scale_text(float(said.GetValue(point)), unit),
                                         dataset.GetPoint(point))
    return wanted


def settle_scale_labels(labels, wanted, view_id, pv_view, z_scale, ratio):
    """The labels of the view's scales (`labels`: {(selector, point): (text
    source, its representation, its position unscaled, its text)}) made what
    `wanted` ({key: (text, position)}) says, facing the screen in the rails'
    grey, `z_scale` times as high, their size on screen in a frame of
    `ratio` of the resolution; the others released."""
    for key in [key for key in labels if key not in wanted]:
        source, _rep, _at, _text = labels.pop(key)
        pvsimple.Delete(source)
    for key, (text, at) in wanted.items():
        if key not in labels:
            source, rep = new_text(f"fesppLogScale_{view_id}_{len(labels)}_{key[1]}", pv_view)
            rep.Color = list(looks.RAIL_COLOUR)
            labels[key] = (source, rep, None, None)
        source, rep, _at, said_text = labels[key]
        if said_text != text:
            source.Text = text
        rep.BillboardPosition = [at[0], at[1], at[2] * z_scale]
        rep.FontSize = max(1, int(round(SCALE_FONT * ratio)))
        rep.DisplayOffset = [int(round(offset * ratio)) for offset in SCALE_BESIDE]
        rep.Visibility = 1
        labels[key] = (source, rep, at, text)


def scale_labels_gone(labels, view_id):
    """The labels of a view's scales (`labels`, as settle_scale_labels keeps
    them) released."""
    for source, _rep, _at, _text in labels.values():
        try:
            pvsimple.Delete(source)
        except Exception as exc:
            print(f"[fespp] log tracks ({view_id}): a scale label not released ({exc})", flush=True)


def names_where(named, markers, index):
    """{marker path: where its name is written} of the markers `named` whose
    row, or its set's, is among the rows the view draws (`markers`): the
    middle of its first block (`index`, engine/blockscope/assembly_index)."""
    drawn = set(markers)
    wanted = {}
    for path in named:
        if index is None or not any(path == row or path.startswith(row.rstrip("/") + "/") for row in drawn):
            continue
        boxes = [dataset.GetBounds() for dataset, _flat in index.datasets(path)]
        if boxes:
            box = boxes[0]
            wanted[path] = [(box[0] + box[1]) / 2.0, (box[2] + box[3]) / 2.0, (box[4] + box[5]) / 2.0]
    return wanted


def settle_name_labels(labels, wanted, view_id, pv_view, z_scale, colours, title_of):
    """The markers' names (`labels`: {path: (text source, its
    representation, its position unscaled)}) written where `wanted` says
    ({path: position}), `z_scale` times as high, facing the screen, each in
    its colour (`colours`, {name: "#rrggbb"}; `title_of(path)`: its name);
    the others released."""
    for path in [path for path in labels if path not in wanted]:
        source, _rep, _at = labels.pop(path)
        pvsimple.Delete(source)
    for path, at in wanted.items():
        if path not in labels:
            source, rep = new_text(f"fesppMarkerName_{view_id}_{len(labels)}", pv_view, title_of(path))
            rep.FontSize = MARKER_NAME_FONT
            rep.DisplayOffset = list(MARKER_NAME_BESIDE)
            labels[path] = (source, rep, at)
        source, rep, _at = labels[path]
        rep.BillboardPosition = [at[0], at[1], at[2] * z_scale]
        rep.Color = looks.rgb(colours.get(title_of(path)) or "#ffffff")
        rep.Visibility = 1


def name_labels_gone(labels):
    """The markers' names of a view (`labels`, as settle_name_labels keeps
    them) released."""
    for source, _rep, _at in labels.values():
        pvsimple.Delete(source)


def texts_sized(reps, size, beside, ratio):
    """The texts `reps` drawn `size` points large and `beside` pixels off
    their point, on screen, in a frame of `ratio` of the screen's
    resolution."""
    font = max(1, int(round(size * ratio)))
    for rep in reps:
        if int(rep.FontSize) != font:
            rep.FontSize = font
            rep.DisplayOffset = [int(round(offset * ratio)) for offset in beside]


def heads_sized(heads, index, path_of, pv_view, ratio, z_scale):
    """Each wellhead of `heads` drawn the size its step gives: how large the
    view `pv_view` draws its well, the diagonal of its trajectory's box (its
    blocks: `index`; its path: `path_of(node id)`) on screen at rest
    (PICTOGRAM_STEPS), `z_scale` times as tall, in a frame of `ratio` of the
    screen's resolution."""
    camera = pv_view.GetActiveCamera()
    height = max(1, int(round(pv_view.ViewSize[1] / ratio)))
    eye, sight = np.asarray(camera.GetPosition(), float), np.asarray(camera.GetDirectionOfProjection(), float)
    for head in heads:
        at, path = head.node_position, path_of(head.node_id)
        if at is None or not path:
            continue
        boxes = [dataset.GetBounds() for dataset, _flat in index.datasets(path)]
        if not boxes:
            continue
        pixel = looks.pixel_at(camera, eye, sight, np.array([at[0], at[1], at[2] * z_scale]), height)
        seen = looks.box_diagonal(boxes, z_scale) / max(pixel, 1e-12)
        head.set_size(next(size for floor, size in PICTOGRAM_STEPS if seen >= floor), ratio)


# ---- the samples highlighted, the colour bars -------------------------------------------

def settle_marks(marks, key, data, counted, name, pv_view, colour):
    """The highlighted samples `data` ({"lines", "rings"}: `counted`) drawn
    by the source kept in `marks[key]` — made, named `name`, in `colour`,
    once there is a sample to draw —, hidden when there is none."""
    points = data.GetPoints()
    mine = marks.get(key)
    if mine is None and points.GetNumberOfPoints():
        mine = marks[key] = (*new_marks(name, data, pv_view, colour), counted)
    if mine is None:
        return
    source, rep, _was = mine
    source.GetClientSideObject().SetOutput(data)
    source.SMProxy.MarkModified(source.SMProxy)
    source.UpdatePipeline()
    marks[key] = (source, rep, counted)
    rep.Visibility = 1 if points.GetNumberOfPoints() else 0


def new_marks(name, data, pv_view, colour):
    """(source, representation) drawing the highlighted samples `data` in
    `colour`, flat: lines and dots."""
    from fesviz.engine.sources import leaf_rep
    source = pvsimple.TrivialProducer(registrationName=name)
    # its geometry first: no representation is made for a producer of nothing
    source.GetClientSideObject().SetOutput(data)
    source.UpdatePipeline()
    rep = leaf_rep.show_composite(source, pv_view)
    rep.Representation = "Surface"
    rep.AmbientColor = rep.DiffuseColor = list(colour)
    rep.Ambient, rep.Diffuse = 1.0, 0.0
    rep.LineWidth, rep.PointSize = 3.0, 9.0
    if rep.GetProperty("RenderPointsAsSpheres") is not None:
        rep.RenderPointsAsSpheres = 1
    return source, rep


def marks_gone(marks, view_id, kinds):
    """The view's highlighted samples of `kinds` (their sources, kept in
    `marks` under (view, kind)) released."""
    for kind in kinds:
        mine = marks.pop((view_id, kind), None)
        if mine is not None:
            try:
                pvsimple.Delete(mine[0])
            except Exception as exc:
                print(f"[fespp] log tracks ({view_id}): a highlight not released ({exc})", flush=True)


def bars_for_curves(scene, curves, valued, switched_off):
    """The colour bar of a property whose logs the view shows are all curves
    (in `curves`, not in `valued`) goes: their colours are their names'. It
    comes back when one of them is drawn by value again; a bar switched off
    by hand stays (`switched_off`: the arrays whose bar was switched off
    here)."""
    for array in curves - valued:
        if array not in switched_off and scene.bar_visible(array):
            scene.set_bar_visible(array, False)
            switched_off.add(array)
    for array in [array for array in switched_off if array not in curves - valued]:
        scene.set_bar_visible(array, True)
        switched_off.discard(array)
    # the view's one bar moves to a property still drawn by value
    if switched_off and valued and (scene.bar_target or "") not in valued:
        scene.set_bar_target(sorted(valued)[0])
