"""Vercel entry point. Vercel's Python runtime serves the ASGI `app` defined here; every path is
rewritten to this function by vercel.json. Config comes from SWITCHYARD_CONFIG."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from switchyard.app import app_from_env

app = app_from_env()
