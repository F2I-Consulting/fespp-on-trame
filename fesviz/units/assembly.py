"""The assembly the trees are built from: the reader's data assembly as XML,
the payload of every tree widget (widgets/tree builds the browser tree from
it), the families it holds, and the revisions the server-side watchers
follow."""
import os
import sys

from fesviz.engine import tree_families
from fesviz.engine import tree_hidden
from fesviz.units.base import Unit


class Assembly(Unit):
    """The server side of the trees' assembly.

    `core` (app/core/context.Core) gives the shared services: the state,
    the tree, the app's events and the active data source (the reader, or
    the ETP store once connected)."""

    # The XML stays in the synced state (2.6 MB for a 4 600-node dataspace):
    # the trees are built from it in the browser. The server-side watchers
    # (health, the Statistics tree, the assistant's examples) follow the
    # revisions instead: `assembly_rev` at every new assembly, `lazy_rev`
    # when objects a lazy ETP load left on the store were read.
    # `ui_has_data`: something imported (an EPC or an ETP dataspace);
    # `ui_tree_families`: the families (Reservoir, Surface, Well) the
    # assembly holds, what a panel's tree toolbar greys (engine/tree_families).
    owned_keys = {"assembly_xml": "", "assembly_rev": 0, "lazy_rev": 0, "ui_has_data": False,
                  "ui_tree_families": []}

    def __init__(self, core):
        self.active_data_source = core.active_data_source
        super().__init__(core)

    def refresh_xml(self):
        """The trees' assembly read again from the active source: the same
        live assembly that drives the tree. A new assembly is new data: what
        was read from the last one goes (the app event `new_data`)."""
        self.lifecycle.emit("new_data")
        try:
            from paraview.vtk.vtkCommonCore import vtkIndent
            source = self.active_data_source.get_source()
            # The pipeline OUTPUT is the only surface this class shows to
            # Python: FESPP's readers are ClientServer-wrapped, never
            # Python-wrapped, so GetClientSideObject() degrades them to the
            # wrapped base and GetLiveAssembly / GetAssembly are invisible
            # (see engine/repo_query).
            client_side = source.GetClientSideObject()
            assembly = None
            if hasattr(client_side, "GetOutput"):
                output = client_side.GetOutput()
                if hasattr(output, "GetDataAssembly"):
                    assembly = output.GetDataAssembly()
            if assembly is not None:
                try:
                    self.state.ui_has_data = assembly.GetNumberOfChildren(assembly.GetRootNode()) > 0
                except Exception:
                    self.state.ui_has_data = True
                xml = tree_hidden.without_features(
                    assembly.SerializeToXML(vtkIndent()), tree_hidden.seismic_features(source))
                self.publish(xml)
                self.state.assembly_rev = int(getattr(self.state, "assembly_rev", 0) or 0) + 1
                if (os.environ.get("FESPP_DEBUG_ASSEMBLY") or "").strip() == "1":
                    self._dump(xml)
        except Exception as exc:
            print("[fespp] assembly_xml error:", exc, flush=True)

    def _dump(self, xml):
        """Debug aid (FESPP_DEBUG_ASSEMBLY=1): the assembly the trees are
        built from, as XML, overwritten on every refresh. In the process's
        temp directory, never beside the package: an image installs it in
        site-packages."""
        from fesviz.engine.io.temp_dir import temp_dir
        path = os.path.join(temp_dir, "last_assembly.xml")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(xml)
            print(f"[fespp] assembly_xml {len(xml)} chars -> {path}", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"[fespp] assembly_xml not written to {path}: {exc}", file=sys.stderr, flush=True)

    def publish(self, xml):
        """The trees' assembly `xml`, and the families it holds."""
        self.state.assembly_xml = xml
        held = tree_families.present_names(xml)
        if held != (getattr(self.state, "ui_tree_families", None) or []):
            self.state.ui_tree_families = held

    def publish_lazy_read(self, xml=True):
        """Objects a lazy ETP load left on the store were read: their nodes
        now carry kind, unit, range and component count. `lazy_rev` moves
        the watchers that weigh those (health, the Statistics tree, the
        assistant's catalogue) and, with `xml`, the browser tree gets the
        assembly again (its ×N vector tag). Never `assembly_rev`: that one
        means new data and wipes the Statistics reads and the cell geometry
        (`refresh_xml`)."""
        try:
            if xml:
                from paraview.vtk.vtkCommonCore import vtkIndent
                assembly = getattr(self.tree, "_data_assembly", None)
                if assembly is not None:
                    source = self.active_data_source.get_source()
                    self.publish(tree_hidden.without_features(
                        assembly.SerializeToXML(vtkIndent()), tree_hidden.seismic_features(source)))
            self.state.lazy_rev = int(getattr(self.state, "lazy_rev", 0) or 0) + 1
        except Exception as exc:
            print("[fespp] lazy read: tree publish error:", exc, flush=True)
