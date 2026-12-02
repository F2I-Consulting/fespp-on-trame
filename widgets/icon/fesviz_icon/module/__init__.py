from pathlib import Path

from fesviz_icon import __version__

serve_path = str(Path(__file__).with_name("serve").resolve())
serve_directory = f"__fesviz_icon_{__version__}"

serve = {serve_directory: serve_path}
scripts = [f"{serve_directory}/fesviz_icon.umd.js"]
styles = []
vue_use = ["fesviz_icon"]
