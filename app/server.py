"""Web app: `uvicorn app.server:app` then open http://localhost:8000

API (all stateless; the browser re-sends the image each step):
  POST /api/artwork   image + options -> 2D preview PNG of the detected artwork (step 2/3)
  POST /api/generate  image + options -> STL/3MF files as base64 for the 3D preview + download
  GET  /api/test-print                -> zip of tolerance test parts
  GET  /api/health
"""

from __future__ import annotations

import base64
import io
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from clicker import pipeline
from clicker.dims import Settings

MAX_UPLOAD = int(os.environ.get("MAX_UPLOAD_MB", "10")) * 1024 * 1024
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Clicker Generator", docs_url="/api/docs", openapi_url="/api/openapi.json")


class Options:
    """Form fields shared by /api/artwork and /api/generate, with safe ranges."""

    def __init__(
        self,
        shape: Literal["square", "circle", "silhouette"] = Form("square"),
        size: float = Form(18.0, ge=12, le=40),
        mode: Literal["color", "deboss"] = Form("color"),
        art_depth: float = Form(0.6, ge=0.2, le=1.5),
        border: float = Form(1.5, ge=0.8, le=5),
        min_feature: float = Form(0.4, ge=0, le=1.2),
        hole: float = Form(14.0, ge=13.6, le=14.4),
        stem_clearance: float = Form(0.15, ge=0, le=0.4),
        base_shape: Literal["cup", "square"] = Form("cup"),
        keyring_pos: Literal["top", "bottom", "left", "right", "none"] = Form("top"),
        low_profile: bool = Form(False),
        colors: int = Form(0, ge=0, le=6),
        cap_color: Optional[str] = Form(None, pattern=r"^#[0-9a-fA-F]{6}$"),
    ):
        self.settings = Settings(shape=shape, size=size, mode=mode, art_depth=art_depth, border=border,
                                 min_feature=min_feature, hole=hole, stem_clearance=stem_clearance,
                                 base_shape=base_shape, keyring=keyring_pos != "none",
                                 keyring_pos=keyring_pos if keyring_pos != "none" else "top",
                                 low_profile=low_profile)
        self.colors = colors
        self.cap_color = cap_color


async def _read(image: UploadFile) -> io.BytesIO:
    data = await image.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"Image is larger than {MAX_UPLOAD // 1024 // 1024} MB.")
    if not data:
        raise HTTPException(400, "Empty upload.")
    return io.BytesIO(data)


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


@app.post("/api/artwork")
async def api_artwork(image: UploadFile = File(...), o: Options = Depends()):
    src = await _read(image)
    try:
        aw = pipeline.artwork(src, o.settings, o.colors, o.cap_color)
    except pipeline.ArtworkError as e:
        raise HTTPException(422, str(e))
    x0, y0, x1, y1 = aw.outline.bounds()
    return {
        "preview": _b64(aw.preview_png()),
        "palette": [{"hex": sw.hex, "share": round(sw.share, 3), "from_image": sw.from_image}
                    for sw in aw.palette],
        "cap_color": aw.cap.hex,
        "used": [r.swatch.hex for r in aw.regions],
        "cap_size": [round(x1 - x0, 1), round(y1 - y0, 1)],
    }


@app.post("/api/generate")
async def api_generate(image: UploadFile = File(...), o: Options = Depends()):
    src = await _read(image)
    try:
        r = pipeline.generate(src, o.settings, o.colors, o.cap_color)
    except pipeline.ArtworkError as e:
        raise HTTPException(422, str(e))
    return {
        "files": {name: _b64(data) for name, data in r.files.items()},
        "parts": r.parts,
        "zip": _b64(r.zip()),
        "cap_size": [round(v, 1) for v in r.cap_size],
        "base_height": r.base_height,
        "plate_top": r.plate_top,
        "cap_height": r.cap_height,
        "mode": o.settings.mode,
        "low_profile": o.settings.low_profile,
    }


@lru_cache(maxsize=1)
def _test_zip() -> bytes:
    return pipeline.tolerance_test().zip()


@app.get("/api/test-print")
def api_test_print():
    return Response(_test_zip(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="clicker-tolerance-test.zip"'})


@app.get("/api/health")
def health():
    return {"ok": True}


@app.exception_handler(HTTPException)
async def _http_error(_, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", StaticFiles(directory=STATIC), name="static")
