"""The facts of the loaded data that gate the top bar's panels
(engine/data_facts), published as ``ui_data_facts`` at every load.

The tree gives the properties, the wellbores, the logs and the grid
properties; the reader's query channel the stratigraphic column ranks (the
Stratigraphy panel's own source, engine/repo_query). A fact the app could
not learn is left out: no button is greyed on a fact it does not have."""
from fesviz.engine import data_facts, repo_query
from fesviz.units.base import Unit


class DataFacts(Unit):
    """The server side of the top bar's gates (app/views/top_gates: a panel's
    button greyed, its tooltip saying why, when the loaded data holds
    nothing it can read).

    `core` (app/core/context.Core) gives the shared services: the state,
    the tree and the sources. It takes nothing else."""

    watches = (("assembly_xml", "_publish_data_facts"),)
    # what the loaded data holds, for the top bar's gates
    owned_keys = {"ui_data_facts": {}}

    def __init__(self, core):
        self.active_data_source = core.active_data_source
        super().__init__(core)

    def _publish_data_facts(self, **_changes):
        """The facts of the data the assembly now holds."""
        facts = data_facts.facts(self.tree)
        try:
            source = self.active_data_source.get_source()
            facts["strati"] = len(repo_query.object_uuids(
                source, repo_query.TYPE_STRATI_RANK, cache_tag=repo_query.tag(source)))
        except repo_query.ChannelMissing:
            # an older plugin: the fact is left out, the button not greyed
            print("[fespp] data facts: no query channel, stratigraphy unknown", flush=True)
        except Exception as exc:
            print("[fespp] data facts: stratigraphic ranks unread:", exc, flush=True)
        self.state.ui_data_facts = facts
