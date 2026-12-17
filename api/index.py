"""Vercel entrypoint: exposes the same FastAPI app (API + built frontend) as an ASGI function.

Vercel's Python runtime looks for a top-level ASGI variable named `app`. The real application lives in
backend/app (package `app`), so we put backend/ on sys.path and re-export it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.main import app  # noqa: E402,F401  (re-exported for Vercel)
