"""Trame module: serves the built Vue bundle and registers it in the client.

The version is part of the served path, so a browser never reuses a cached
bundle of another version.
"""
from pathlib import Path

from fesviz_stratigraphy import __version__

serve_path = str(Path(__file__).with_name("serve").resolve())
serve_directory = f"__fesviz_stratigraphy_{__version__}"

serve = {serve_directory: serve_path}
scripts = [f"{serve_directory}/fesviz_stratigraphy.umd.js"]
styles = [f"{serve_directory}/style.css"]
vue_use = ["fesviz_stratigraphy"]
