from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from lippi_ops.assets import resolve_asset_path

from .main import router as api_router


STATIC_DIR = Path(__file__).resolve().parent / "static"
router = APIRouter()
router.include_router(api_router)


@router.get("")
async def vcheck_root_redirect():
    return RedirectResponse(url="/vcheck/", status_code=307)


@router.get("/")
async def vcheck_index():
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/{asset_path:path}")
async def vcheck_static(asset_path: str):
    if asset_path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    path = resolve_asset_path(asset_path or "index.html", STATIC_DIR)
    if path and path.is_file():
        return FileResponse(path)
    return FileResponse(STATIC_DIR / "index.html")
