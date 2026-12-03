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
    assert {"base.stl", "keycap.stl", "keycap_multicolor.3mf"} <= set(d["files"])
    assert [p["file"] for p in d["parts"]] == ["keycap.stl", "keycap_color1_dc1e3c.stl"]
    names = zipfile.ZipFile(io.BytesIO(base64.b64decode(d["zip"]))).namelist()
    assert "keycap.stl" in names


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
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
