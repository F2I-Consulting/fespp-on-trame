"""engine/node_facts.unit_roots: where a Values column's unit is looked for — under a frame (its logs), in the
properties folder its grid shares with them."""
from fespp_on_trame.engine.node_facts import unit_roots

GRID = "/data/_gridfolder_2c6de928-7e08-4601-b979-34048bd68c02/_propsfolder_2c6de928-7e08-4601-b979-34048bd68c02"


def test_a_grid_is_looked_for_in_its_properties_folder():
    assert unit_roots(GRID + "/_2c6de928-7e08-4601-b979-34048bd68c02") == [GRID]


def test_a_frame_is_looked_for_under_itself():
    frame = "/data/_wellfolder/_logsfolder_x/_a1b2"
    assert unit_roots(frame) == [frame]


def test_no_path_no_root():
    assert unit_roots("") == []
