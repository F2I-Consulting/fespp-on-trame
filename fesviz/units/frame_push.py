"""The frames the views push: one per view panel, through the multi-view's
registry of html views (app/views/view_manager). Never one
`controller.view_update` per panel (the single-view trap)."""
from fesviz.units.base import Unit


class FramePush(Unit):
    """The server side of every view's image delivery (the html views of
    the multi-view, app/views/view_manager).

    `core` (app/core/context.Core) gives the shared services: the
    controller and the multi-view."""

    controllers = ("view_update_for", "view_update_all")

    def __init__(self, core):
        super().__init__(core)
        # engine code calls controller.view_update() generically: every view pushes
        self.controller.view_update = self.view_update_all

    def view_update_for(self, panel_id):
        """A frame of the view `panel_id` pushed."""
        multi_view = self.multi_view()
        html_view = multi_view.get_html_view(panel_id) if multi_view is not None else None
        if html_view is not None:
            try:
                html_view.update()
            except Exception:
                pass

    def view_update_all(self, *_args, **_kwargs):
        """A frame of every view pushed."""
        multi_view = self.multi_view()
        if multi_view is None:
            return
        for html_view in multi_view.html_views():
            try:
                html_view.update()
            except Exception:
                pass
