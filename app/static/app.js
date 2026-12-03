import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

// Visual-only switch dimensions for the assembled view (mm)
const SWITCH_TOP = 6.6; // top housing height above the plate

const state = {
  file: null,          // Blob sent to the server (downscaled if huge)
  name: "clicker",     // base name for downloads
  step: 1,
  capColor: null,      // hex chosen as keycap color (null = automatic)
  lastKey: null,       // options used for the current 3D model
  result: null,
};

// ------------------------------------------------------------------ options

function seg(id) { return $(`#${id} .on`).dataset.v; }

function options() {
  return {
    shape: seg("shape"),
    size: $("#size").value,
    border: $("#border").value,
    mode: seg("mode"),
    min_feature: $("#minFeature").value,
    hole: $("#hole").value,
    stem_clearance: $("#clearance").value,
    base_shape: seg("baseShape"),
    keyring_pos: seg("keyringPos"),
    low_profile: $("#lowProfile").checked,
    colors: seg("colors"),
    cap_color: state.capColor || "",
  };
}

function formData(opts) {
  const fd = new FormData();
  fd.append("image", state.file, "image.png");
  for (const [k, v] of Object.entries(opts)) if (v !== "") fd.append(k, v);
  return fd;
}

async function post(url, opts, signal) {
  const res = await fetch(url, { method: "POST", body: formData(opts), signal });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.error || (Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail);
    throw new Error(msg || `Server error (${res.status})`);
  }
  return data;
}

// ------------------------------------------------------------------ steps

function goTo(n) {
  n = Number(n);
  if (n > 1 && !state.file) return;
  state.step = n;
  $$("[data-panel]").forEach((p) => (p.hidden = Number(p.dataset.panel) !== n));
  $$(".step").forEach((b) => {
    const s = Number(b.dataset.step);
    b.classList.toggle("active", s === n);
    b.classList.toggle("done", s < n);
    b.disabled = s > 1 && !state.file;
  });
  if (n === 2 || n === 3) refresh2d();
  if (n === 4) generate();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

$$(".step").forEach((b) => b.addEventListener("click", () => goTo(b.dataset.step)));
$$("[data-go]").forEach((b) => b.addEventListener("click", () => goTo(b.dataset.go)));
$("#restart").addEventListener("click", () => { state.file = null; state.lastKey = null; $("#file").value = ""; goTo(1); });

// ------------------------------------------------------------------ step 1: upload

async function prepare(blob, name) {
  // Downscale very large images in the browser: faster upload, same result.
  const MAX = 1200;
  const bmp = await createImageBitmap(blob);
  let out = blob;
  if (Math.max(bmp.width, bmp.height) > MAX) {
    const k = MAX / Math.max(bmp.width, bmp.height);
    const c = Object.assign(document.createElement("canvas"), { width: Math.round(bmp.width * k), height: Math.round(bmp.height * k) });
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    out = await new Promise((r) => c.toBlob(r, "image/png"));
  }
  state.file = out;
  state.name = (name || "clicker").replace(/\.[^.]+$/, "").replace(/[^\w-]+/g, "-").slice(0, 40) || "clicker";
  state.lastKey = null;
  $("#originalImg").src = URL.createObjectURL(blob);
  state.capColor = null;
  $$("#colors button").forEach((b) => b.classList.toggle("on", b.dataset.v === "0"));
  goTo(2);
}

function pick(file) {
  if (!file) return;
  if (!/^image\/(png|jpeg|webp)$/.test(file.type)) return alert("Please choose a PNG, JPG, or WebP image.");
  if (file.size > 10 * 1024 * 1024) return alert("That image is over 10 MB.");
  prepare(file, file.name).catch(() => alert("Could not read that image."));
}

$("#file").addEventListener("change", (e) => pick(e.target.files[0]));
const drop = $("#drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => pick(e.dataTransfer.files[0]));
$$("[data-sample]").forEach((b) => b.addEventListener("click", async () => {
  const url = b.dataset.sample;
  prepare(await (await fetch(url)).blob(), url.split("/").pop());
}));

// ------------------------------------------------------------------ steps 2-3: 2D preview

let ctrl2d = null;
let timer2d = null;

function refresh2d() {
  clearTimeout(timer2d);
  timer2d = setTimeout(run2d, 180);
}

async function run2d() {
  const panel = $(`[data-panel="${state.step}"]`);
  if (!panel || !state.file || state.step > 3) return;
  const img = panel.querySelector(".preview2d img");
  const spin = panel.querySelector(".spinner");
  const err = panel.querySelector(".error");
  ctrl2d?.abort();
  ctrl2d = new AbortController();
  spin.hidden = false;
  try {
    const d = await post("/api/artwork", options(), ctrl2d.signal);
    img.src = "data:image/png;base64," + d.preview;
    err.hidden = true;
    renderPalette(d);
    $("#dims").textContent = `Keycap top: ${d.cap_size[0]} × ${d.cap_size[1]} mm`;
  } catch (e) {
    if (e.name === "AbortError") return;
    err.textContent = e.message;
    err.hidden = false;
  } finally {
    spin.hidden = true;
  }
}

// Segmented controls
$$(".seg").forEach((g) => g.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  g.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  g.dispatchEvent(new Event("change"));
}));

function syncLabels() {
  const sil = seg("shape") === "silhouette";
  $("#sizeLabel").textContent = sil ? "Image width" : "Keycap width";
  $("#borderField").hidden = !sil;
  $("#sizeOut").textContent = `${$("#size").value} mm`;
  $("#borderOut").textContent = `${Number($("#border").value).toFixed(1)} mm`;
  $("#minFeatureOut").textContent = `${Number($("#minFeature").value).toFixed(1)} mm`;
}

// Anything that changes geometry re-renders the 2D preview
["#colors", "#minFeature", "#size", "#border", "#shape", "#mode", "#hole", "#clearance", "#baseShape", "#keyringPos", "#lowProfile"].forEach((s) =>
  $(s).addEventListener(s.startsWith("#size") || s === "#border" || s === "#minFeature" ? "input" : "change", () => { syncLabels(); refresh2d(); }));
$("#colors").addEventListener("change", () => { state.capColor = null; });
$("#baseColor").addEventListener("input", recolor);

function renderPalette(d) {
  const box = $("#palette");
  box.innerHTML = "";
  for (const sw of d.palette) {
    const b = document.createElement("button");
    const isCap = sw.hex === d.cap_color;
    const used = isCap || d.used.includes(sw.hex);
    b.className = "sw" + (isCap ? " cap" : "") + (used ? "" : " unused");
    b.title = isCap ? "Keycap color" : used ? "Click to use as keycap color" : "Too small to print at this size";
    b.innerHTML = `<i style="background:${sw.hex}"></i>${sw.from_image ? Math.round(sw.share * 100) + "%" : "plain"}`;
    b.addEventListener("click", () => { state.capColor = sw.hex; refresh2d(); });
    box.append(b);
  }
}
syncLabels();

// ------------------------------------------------------------------ step 4: 3D

let viewer = null;

function initViewer() {
  const el = $("#viewer");
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  el.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 2000);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;

  scene.add(new THREE.HemisphereLight(0xffffff, 0xb9b4a8, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(40, -60, 90);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -60, right: 60, top: 60, bottom: -60, near: 1, far: 300 });
  scene.add(sun);
  const fill = new THREE.DirectionalLight(0xffffff, 0.7);
  fill.position.set(-50, 40, 30);
  scene.add(fill);

  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.ShadowMaterial({ opacity: 0.18 }));
  ground.receiveShadow = true;
  scene.add(ground);

  const resize = () => {
    const { clientWidth: w, clientHeight: h } = el;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  new ResizeObserver(resize).observe(el);
  resize();
  renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

  viewer = { renderer, scene, camera, controls, root: null, mats: {} };
}

const b64ToBuf = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer;

function meshOf(b64, mat) {
  const geo = new STLLoader().parse(b64ToBuf(b64));
  const m = new THREE.Mesh(geo, mat);
  m.castShadow = m.receiveShadow = true;
  return m;
}

function buildScene(r) {
  if (!viewer) initViewer();
  const { scene } = viewer;
  if (viewer.root) scene.remove(viewer.root);

  const std = (c, extra = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.55, metalness: 0.02, ...extra });
  const mats = viewer.mats = {
    base: std($("#baseColor").value),
    housing: std(0x9aa3ad, { transparent: true, opacity: 0.55, roughness: 0.2 }),
    stem: std(0xd23c3c),
  };
  const f = r.files;
  const H = r.plate_top, C = r.cap_height;
  const root = new THREE.Group();

  // --- assembled
  const asm = new THREE.Group();
  asm.add(meshOf(f["base.stl"], mats.base));
  const housing = new THREE.Mesh(new THREE.BoxGeometry(14.6, 14.6, SWITCH_TOP), mats.housing);
  housing.position.z = H + SWITCH_TOP / 2;
  const stemA = new THREE.Mesh(new THREE.BoxGeometry(4, 1.2, 3.6), mats.stem);
  const stemB = new THREE.Mesh(new THREE.BoxGeometry(1.2, 4, 3.6), mats.stem);
  stemA.position.z = stemB.position.z = H + SWITCH_TOP + 1.8;
  asm.add(housing, stemA, stemB);
  const capParts = () => {
    const g = new THREE.Group();
    for (const p of r.parts) g.add(meshOf(f[p.file], std(p.color)));
    return g;
  };
  const cap = capParts();
  cap.rotation.x = Math.PI;               // print orientation -> face up
  cap.position.z = H + SWITCH_TOP + C;    // stem post bottom sits on the switch housing
  asm.add(cap);
  asm.name = "assembled";

  // --- print plate (as it goes on the printer bed)
  const plate = new THREE.Group();
  const base2 = meshOf(f["base.stl"], mats.base);
  const cap2 = capParts();
  plate.add(base2, cap2);
  const bb1 = new THREE.Box3().setFromObject(base2), bb2 = new THREE.Box3().setFromObject(cap2);
  base2.position.x = -bb1.max.x - 4;
  cap2.position.x = -bb2.min.x + 4;
  const grid = new THREE.GridHelper(120, 24, 0xc9c5bb, 0xdedad2);
  grid.rotation.x = Math.PI / 2;
  grid.position.z = 0.01;
  plate.add(grid);
  plate.name = "plate";

  root.add(asm, plate);
  scene.add(root);
  viewer.root = root;
  setView(seg("view"));
}

function setView(v) {
  if (!viewer?.root) return;
  for (const g of viewer.root.children) g.visible = g.name === v;
  const target = viewer.root.getObjectByName(v);
  const box = new THREE.Box3();
  target.traverse((o) => { if (o.isMesh && o.visible) box.expandByObject(o); });
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  const d = sphere.radius / Math.sin(THREE.MathUtils.degToRad(viewer.camera.fov / 2)) * 1.05;
  const dir = v === "plate" ? new THREE.Vector3(0.15, -0.9, 0.9) : new THREE.Vector3(0.7, -1, 0.75);
  viewer.camera.position.copy(sphere.center).addScaledVector(dir.normalize(), d);
  viewer.controls.target.copy(sphere.center);
}
$("#view").addEventListener("change", () => setView(seg("view")));

function recolor() {
  if (!viewer?.mats.base) return;
  viewer.mats.base.color.set($("#baseColor").value);
}

async function generate() {
  const opts = options();
  const key = JSON.stringify(opts);
  if (key === state.lastKey && state.result) return;
  const spin = $("#viewer .spinner"), err = $("#error4");
  spin.hidden = false;
  err.hidden = true;
  try {
    const r = await post("/api/generate", opts);
    state.result = r;
    state.lastKey = key;
    buildScene(r);
    renderDownloads(r);
  } catch (e) {
    err.textContent = e.message;
    err.hidden = false;
  } finally {
    spin.hidden = true;
  }
}

// ------------------------------------------------------------------ downloads

function kb(b64) { return `${Math.max(1, Math.round((b64.length * 3) / 4 / 1024))} KB`; }

function save(b64, filename, type) {
  const url = URL.createObjectURL(new Blob([b64ToBuf(b64)], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function renderDownloads(r) {
  const n = state.name, f = r.files;
  const items = [
    { b64: r.zip, file: `${n}-clicker.zip`, label: "Everything", sub: "All files + preview", fmt: "ZIP", type: "application/zip", primary: true },
    f["keycap_multicolor.3mf"] && { b64: f["keycap_multicolor.3mf"], file: `${n}-keycap-multicolor.3mf`, label: "Keycap, all colors", sub: `${r.parts.length} color parts, for AMS / MMU`, fmt: "3MF", type: "model/3mf" },
    ...r.parts.map((p, i) => ({ b64: f[p.file], file: `${n}-${p.file}`, color: p.color,
      label: i === 0 ? "Keycap body" : `Color part ${i}`, sub: i === 0 ? "Prints face down" : `${p.color} inlay`, fmt: "STL", type: "model/stl" })),
    { b64: f["base.stl"], file: `${n}-base.stl`, label: "Base", sub: "Holds the switch", fmt: "STL", type: "model/stl" },
  ].filter(Boolean);
  const box = $("#downloads");
  box.innerHTML = "";
  for (const it of items) {
    const btn = document.createElement("button");
    btn.className = "dl" + (it.primary ? " primary" : "");
    const dot = it.color ? `<i class="dot" style="background:${it.color}"></i>` : "";
    btn.innerHTML = `<span><b>${dot}${it.label}</b><small>${it.sub} · ${kb(it.b64)}</small></span><span class="fmt">${it.fmt}</span>`;
    btn.addEventListener("click", () => save(it.b64, it.file, it.type));
    box.append(btn);
  }
  const o = options();
  $("#specs").innerHTML = `
    <dt>Keycap</dt><dd>${r.cap_size[0]} × ${r.cap_size[1]} mm</dd>
    <dt>Height</dt><dd>≈ ${Math.max(r.base_height, r.plate_top + SWITCH_TOP + r.cap_height).toFixed(0)} mm with switch</dd>
    <dt>Style</dt><dd>${r.mode === "color" ? `Full color · ${r.parts.length} colors` : "One-color engraved"}</dd>
    <dt>Fit</dt><dd>${o.hole} mm hole · ${o.stem_clearance} mm stem</dd>`;
  $("#howtoColor").hidden = r.mode !== "color";
  $("#howtoClip").hidden = !r.low_profile;
}
