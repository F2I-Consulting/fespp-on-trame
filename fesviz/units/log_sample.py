"""The well log's "From grid" curves: a grid property sampled along a
trajectory (engine/trajectory_sampling), drawn dashed beside the measured
logs, added to the log view through `ctx.welllog_curve_providers`."""
from fesviz.engine import data_facts
from fesviz.engine import stats_dispatch
from fesviz.engine import welllog_dispatch
from fesviz.units.base import Unit


class LogSample(Unit):
    """The server side of the Well log view's "From grid" editor (in the
    widget `fesviz_welllog`, mounted by app/views/welllog_panel) and of the
    curves it asks for.

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx`, the tree and the sources. The rest is named:

    - `refresh_welllog()`: every log view's payload made again (units/welllog).
    """

    watches = (("ui_welllog_synth", "_on_requests"),
               ("ui_welllog_wells ui_loaded_array_paths", "_on_synth_choices"))
    # what the "From grid" editor offers: the wellbores in the log view and
    # the loaded properties of a grid
    owned_keys = {"welllog_synth_choices": {}}

    def __init__(self, core, *, refresh_welllog):
        self.source_registry = core.source_registry
        self.refresh_welllog = refresh_welllog
        super().__init__(core)
        self.ctx.welllog_curve_providers = list(getattr(self.ctx, "welllog_curve_providers", None) or []) + [
            self._curves]

    def _curves(self):
        """The curves the session's requests (`ui_welllog_synth`) ask for;
        none while the sampling is not offered, so a session's requests draw
        nothing the panel could not take back out."""
        from fesviz.app.core import previews
        requests = (getattr(self.state, "ui_welllog_synth", None) or []
                    if previews.offered("log_sample") else [])
        from fesviz.engine import trajectory_sampling
        return trajectory_sampling.curves_for(self.state, self.tree, self.source_registry, requests)

    def _on_requests(self, **_changes):
        """The requests moved: the log views draw them."""
        self.refresh_welllog()

    def _on_synth_choices(self, **_changes):
        """What the panel's "from grid" editor can offer: the wellbores in
        the panel, and the loaded properties that live on a grid — a channel
        cannot be sampled along a trajectory, it IS one."""
        wells = []
        for path in list(getattr(self.state, "ui_welllog_wells", None) or []):
            node_id = self.tree.find_node_id(path)
            wells.append({"title": (self.tree.find_title(node_id) if node_id is not None else None) or path,
                          "value": path})
        props = []
        for path in list(getattr(self.state, "ui_loaded_array_paths", None) or []):
            if not data_facts.on_grid(self.tree, path):
                continue
            node_id = self.tree.find_node_id(path)
            props.append({
                "title": stats_dispatch._title_and_kind(self.tree, path)[0] or path,
                "value": path,
                "unit": welllog_dispatch._attr(self.tree, node_id, "uom"),
                "kind": welllog_dispatch._attr(self.tree, node_id, "propertyKind"),
            })
        self.state.welllog_synth_choices = {"wells": wells, "props": props}
