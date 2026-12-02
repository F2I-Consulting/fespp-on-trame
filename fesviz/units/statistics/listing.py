"""What the docked tree of the Statistics view lists, read off what it is
given: every property and part the file holds, the formulas, the folders of
the 3D views' extracts and their rows, each named with its view."""
from fesviz.engine import compare_tree
from fesviz.engine import node_facts
from fesviz.engine import stats_supports


def not_hidden(paths, hidden):
    """`paths` less those under `hidden`: the rows of a velocity model the
    session generated, which no tree lists, read or not (`ui_model_tree_rows`)."""
    return [path for path in paths if not node_facts.is_under(path, hidden)]


def listed_paths(tree, loaded, recipes, hidden):
    """What the docked tree LISTS: every property the file holds — the
    assembly names its kind, its rep and its title without a value being
    read — plus the derived recipes, which live in the store and not in
    the assembly: the active ones, among what the session holds (`loaded`),
    and `recipes`, those the selection holds whatever became of their grid.
    Listing is free; reading is what needs a load. Nothing under `hidden`."""
    listed = not_hidden(compare_tree.assembly_property_paths(tree), hidden)
    seen = set(listed)
    for path in [*not_hidden(loaded, hidden), *recipes]:
        if path not in seen:
            listed.append(path)
            seen.add(path)
    return listed


def listed_parts(tree, hidden):
    """The parts of a grid it lists: the file's, read or not, nothing under
    `hidden`, and the 3D views' extracts."""
    return not_hidden(stats_supports.assembly_parts(tree), hidden) + stats_supports.session_extracts()


def extract_folders(tree):
    """The folders of the tree the rows of the 3D views' extracts hang under."""
    return {compare_tree.extract_folder(tree, path) for path in stats_supports.session_extracts()}


def extract_rows(state, tree, views, parts):
    """The docked tree's rows of the extracts of every 3D view
    (`ui_session_rows__<view>`), each named with its view (`views`: the
    multi-view, or None), its eye open when it is among `parts`; and the
    paths of those extracts."""
    rows, seen = [], set()
    for panel in (getattr(state, "fespp_render_panels", None) or []):
        view_id = panel.get("id") if isinstance(panel, dict) else None
        if not view_id:
            continue
        view_title = (views.title_of(view_id) if views is not None else "") or view_id
        for row in (getattr(state, f"ui_session_rows__{view_id}", None) or []):
            path = row.get("path")
            if row.get("kind") != "extract" or not path or path in seen:
                continue
            seen.add(path)
            rows.append(dict(row, parent=compare_tree.extract_folder(tree, path),
                             title=f"{row.get('title') or path} — {view_title}",
                             visible=path in parts, removable=False,
                             eye_titles=["Add this extract's rows under the properties of its grid",
                                         "Take this extract's rows out"]))
    return rows, seen


def part_rows_stale(tree, rows):
    """Whether a row of an extract among `rows` (`ui_compare_rows`) says
    another name than the extract's own (it was renamed since the rows were
    read)."""
    for row in rows.values():
        part = row.get("support") or ""
        if (stats_supports.is_extract(part)
                and row.get("support_label") != stats_supports.part_label(tree, part)):
            return True
    return False
