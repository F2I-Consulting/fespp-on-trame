"""The kind of a property as the session knows it (the PO, 12/11): set in
the T→D view for the velocity a model reads (its row Velocity: Kind, Value
at), kept for the session by the property's uuid, the file's own kind
otherwise (engine/property_types). Whoever reads a kind follows a change
(`ctx.property_kind_listeners`: the T→D model reads its velocity again).
The tree's right-click "Type…" was taken out the same evening (the PO).

State:   ``property_kinds`` {uuid: kind}, the kinds set in the session;
         ``property_positions`` {uuid: "top" | "centre" | "bottom"}, where in
         its cell a velocity's value stands."""
from fesviz.engine import property_types, pwls_kinds
from fesviz.units.base import Unit


class PropertyTypes(Unit):
    """The server side of a property's kind and of where its value stands
    in its cell, as the T→D view's card sets them (units/time_depth, through
    `ctx.property_type_set` and `ctx.property_position_set`) and as every
    reader of a kind asks them (`ctx.property_kind_of`,
    `ctx.property_position_of`).

    `core` (app/core/context.Core) gives the shared services: the state,
    `ctx` and the tree. It takes nothing else."""

    def __init__(self, core):
        # the session's own, saved with it (app/session_host): no widget shows them
        for name in ("property_kinds", "property_positions"):
            if getattr(core.state, name, None) is None:
                core.state[name] = {}
        super().__init__(core)
        self.ctx.property_kind_of = self.kind_of
        self.ctx.property_position_of = self.position_of
        self.ctx.property_type_set = self.set_kind
        self.ctx.property_position_set = self.set_position
        self.ctx.property_kind_listeners = list(getattr(self.ctx, "property_kind_listeners", None) or [])

    def kind_of(self, node):
        """The kind of the property `node`: the one set in the session, else
        the file's."""
        return property_types.kind_of(self.tree, node, self.state.property_kinds)

    def position_of(self, node):
        """Where in its cell the value of the property `node` stands."""
        return property_types.position_of(self.tree, node, self.state.property_positions)

    def set_kind(self, path, kind):
        """The property at `path` is of `kind` in this session ("" or an
        unknown kind: the file's again)."""
        node_id, uuid = self._node_and_uuid(path)
        if not uuid:
            return
        kinds = dict(self.state.property_kinds or {})
        kind = kind.strip().lower()
        if kind and pwls_kinds.known(kind) and kind != property_types.file_kind(self.tree, node_id).lower():
            kinds[uuid] = kind
        else:
            kinds.pop(uuid, None)
        if kinds == dict(self.state.property_kinds or {}):
            return
        self.state.property_kinds = kinds
        print(f"[fespp] journal property type: {self.tree.find_title(node_id)} is "
              f"{kinds.get(uuid) or 'of the file’s kind'}", flush=True)
        self._tell_listeners(path)

    def set_position(self, path, at):
        """Where in its cell the value of the property at `path` stands."""
        node_id, uuid = self._node_and_uuid(path)
        if not uuid or at not in property_types.POSITIONS:
            return
        positions = dict(self.state.property_positions or {})
        if at == property_types.DEFAULT_POSITION:
            positions.pop(uuid, None)
        else:
            positions[uuid] = at
        if positions == dict(self.state.property_positions or {}):
            return
        self.state.property_positions = positions
        print(f"[fespp] journal property type: {self.tree.find_title(node_id)} stands at the {at} of its cells",
              flush=True)
        self._tell_listeners(path)

    def _node_and_uuid(self, path):
        """(node id, uuid) of the property at `path`; the uuid "" when the
        tree does not hold it."""
        node_id = self.tree.find_node_id(path) if self.tree is not None else None
        uuid = property_types.uuid_of(self.tree, node_id) if node_id is not None else ""
        return node_id, uuid

    def _tell_listeners(self, path):
        """Whoever reads a kind reads the property at `path` again."""
        for hook in list(getattr(self.ctx, "property_kind_listeners", None) or ()):
            hook(path)
