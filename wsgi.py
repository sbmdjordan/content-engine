"""Production entrypoint for gunicorn (Render). Local dev keeps using
`python -m src serve` (opens a browser + Flask's dev server) - this only
builds the app object and never touches webbrowser/app.run."""

import os
import sys

_project_root = os.path.dirname(os.path.abspath(__file__))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from src.config import AppConfig
from src.server import create_app

cfg = AppConfig(_project_root)
app = create_app(cfg)
