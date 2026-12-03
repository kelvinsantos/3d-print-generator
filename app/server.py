"""Web app: `uvicorn app.server:app` then open http://localhost:8000

API (stateless; the browser re-sends the image each step):
  POST /api/artwork   image + options -> 2D preview PNG of the detected artwork (step 2/3)
  POST /api/generate  image + options -> meshes for the 3D viewer (visual-only when billing is on)
  POST /api/download  image + options [+ file] -> printable ZIP or one file (subscribers only when billing is on)
  GET  /api/config                    -> sign-in + pricing info for the browser
  GET  /api/me                        -> signed-in user's plan            (auth)
  POST /api/billing/checkout {interval} -> Stripe Checkout URL           (auth)
  POST /api/billing/portal            -> Stripe customer portal URL      (auth)
  GET  /api/test-print                -> zip of tolerance test parts
  GET  /api/health

Billing turns on only when Supabase and Stripe env vars are set (see SETUP.md);
otherwise everything, including downloads, is free (handy for local dev).
"""

from __future__ import annotations

import base64
import io
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

import stripe
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from clicker import pipeline
from clicker.dims import Settings

from . import auth, billing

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
        "size": aw.settings.size,
        "size_adjusted": aw.size_adjusted,
    }


@app.post("/api/generate")
async def api_generate(image: UploadFile = File(...), o: Options = Depends()):
    """Meshes for the 3D viewer. With billing on they are look-alikes that
    can't be printed into a working clicker; real files come from /api/download."""
    src = await _read(image)
    try:
        r = await run_in_threadpool(pipeline.generate, src, o.settings, o.colors, o.cap_color,
                                    billing.enabled())
    except pipeline.ArtworkError as e:
        raise HTTPException(422, str(e))
    viewer = {p["file"] for p in r.parts} | {"base.stl"}
    return {
        "files": {name: _b64(data) for name, data in r.files.items() if name in viewer},
        "downloads": [{"file": n, "size": len(d)} for n, d in r.files.items()],
        "parts": r.parts,
        "cap_size": [round(v, 1) for v in r.cap_size],
        "base_height": r.base_height,
        "plate_top": r.plate_top,
        "cap_height": r.cap_height,
        "mode": o.settings.mode,
        "low_profile": o.settings.low_profile,
    }


MEDIA = {".stl": "model/stl", ".3mf": "model/3mf", ".png": "image/png", ".zip": "application/zip"}


@app.post("/api/download")
async def api_download(request: Request, image: UploadFile = File(...), o: Options = Depends(),
                       file: Optional[str] = Form(None), name: str = Form("clicker", max_length=60),
                       user: Optional[auth.User] = Depends(auth.optional_user)):
    if billing.enabled():
        if user is None:
            raise HTTPException(401, "Sign in to download.")
        info = await run_in_threadpool(billing.status, user)
        if not info["pro"]:
            raise HTTPException(402, "Downloads are part of the Pro plan.")
    src = await _read(image)
    try:
        r = await run_in_threadpool(pipeline.generate, src, o.settings, o.colors, o.cap_color)
    except pipeline.ArtworkError as e:
        raise HTTPException(422, str(e))
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in name)[:60] or "clicker"
    if file:
        if file not in r.files:
            raise HTTPException(404, "No such file.")
        data, filename = r.files[file], f"{safe}-{file}"
    else:
        data, filename = r.zip(), f"{safe}-clicker.zip"
    media = MEDIA.get(Path(filename).suffix, "application/octet-stream")
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------------------------------------------------------------- accounts & billing


@app.get("/api/config")
def api_config():
    on = billing.enabled()
    prices = {}
    if on:
        try:
            prices = billing.prices()
        except stripe.StripeError:
            prices = {}
    return {
        "auth": {"url": auth.SUPABASE_URL, "anon_key": auth.SUPABASE_ANON_KEY} if auth.configured() else None,
        "billing": on,
        "prices": prices,
    }


@app.get("/api/me")
def api_me(refresh: bool = False, user: auth.User = Depends(auth.require_user)):
    info = billing.status(user, refresh=refresh) if billing.enabled() else {"pro": True}
    return {"email": user.email, **info}


def _stripe_call(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except stripe.StripeError as e:
        raise HTTPException(502, f"Payment provider error: {e.user_message or 'please try again.'}")


@app.post("/api/billing/checkout")
def api_checkout(request: Request, interval: str = Body("monthly", embed=True),
                 user: auth.User = Depends(auth.require_user)):
    if not billing.enabled():
        raise HTTPException(404, "Billing is not set up.")
    if billing.status(user, refresh=True)["pro"]:
        raise HTTPException(409, "You already have Pro. Manage it from your account menu.")
    url = _stripe_call(billing.checkout_url, user, interval, billing.public_url(str(request.base_url)))
    return {"url": url}


@app.post("/api/billing/portal")
def api_portal(request: Request, user: auth.User = Depends(auth.require_user)):
    if not billing.enabled():
        raise HTTPException(404, "Billing is not set up.")
    return {"url": _stripe_call(billing.portal_url, user, billing.public_url(str(request.base_url)))}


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
