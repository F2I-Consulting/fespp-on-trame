"""An EPC file loaded from the Import data door: read by the EPC collector,
the tree read again from the reader, and what went wrong said on the red
snackbar."""
import os
import re
import zipfile

from fesviz.engine import etp
from fesviz.engine.vtk_log import capture_vtk_messages
from fesviz.units.base import Unit

#: a part of an EPC holding an IJK grid, its uuid in the name
GRID_PART = re.compile(r"IjkGridRepresentation_([0-9a-fA-F-]{36})\.xml$")


class EpcLoad(Unit):
    """The server side of an EPC loaded from the Import data door (the
    widget `fesviz_upload`: its files and samples reach `load_epc_file`
    through engine/io/upload_endpoint; a session restored, a file named at
    the start and a velocity model written call it too) and of the red
    snackbar of the load errors (fesviz/__main__).

    `core` (app/core/context.Core) gives the shared services: the state,
    the controller, the tree, the EPC collector, the ETP connector and the
    sources. The rest is named:

    - `publish_globe_offer()`: whether the top bar offers the Globe, said again (units/globe);
    - `refresh_assembly_xml()`: the trees' assembly read again from the reader (units/assembly).
    """

    # what the collector calls once a file is read, and the door
    controllers = ("update_data_information", "load_epc_file")
    watches = (("load_error", "_on_load_error"),)
    # the red snackbar: what went wrong, and whether it is open
    owned_keys = {"load_error": "", "load_error_visible": False}

    def __init__(self, core, *, publish_globe_offer, refresh_assembly_xml):
        self.collector = core.collector
        self.etp_connector = core.etp_connector
        self.active_data_source = core.active_data_source
        self.publish_globe_offer = publish_globe_offer
        self.refresh_assembly_xml = refresh_assembly_xml
        super().__init__(core)

    def update_data_information(self):
        """The tree read again from the reader: called by Collector.add_file
        once the EPC is read, and by a dataspace loaded."""
        with capture_vtk_messages(self.state):
            etp.update_data_information(self.etp_connector, self.collector, self.tree, self.active_data_source)
            self.refresh_assembly_xml()
            self.publish_globe_offer()
            # the stratigraphic column is read through the reader (fesapi); it
            # is stale now, and rebuilt only when a view draws it (under ETP
            # its objects stay on the store until then)
            self.controller.stratigraphy_on_demand()

    def _lattice_grid_held(self, epc_file_path):
        """The file holds a lattice grid the tree holds already (a velocity
        model saved, then imported again). The reader dies on that one, where
        any other object read twice just adds nothing."""
        try:
            with zipfile.ZipFile(epc_file_path) as archive:
                for part in archive.namelist():
                    grid = GRID_PART.search(part)
                    if (grid and self.tree.find_node_id_by_uuid(grid.group(1)) is not None
                            and b"Point3dLatticeArray" in archive.read(part)):
                        return True
        except (OSError, zipfile.BadZipFile) as exc:
            print(f"[fespp] load_epc_file: its parts not listed ({exc})", flush=True)
        return False

    def load_epc_file(self, epc_file_path):
        """Read the EPC at `epc_file_path`: {name, failure, note}, what the
        import endpoint says of it."""
        # No list of loaded paths is kept: nothing re-reads the files.
        # Everything RESQML comes from the reader's repository through the
        # query channel, which answers the same over a local EPC and over
        # ETP, where there is no file to list at all.
        name = os.path.basename(epc_file_path)
        report = {"name": name, "failure": "", "note": ""}
        if self._lattice_grid_held(epc_file_path):
            print(f"[fespp] journal load: {name} holds a lattice grid already read, not read again", flush=True)
            return report
        try:
            with capture_vtk_messages(self.state) as read_messages:
                self.state.file_loaded = self.collector.add_file(epc_file_path)
        except Exception as exc:
            print("[fespp] load_epc_file error:", exc, flush=True)
            report["failure"] = f"Failed to read {name}: {exc}"
            self.state.load_error = report["failure"]
            return report
        self._report_read(report, name, read_messages)
        return report

    def _report_read(self, report, name, read_messages):
        """What the reader said of the file `name`, put in `report`: a
        failure (said in red too), or the note of the objects it skipped."""
        # The reader LOGS what went wrong rather than raising it, and at
        # the same level for two different things: the WHOLE file refused
        # (not an EPC, a part fesapi cannot deserialize) and ONE object it
        # could not map, skipped so the rest still loads. Only the first is
        # a failure and goes red; the skips are counted on the amber note
        # the import endpoint composes, with Data health as the next step.
        from fesviz.engine.io import read_report
        from fesviz.engine.io.temp_dir import temp_dir
        failure = read_report.file_failure(read_messages, name, temp_dir)
        if not failure and not self.state.file_loaded:
            # the collector raised (and wrote the reason itself)
            failure = self.state.load_error or f"Failed to read {name}."
        if failure:
            report["failure"] = failure
            self.state.load_error = failure
        else:
            report["note"] = read_report.read_note(name, *read_report.skipped_objects(read_messages))

    def _on_load_error(self, load_error=None, **_):
        """The engine writes only the text (collector/vtk_log/upload); pulse
        the visibility so repeated identical errors re-open the snackbar."""
        if load_error:
            self.state.load_error_visible = False
            self.state.load_error_visible = True
