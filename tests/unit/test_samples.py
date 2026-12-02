"""engine/io/samples: the public samples the Import data dialog offers, asked for by id, each an EPC and its HDF5
from where the OSDU community publishes them."""
from fespp_on_trame.engine.io import samples


def test_each_sample_is_an_epc_and_its_h5_from_the_osdu_community():
    for s in samples.CATALOGUE:
        assert len(s["files"]) == 2, s["id"]
        assert s["files"][0].endswith(".epc") and s["files"][1].endswith(".h5"), s["id"]
        for url in s["files"] + (s["source"],):
            assert url.startswith("https://community.opengroup.org/osdu/"), url
        assert s["size_mb"] > 0 and s["title"]


def test_the_ids_are_unique_and_found_and_nothing_else_is():
    ids = [s["id"] for s in samples.CATALOGUE]
    assert len(set(ids)) == len(ids)
    assert samples.find("volve_faults")["title"] == "Volve, faults"
    for other in ("", "https://evil.example/x.epc", "../volve_faults", None):
        assert samples.find(other) is None


def test_the_dialog_gets_no_file_address():
    for row in samples.listed():
        assert set(row) == {"id", "title", "size_mb", "licence", "source", "epc"}
    assert samples.listed()[0]["epc"] == "drogon201.epc"


def test_a_file_is_written_under_its_address_s_last_name():
    assert samples.file_name("https://x.example/a/b/Volve_Demo_Faults_Depth.h5?inline=false") == "Volve_Demo_Faults_Depth.h5"
