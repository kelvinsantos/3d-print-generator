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
    if (d.size_adjusted) {
      // The server enlarged the clicker so the switch hides inside the shape:
      // move the slider there too, so what you see is what you get.
      $("#size").value = d.size;
      syncLabels();
    }
    $("#dims").textContent = `Keycap top: ${d.cap_size[0]} × ${d.cap_size[1]} mm` +
      (d.size_adjusted ? ` · enlarged to ${d.size} mm so the switch fits inside the shape` : "");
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

const fmtKB = (bytes) => `${Math.max(1, Math.round(bytes / 1024))} KB`;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function renderDownloads(r) {
  state.downloads = r;
  const size = Object.fromEntries(r.downloads.map((d) => [d.file, d.size]));
  const total = r.downloads.reduce((s, d) => s + d.size, 0);
  const items = [
    { file: null, label: "Everything", sub: "All files + preview", bytes: total, fmt: "ZIP", primary: true },
    size["keycap_multicolor.3mf"] && { file: "keycap_multicolor.3mf", label: "Keycap, all colors", sub: `${r.parts.length} color parts, for AMS / MMU`, bytes: size["keycap_multicolor.3mf"], fmt: "3MF" },
    ...r.parts.map((p, i) => ({ file: p.file, color: p.color, bytes: size[p.file],
      label: i === 0 ? "Keycap body" : `Color part ${i}`, sub: i === 0 ? "Prints face down" : `${p.color} inlay`, fmt: "STL" })),
    { file: "base.stl", label: "Base", sub: "Holds the switch", bytes: size["base.stl"], fmt: "STL" },
  ].filter(Boolean);
  const box = $("#downloads");
  box.innerHTML = "";
  for (const it of items) {
    const btn = document.createElement("button");
    btn.className = "dl" + (it.primary ? " primary" : "");
    const dot = it.color ? `<i class="dot" style="background:${it.color}"></i>` : "";
    btn.innerHTML = `<span><b>${dot}${it.label}</b><small>${it.sub} · ${fmtKB(it.bytes)}</small></span><span class="fmt">${it.fmt}</span>`;
    btn.addEventListener("click", () => download(it.file, btn));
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
  $("#clipNotice").hidden = !r.low_profile;
  renderGate();
}

async function download(file, btn) {
  if (acct.config?.billing) {
    if (!acct.session) { await savePending(4); return openModal("signinModal"); }
    if (!acct.me?.pro) return openPricing();
  }
  const fd = formData(options());
  fd.append("name", state.name);
  if (file) fd.append("file", file);
  btn?.classList.add("busy");
  try {
    const res = await api("/api/download", { method: "POST", body: fd });
    if (res.status === 401) { await savePending(4); return openModal("signinModal"); }
    if (res.status === 402) return openPricing();
    if (!res.ok) return toast(await errorText(res), true);
    const cd = res.headers.get("Content-Disposition") || "";
    const name = (cd.match(/filename="([^"]+)"/) || [])[1] || `${state.name}-${file || "clicker.zip"}`;
    saveBlob(await res.blob(), name);
  } catch (e) {
    toast("Download failed. Check your connection and try again.", true);
  } finally {
    btn?.classList.remove("busy");
  }
}

// ------------------------------------------------------------------ accounts & billing

const acct = { config: null, sb: null, session: null, me: null, interval: "monthly" };
const PENDING = "clicker.pending.v1";

async function authHeaders() {
  if (!acct.sb) return {};
  const { data } = await acct.sb.auth.getSession();
  acct.session = data.session;
  return data.session ? { Authorization: `Bearer ${data.session.access_token}` } : {};
}

async function api(url, init = {}) {
  return fetch(url, { ...init, headers: { ...(init.headers || {}), ...(await authHeaders()) } });
}

async function errorText(res) {
  const d = await res.json().catch(() => ({}));
  return d.error || `Server error (${res.status})`;
}

async function loadMe(refresh = false) {
  if (!acct.session) { acct.me = null; return renderAccount(); }
  try {
    const res = await api(`/api/me${refresh ? "?refresh=1" : ""}`);
    acct.me = res.ok ? await res.json() : null;
  } catch { acct.me = null; }
  renderAccount();
}

function money(p) {
  return new Intl.NumberFormat(undefined, { style: "currency", currency: p.currency.toUpperCase(),
    minimumFractionDigits: p.amount % 100 ? 2 : 0 }).format(p.amount / 100);
}

function renderAccount() {
  const box = $("#account");
  if (!acct.config?.auth) { box.hidden = true; renderGate(); return; }
  box.hidden = false;
  if (!acct.session) {
    box.innerHTML = `<button class="btn small" data-act="signin">Sign in</button>`;
  } else {
    const pro = acct.me?.pro;
    const renew = acct.me?.renews_at ? new Date(acct.me.renews_at * 1000).toLocaleDateString() : "";
    box.innerHTML = `
      <details class="menu">
        <summary><span class="badge ${pro ? "pro" : ""}">${pro ? "Pro" : "Free"}</span><span class="email">${esc(acct.session.user.email)}</span></summary>
        <div class="menu-items">
          ${pro && renew ? `<p class="menu-note">${acct.me.cancel_at_period_end ? "Ends" : "Renews"} ${renew}</p>` : ""}
          ${pro ? `<button data-act="portal">Manage subscription</button>`
                : acct.config.billing ? `<button data-act="upgrade">Upgrade to Pro</button>` : ""}
          <button data-act="signout">Sign out</button>
        </div>
      </details>`;
  }
  renderGate();
}

function renderGate() {
  const gate = $("#gate");
  if (!gate) return;
  const billing = acct.config?.billing;
  const pro = acct.me?.pro;
  $$(".dl").forEach((b) => b.classList.toggle("locked", !!billing && !pro));
  if (!billing || pro) { gate.hidden = true; return; }
  const m = acct.config.prices?.monthly;
  gate.hidden = false;
  gate.innerHTML = `<span>🔒 Downloads are part of <b>Pro</b>${m ? ` · ${money(m)}/month` : ""}</span>
    <button class="btn small" data-act="${acct.session ? "upgrade" : "signin"}">${acct.session ? "Get Pro" : "Sign in"}</button>`;
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const act = b.dataset.act;
  if (act === "signin") { await savePending(state.step); openModal("signinModal"); }
  if (act === "upgrade") openPricing();
  if (act === "signout") { await acct.sb?.auth.signOut(); acct.session = null; acct.me = null; renderAccount(); toast("Signed out."); }
  if (act === "portal") {
    b.disabled = true;
    const res = await api("/api/billing/portal", { method: "POST" });
    b.disabled = false;
    if (!res.ok) return toast(await errorText(res), true);
    await savePending(state.step);
    location.href = (await res.json()).url;
  }
  b.closest("details")?.removeAttribute("open");
});

function openModal(id) {
  const d = $(`#${id}`);
  d.querySelectorAll(".msg").forEach((m) => (m.hidden = true));
  d.showModal();
}

async function openPricing() {
  if (!acct.session) { await savePending(state.step); return openModal("signinModal"); }
  if (acct.me?.pro) return toast("You already have Pro.");
  await savePending(state.step);
  renderPrice();
  openModal("pricingModal");
}

function renderPrice() {
  const p = acct.config?.prices || {};
  $$("#interval button").forEach((b) => (b.hidden = !p[b.dataset.v]));
  if (!p[acct.interval]) acct.interval = Object.keys(p)[0] || "monthly";
  $$("#interval button").forEach((b) => b.classList.toggle("on", b.dataset.v === acct.interval));
  const cur = p[acct.interval];
  $("#priceAmount").textContent = cur ? money(cur) : "";
  $("#priceUnit").textContent = cur ? `/${cur.interval || (acct.interval === "yearly" ? "year" : "month")}` : "";
  let save = "";
  if (acct.interval === "yearly" && p.monthly && p.yearly) {
    const pct = Math.round(100 - (p.yearly.amount / (p.monthly.amount * 12)) * 100);
    if (pct > 0) save = `Save ${pct}% vs monthly`;
  }
  $("#priceSave").textContent = save;
}
$("#interval").addEventListener("change", () => { acct.interval = seg("interval"); renderPrice(); });

$("#subscribeBtn").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "Opening secure checkout…";
  const res = await api("/api/billing/checkout", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ interval: acct.interval }) });
  if (!res.ok) {
    btn.disabled = false;
    btn.textContent = "Subscribe";
    const m = $("#pricingMsg");
    m.textContent = await errorText(res);
    m.hidden = false;
    return;
  }
  location.href = (await res.json()).url; // Stripe-hosted checkout
});

$("#emailForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const m = $("#signinMsg");
  const email = $("#email").value.trim();
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  const { error } = await acct.sb.auth.signInWithOtp({ email, options: { emailRedirectTo: `${location.origin}/` } });
  btn.disabled = false;
  m.hidden = false;
  m.classList.toggle("bad", !!error);
  m.textContent = error ? error.message : `Check ${email} for a sign-in link. Open it in this browser, and your work here will be waiting.`;
});

$("#googleBtn").addEventListener("click", async () => {
  const { error } = await acct.sb.auth.signInWithOAuth({ provider: "google", options: { redirectTo: `${location.origin}/` } });
  if (error) { const m = $("#signinMsg"); m.hidden = false; m.classList.add("bad"); m.textContent = error.message; }
});

// Keep the user's image + settings across sign-in and checkout redirects.

const blobToDataURL = (blob) => new Promise((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(r.result);
  r.onerror = rej;
  r.readAsDataURL(blob);
});

async function savePending(step) {
  if (!state.file) return;
  try {
    localStorage.setItem(PENDING, JSON.stringify({ t: Date.now(), step, name: state.name, opts: options(),
      capColor: state.capColor, img: await blobToDataURL(state.file) }));
  } catch { /* storage full or disabled: the user just starts over */ }
}

function setSeg(id, v) { $$(`#${id} button`).forEach((b) => b.classList.toggle("on", b.dataset.v === String(v))); }

async function restorePending() {
  const raw = localStorage.getItem(PENDING);
  if (!raw) return false;
  localStorage.removeItem(PENDING);
  try {
    const p = JSON.parse(raw);
    if (Date.now() - p.t > 6 * 3600e3) return false;
    await prepare(await (await fetch(p.img)).blob(), `${p.name}.png`);
    const o = p.opts;
    setSeg("shape", o.shape); setSeg("mode", o.mode); setSeg("colors", o.colors);
    setSeg("baseShape", o.base_shape); setSeg("keyringPos", o.keyring_pos);
    $("#size").value = o.size; $("#border").value = o.border; $("#minFeature").value = o.min_feature;
    $("#hole").value = o.hole; $("#clearance").value = o.stem_clearance; $("#lowProfile").checked = o.low_profile !== false;
    state.capColor = p.capColor || null;
    syncLabels();
    goTo(Math.max(2, p.step || 2));
    return true;
  } catch { return false; }
}

function toast(text, bad = false) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.toggle("bad", bad);
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 5000);
}

(async function initAccounts() {
  try { acct.config = await (await fetch("/api/config")).json(); }
  catch { acct.config = { auth: null, billing: false, prices: {} }; }
  if (acct.config.auth) {
    try {
      const { createClient } = await import("https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/+esm");
      acct.sb = createClient(acct.config.auth.url, acct.config.auth.anon_key, { auth: { flowType: "pkce" } });
      acct.session = (await acct.sb.auth.getSession()).data.session;
      acct.sb.auth.onAuthStateChange((event, session) => {
        const was = acct.session?.user?.id;
        acct.session = session;
        if (session?.user?.id !== was) { $("#signinModal").close(); loadMe(); }
      });
    } catch {
      toast("Sign-in is temporarily unavailable.", true);
    }
  }
  await loadMe();
  const params = new URLSearchParams(location.search);
  const checkout = params.get("checkout");
  if (params.has("checkout") || params.has("code")) history.replaceState(null, "", location.pathname);
  await restorePending();
  if (checkout === "success") {
    await loadMe(true);
    if (acct.me?.pro) toast("Welcome to Pro! Downloads are unlocked.");
    else { toast("Payment received. Activating your plan…"); setTimeout(() => loadMe(true), 4000); }
  } else if (checkout === "cancel") {
    toast("Checkout canceled. You weren't charged.");
  }
})();
