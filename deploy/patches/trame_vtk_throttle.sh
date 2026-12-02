#!/bin/sh
# trame's remote view sends the server one mouse move every 33 ms at most
# (vtk.js's remote mouse style, throttleDelay 33.3): a browser hands the page a
# move every 16 ms, so only 20 to 25 of them a second reach the camera, and a
# drag shows as many images. At 16 ms every move goes through and a drag shows
# 30 images a second and more (app/views/frames.push_rate lifts trame's push
# ceiling to 60).
#
# Both copies of the bundle: the one Apache serves and the package's own.
# Run by the Dockerfile and by deploy/caddy/run.ps1; it fails when trame-vtk
# no longer carries the value, and says so. Patching twice is harmless.
set -u
SITE=/deploy/server/venv/lib/python3.12/site-packages
for f in /deploy/server/www/__trame_vtk_*/trame-vtk.js "$SITE/trame_vtk/modules/common/serve/trame-vtk.js"; do
  if grep -q 'throttleDelay:16,' "$f"; then
    continue
  fi
  if ! grep -q 'throttleDelay:33\.3,' "$f"; then
    echo "trame_vtk_throttle: no throttleDelay:33.3 in $f (trame-vtk changed)" >&2
    exit 1
  fi
  sed -i 's/throttleDelay:33\.3,/throttleDelay:16,/' "$f"
  grep -q 'throttleDelay:16,' "$f" || exit 1
done
echo "trame_vtk_throttle: a mouse move every 16 ms"
