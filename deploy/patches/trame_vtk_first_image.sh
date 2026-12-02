#!/bin/sh
# trame's remote view, when it mounts, waits for a first image of exactly its
# own size (times its still ratio) and asks for another until one comes. A
# view drawn under a resolution cap (app/views/render_cap) is smaller, with
# the same proportions: the view would ask forever and never show. The check
# also takes an image no larger than the view whose proportions are the
# view's within a pixel; an image of another shape (the 300 x 300 one a view
# has before it knows its size) is still refused.
#
# Both copies of the bundle: the one Apache serves and the package's own.
# Run by the Dockerfile and by deploy/caddy/run.ps1; it fails when trame-vtk
# no longer carries the check, and says so. Patching twice is harmless.
set -u
SITE=/deploy/server/venv/lib/python3.12/site-packages
PY=/deploy/server/venv/bin/python
for f in /deploy/server/www/__trame_vtk_*/trame-vtk.js "$SITE/trame_vtk/modules/common/serve/trame-vtk.js"; do
  "$PY" - "$f" <<'EOF' || exit 1
import sys
path = sys.argv[1]
old = "j===K&&H===Y?(L.unsubscribe(),c.getCanvasView().setBackgroundImage(k),P()):s.render()"
new = ("(j===K&&H===Y||j<=K&&H<=Y&&Math.abs(j*Y-H*K)<=K+Y)"
       "?(L.unsubscribe(),c.getCanvasView().setBackgroundImage(k),P()):s.render()")
with open(path, encoding="utf-8", newline="") as f:
    text = f.read()
if new in text:
    sys.exit(0)
if text.count(old) != 1:
    sys.exit("trame_vtk_first_image: the first-image check not found in " + path + " (trame-vtk changed)")
with open(path, "w", encoding="utf-8", newline="") as f:
    f.write(text.replace(old, new))
EOF
done
echo "trame_vtk_first_image: a view takes a first image of its own proportions, a capped one too"
