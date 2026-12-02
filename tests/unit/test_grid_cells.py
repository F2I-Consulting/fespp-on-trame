"""The cells that have a volume (engine/grid_cells): the properties picked by
kind, a percentage read as a fraction."""
from fesviz.engine import grid_cells
from fesviz.engine import pwls_kinds as pk


def test_a_percentage_is_read_as_a_fraction():
    assert grid_cells.fraction_factor("%") == 0.01 and grid_cells.fraction_factor("v/v") == 1.0


def test_auto_pick_by_kind_then_by_title():
    pk.use_table({"property": [None, ""], "porosity": ["property", ""],
                  "total porosity": ["porosity", ""],
                  "saturation": ["property", ""], "water saturation": ["saturation", ""]})
    try:
        props = [
            {"path": "/a", "title": "PHIT", "kind": "total porosity", "unit": "", "type": "ContinuousProperty"},
            {"path": "/b", "title": "NTG", "kind": "net to gross ratio", "unit": "", "type": "ContinuousProperty"},
            {"path": "/c", "title": "SWAT", "kind": "", "unit": "", "type": "ContinuousProperty"},
            {"path": "/d", "title": "fault_blocks", "kind": "Number", "unit": "", "type": "DiscreteProperty"},
            {"path": "/e", "title": "Facies", "kind": "", "unit": "", "type": "CategoricalProperty"},
        ]
        picks = grid_cells.auto_pick(props)
        assert picks == {"poro": "/a", "ntg": "/b", "sw": "/c", "region": "/d"}
    finally:
        pk.use_table(None)
