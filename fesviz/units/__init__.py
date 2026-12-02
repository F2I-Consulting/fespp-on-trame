"""Units: the server side of one widget each.

A unit is one class. Its constructor names what it takes: the shared
services of `app/core/context.Core`, and by name what other parts of the
application lend it. Its methods are what the widget's events do and what
the widget shows. `app/boot.py` makes each unit once."""
