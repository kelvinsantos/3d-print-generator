"""Web API smoke test. Run: PYTHONPATH=. .venv/bin/python tests/test_api.py"""

import base64
import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.server import app

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
client = TestClient(app)


def _post(url, path, **data):
    with open(path, "rb") as f:
        return client.post(url, files={"image": ("img", f, "application/octet-stream")}, data=data)


def test_index_and_health():
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/api/health").json() == {"ok": True}


def test_artwork_preview():
    r = _post("/api/artwork", EXAMPLES / "smiley.jpg")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["cap_size"] == [18.0, 18.0]
    assert d["cap_color"] == "#ffffff" and d["used"] == ["#141414"]
    assert base64.b64decode(d["preview"])[:4] == b"\x89PNG"


def test_generate():
    r = _post("/api/generate", EXAMPLES / "heart.png", shape="silhouette", size="22")
    assert r.status_code == 200, r.text
    d = r.json()
    assert {"base.stl", "keycap.stl", "keycap_color1_dc1e3c.stl"} == set(d["files"])  # viewer meshes only
    assert [p["file"] for p in d["parts"]] == ["keycap.stl", "keycap_color1_dc1e3c.stl"]
    assert "keycap_multicolor.3mf" in {x["file"] for x in d["downloads"]}


def test_download_free_without_billing():
    r = _post("/api/download", EXAMPLES / "heart.png", name="heart")
    assert r.status_code == 200, r.text
    assert "keycap.stl" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert 'filename="heart-clicker.zip"' in r.headers["content-disposition"]
    r = _post("/api/download", EXAMPLES / "heart.png", file="base.stl")
    assert r.status_code == 200 and r.content[:5] != b"PK\x03\x04"
    assert _post("/api/download", EXAMPLES / "heart.png", file="../etc/passwd").status_code == 404


class _Billing:
    """Turns billing on with fake Supabase/Stripe answers."""

    def __init__(self, monkeypatch, pro):
        from app import auth, billing
        user = auth.User("user-1", "a@example.com")

        async def lookup(token):
            return user if token == "good" else None

        monkeypatch.setattr(auth, "SUPABASE_URL", "https://x.supabase.co")
        monkeypatch.setattr(auth, "SUPABASE_ANON_KEY", "anon")
        monkeypatch.setattr(auth, "_lookup", lookup)
        monkeypatch.setattr(billing, "STRIPE_SECRET_KEY", "sk_test_x")
        monkeypatch.setattr(billing, "PRICES", {"monthly": "price_m", "yearly": "price_y"})
        monkeypatch.setattr(billing, "status", lambda u, refresh=False: {
            "pro": pro, "interval": "month" if pro else None, "renews_at": None, "cancel_at_period_end": False})
        monkeypatch.setattr(billing, "prices", lambda: {"monthly": {"amount": 500, "currency": "usd", "interval": "month"}})


def test_billing_gates_downloads(monkeypatch):
    _Billing(monkeypatch, pro=False)
    assert client.get("/api/config").json()["billing"] is True
    assert _post("/api/download", EXAMPLES / "heart.png").status_code == 401
    with open(EXAMPLES / "heart.png", "rb") as f:
        r = client.post("/api/download", files={"image": ("i", f)}, headers={"Authorization": "Bearer good"})
    assert r.status_code == 402
    assert client.get("/api/me", headers={"Authorization": "Bearer good"}).json()["pro"] is False
    assert client.get("/api/me", headers={"Authorization": "Bearer bad"}).status_code == 401


def test_pro_can_download(monkeypatch):
    _Billing(monkeypatch, pro=True)
    with open(EXAMPLES / "heart.png", "rb") as f:
        r = client.post("/api/download", files={"image": ("i", f)}, data={"file": "keycap.stl"},
                        headers={"Authorization": "Bearer good"})
    assert r.status_code == 200 and len(r.content) > 1000


def test_preview_meshes_are_not_printable(monkeypatch):
    """With billing on, the viewer meshes must differ from the real files."""
    _Billing(monkeypatch, pro=True)
    view = _post("/api/generate", EXAMPLES / "heart.png").json()["files"]
    with open(EXAMPLES / "heart.png", "rb") as f:
        real = client.post("/api/download", files={"image": ("i", f)}, data={"file": "keycap.stl"},
                           headers={"Authorization": "Bearer good"}).content
    assert base64.b64decode(view["keycap.stl"]) != real


def test_bad_inputs():
    r = client.post("/api/artwork", files={"image": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 422 and "image" in r.json()["error"].lower()
    r = _post("/api/generate", EXAMPLES / "heart.png", size="500")
    assert r.status_code == 422


def test_test_print_zip():
    r = client.get("/api/test-print")
    assert r.status_code == 200
    assert "hole_test.stl" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
