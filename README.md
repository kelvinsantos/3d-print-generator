# 3D Print Clicker Generator

Turn any image into a 3D-printable keychain clicker built around a real
Cherry MX-style keyboard switch (Cherry, Gateron, Kailh, Outemu…).

```
image.png ──► keycap with your image on top  +  base that holds the switch + keyring tab
```

## Web app

A step-by-step workflow in the browser:

1. **Upload**: drag in an image (or try a sample).
2. **Artwork**: see the colors that were detected. Choose how many colors to use, which one is the keycap
   body (click a swatch), and the minimum detail size.
3. **Design**: keycap shape (square, circle, follow-the-image), size, two-color or engraved, preview
   colors, keyring, printer fit.
4. **Preview & download**: rotate the 3D model (assembled or print-plate view). Then download
   STL, the two-color 3MF, or a ZIP of everything.

Run it locally:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.server:app --reload      # http://localhost:8000
```

The server is stateless: nothing is stored, and every request sends the image again. One
model takes about 30 ms to generate, so a small instance handles a lot of traffic.
API docs are at `/api/docs`.

### Accounts & subscriptions

Optional Supabase sign-in + Stripe subscriptions: previews are free, and printable downloads
need Pro. With no keys set, everything stays free. See [SETUP.md](SETUP.md).

### Deploy

It's a single Docker container listening on `$PORT` (default 8000).

- **Render:** push to GitHub, then New → Blueprint → pick the repo (uses `render.yaml`).
- **Fly.io:** `fly launch` (detects the Dockerfile), then `fly deploy`.
- **Railway / Google Cloud Run / any VPS:** deploy the Dockerfile, with health check at `/api/health`.

```bash
docker build -t clicker . && docker run -p 8000:8000 clicker
```

Env vars: `PORT`, `WEB_CONCURRENCY` (uvicorn workers, default 1), `MAX_UPLOAD_MB` (default 10).
The 3D viewer loads three.js from the jsDelivr CDN.

## Command line

```bash
./make-clicker test-print                 # 1. print once to tune fit for your printer
./make-clicker photo.png                  # 2. make a clicker
./make-clicker logo.png --shape silhouette --size 24
```

The first run creates `.venv/` and installs dependencies (Python 3.9+).
Output goes to `output/<image name>/`:

| File | What it is |
|---|---|
| `base.stl` | Cup-shaped switch housing with keyring tab. Print as-is, no supports. |
| `keycap.stl` | Keycap, already flipped face-down for printing. No supports. |
| `keycap_color<N>_<hex>.stl` | One flush inlay per image color (full-color mode). |
| `keycap_multicolor.3mf` | Keycap body + all color parts together, for AMS / multi-material. |
| `preview.png` | Top-down picture of the cap. Check this before printing. |

## Step 1: tune for your printer (do this once)

`./make-clicker test-print` writes two small parts to `output/tolerance-test/`:

- **hole_test.stl**: five switch holes, 13.8 / 13.9 / 14.0 / 14.1 / 14.2 mm (1–5 dots).
  Pick the one where the switch clicks in firmly and stays put.
- **stem_test.stl**: five keycap sockets with clearance 0.05 / 0.10 / 0.15 / 0.20 / 0.25 mm (1–5 dots).
  Pick the one that pushes onto the switch stem snugly without cracking.

Then use your values from then on:

```bash
./make-clicker photo.png --hole 13.9 --stem-clearance 0.2
```

## Options

| Option | Default | Meaning |
|---|---|---|
| `--shape` | `square` | `square`, `circle`, or `silhouette` (cap follows the image's outline) |
| `--size` | `18` | Cap width in mm (silhouette: artwork width) |
| `--mode` | `color` | `color` = one flush part per image color; `deboss` = one color, engraved |
| `--colors` | auto | How many colors to reduce the image to (2–6) |
| `--cap-color` | auto | Hex color of the keycap body, e.g. `#ffffff` (nearest detected color is used) |
| `--art-depth` | `0.6` | Inlay/engrave depth in mm (3 layers at 0.2 mm) |
| `--border` | `1.5` | Silhouette rim around the art, in mm |
| `--min-feature` | `0.4` | Remove details thinner than this (your nozzle width) |
| `--hole` | `14.0` | Switch hole size (from the hole test) |
| `--stem-clearance` | `0.15` | Keycap socket clearance (from the stem test) |
| `--base-shape` | `cup` | `cup` = hollow base in the keycap's shape, keycap nests inside the rim; `square` = compact 19 mm base |
| `--no-low-profile` | off | Taller closed-bottom base for an unmodified switch. The default low-profile base is open underneath, so clip the switch's pins and posts flush first |
| `--keyring-pos` | `top` | Where the keyring loop goes: `top`, `bottom`, `left`, `right` |
| `--no-keyring` | off | Omit the keyring tab |

## Which images work best

- **Best:** logos, icons, silhouettes, line art. Bold shapes with high contrast.
- **PNG with transparency:** the transparent area is the background. This is the most reliable option.
- **Photos:** they get reduced to a few flat colors, so simplify or trace them first.
  Remove the background (e.g. with a background-remover tool) and boost contrast.
- An 18 mm cap shows about 15 mm of art, and lines under 0.4 mm disappear. Use `--size 24`
  or larger for detailed art, and check `preview.png`.

## Printing tips

- **Full color:** load `keycap_multicolor.3mf` into Bambu Studio, OrcaSlicer, or PrusaSlicer, and
  assign a filament to each part (each is named with its hex color). The cap prints face down, so all
  colors are in the first 3 layers. That needs a multi-material printer (AMS, MMU, toolchanger).
- **Single-color printer:** use the one-color engraved style (`--mode deboss`).
- **Layer height:** 0.2 mm (or 0.12 mm for finer art). Use 3+ walls on the base.
- **Material:** PLA or PETG. PETG is tougher for the clip-in fit.
- **Assembly:** press the switch into the base from the top until the clips snap. Push
  the keycap onto the stem. Add a 25 mm split ring. To remove the switch, push it out
  through the hole in the bottom.

## How it works

`clicker/image.py` finds the subject (alpha channel, or everything that isn't the border's
background color), and reduces it to a few flat colors with k-means. Anti-aliasing blend
colors are folded into their neighbors. It then traces each color and thickens lines thinner
than the nozzle instead of dropping them. `clicker/parts.py` builds solids with
[manifold3d](https://github.com/elalish/manifold), so every exported mesh is
watertight. Switch dimensions are in `clicker/dims.py`. The plate cutout is from Cherry's
spec (14.0 mm, 1.5 mm plate), and the cross socket is 4.1 × 1.17 mm plus clearance.

Run the tests: `PYTHONPATH=. .venv/bin/python tests/test_pipeline.py && PYTHONPATH=. .venv/bin/python tests/test_api.py`
