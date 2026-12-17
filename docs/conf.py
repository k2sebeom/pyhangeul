"""Sphinx configuration: the API reference from the docstrings, plus the notes in docs/.

Build: ``uv run --group docs sphinx-build -W -b html docs docs/_build/html``. Nothing here
depends on where the site is hosted (GitHub Pages now, Read the Docs later).
"""

import pyhangeul

project = "pyhangeul"
author = "k2sebeom"
copyright = "k2sebeom"
release = version = pyhangeul.__version__
language = "ko"

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
    "myst_parser",
]

source_suffix = {".rst": "restructuredtext", ".md": "markdown"}
exclude_patterns = ["_build", "specs/hancom"]

autodoc_member_order = "bysource"
autodoc_typehints = "description"
autodoc_default_options = {"members": True, "show-inheritance": False}

intersphinx_mapping = {"python": ("https://docs.python.org/3", None)}

myst_enable_extensions = ["colon_fence"]
myst_heading_anchors = 3

html_theme = "furo"
html_title = f"pyhangeul {release}"
html_logo = "_static/logo.svg"
html_favicon = "_static/logo.svg"
html_static_path = ["_static"]
