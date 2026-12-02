"""trame web module of the upload widgets: serves the Vue bundle built by
vite into serve/ under a versioned directory, and registers it with Vue."""

from pathlib import Path

from fesviz_upload import __version__

serve_path = str(Path(__file__).with_name("serve").resolve())
serve_directory = f"__fesviz_upload_{__version__}"

serve = {serve_directory: serve_path}
scripts = [f"{serve_directory}/fesviz_upload.umd.js"]
styles = [f"{serve_directory}/style.css"]
vue_use = ["fesviz_upload"]
