"""Serve the optional Vite build without rewriting API or asset errors."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse


def install_ui(app: FastAPI, root: Path):
    root = root.resolve()
    index = root / "index.html"
    if not index.is_file():
        return

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path.split("/", 1)[0] == "api" or "\x00" in path:
            raise HTTPException(404)
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(404)
        if target.is_file():
            return FileResponse(target)
        if path.startswith("assets/") or target.suffix:
            raise HTTPException(404)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
