"""Serve the built React app from the API server, so one address runs everything."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class SinglePageApp(StaticFiles):
    """Return index.html for page URLs that only the React router knows."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            is_page = not path.startswith("api/") and not Path(path).suffix
            if exc.status_code == 404 and is_page:
                return await super().get_response("index.html", scope)
            raise


def mount_frontend(app: FastAPI, dist: Path) -> bool:
    """Mount the built frontend if it exists; report whether it was mounted."""
    if not (dist / "index.html").is_file():
        return False
    app.mount("/", SinglePageApp(directory=dist, html=True), name="frontend")
    return True
