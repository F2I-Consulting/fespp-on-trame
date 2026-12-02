"""The quantity class of a side (engine/pwls_kinds): the uninformative classes
read as unknown, every spelling of a ratio of like quantities reads the same."""
from fesviz.engine import pwls_kinds as pk


def test_a_ratio_of_like_quantities_is_one_class():
    # PWLS spells the same thing two ways: a porosity is "volume per
    # volume", a water saturation "dimensionless"
    assert pk.norm_class("volume per volume") == "fraction"
    assert pk.norm_class("dimensionless") == "fraction"
    # the root class carries no information: a large share of the kinds
    # inherit "unitless"
    assert pk.norm_class("unitless") == "" and pk.norm_class("") == ""


def test_the_shipped_hierarchy_has_no_conflicting_ancestor_class():
    """A kind and any of its ancestors normalise to the same quantity class.

    A guard on the class must never break a pairing the hierarchy already allows.
    Run on the SHIPPED table, every kind, not on a fixture."""
    pk.use_table(None)
    table = pk._load()
    assert len(table) > 3000
    conflicts = []
    for title in table:
        own = pk.norm_class(pk.quantity_class(title))
        for parent in pk.ancestors(title)[1:]:
            up = pk.norm_class(pk.quantity_class(parent))
            if own and up and own != up:
                conflicts.append((title, parent))
    assert conflicts == []
