from pathlib import Path

from fesviz_xmlviewer import __version__

serve_path = str(Path(__file__).with_name("serve").resolve())
serve_directory = f"__fesviz_xmlviewer_{__version__}"

serve = {serve_directory: serve_path}
scripts = [f"{serve_directory}/fesviz_xmlviewer.umd.js"]
styles = [f"{serve_directory}/style.css"]
vue_use = ["fesviz_xmlviewer"]
