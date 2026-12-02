"""The public sample data the Import data dialog offers: what the OSDU
community publishes as open data, fetched from where it is published when a
reader asks for it, never shipped with the application (its licence is its
publisher's). A sample is asked for by its id, never by an address the page
sends. RESQML 2.0.1 only: fesapi does not read 2.2.
"""
from urllib.parse import urlparse

_RESERVOIR = "https://community.opengroup.org/osdu/platform/domain-data-mgmt-services/reservoir/"
_HOME_DATA = _RESERVOIR + "home/-/raw/main/data/drogon/"
_ETP_DATA = _RESERVOIR + "open-etp-server/-/raw/main/data/"
_HOME_SOURCE = _RESERVOIR + "home/-/tree/main/data/drogon"
_ETP_SOURCE = _RESERVOIR + "open-etp-server/-/tree/main/data"

#: the samples, in the order the dialog lists them: id, title, size (MB, the files together), files (the EPC
#: first), where they are published, licence ("" when the publisher names none)
CATALOGUE = (
    {"id": "drogon201", "title": "Drogon, RESQML 2.0.1", "size_mb": 21,
     "files": (_HOME_DATA + "drogon201.epc", _HOME_DATA + "drogon.h5"), "source": _HOME_SOURCE, "licence": ""},
    {"id": "demo_drogon", "title": "Demo Drogon", "size_mb": 44,
     "files": (_ETP_DATA + "Demo_Drogon.epc", _ETP_DATA + "Demo_Drogon.h5"),
     "source": _ETP_SOURCE, "licence": "Apache 2.0"},
    {"id": "volve_grid", "title": "Volve, reservoir grid (930,000 cells)", "size_mb": 591,
     "files": (_ETP_DATA + "Volve_Demo_Reservoir_Grid_Depth.epc", _ETP_DATA + "Volve_Demo_Reservoir_Grid_Depth.h5"),
     "source": _ETP_SOURCE, "licence": "Apache 2.0"},
    {"id": "volve_wells", "title": "Volve, wells", "size_mb": 19,
     "files": (_ETP_DATA + "Volve_Demo_Wells_Depth.epc", _ETP_DATA + "Volve_Demo_Wells_Depth.h5"),
     "source": _ETP_SOURCE, "licence": "Apache 2.0"},
    {"id": "volve_faults", "title": "Volve, faults", "size_mb": 3,
     "files": (_ETP_DATA + "Volve_Demo_Faults_Depth.epc", _ETP_DATA + "Volve_Demo_Faults_Depth.h5"),
     "source": _ETP_SOURCE, "licence": "Apache 2.0"},
    {"id": "volve_horizons", "title": "Volve, horizons", "size_mb": 5,
     "files": (_ETP_DATA + "Volve_Demo_Horizons_Depth.epc", _ETP_DATA + "Volve_Demo_Horizons_Depth.h5"),
     "source": _ETP_SOURCE, "licence": "Apache 2.0"},
)


def listed():
    """The catalogue as the dialog shows it: id, title, size, licence, source, and the name of its EPC (what the
    session lists once it is read) — no file address."""
    return [{"id": s["id"], "title": s["title"], "size_mb": s["size_mb"], "licence": s["licence"],
             "source": s["source"], "epc": file_name(s["files"][0])} for s in CATALOGUE]


def find(sample_id):
    """The sample of that id, None for any other text."""
    return next((s for s in CATALOGUE if s["id"] == sample_id), None)


def file_name(url):
    """The name a file of a sample is written under: the last part of its address's path."""
    return urlparse(url).path.rsplit("/", 1)[-1]
