// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 homerjatmoes. See LICENSE.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";

const $ = (id) => document.getElementById(id);
const state = { design: null, texts: {}, colors: {}, bodyColors: {}, previewAbort: null, timer: null, fitted: false, activeChip: null,
  series: { enabled: false, item: null, occurrence: -1, start: 1, end: 10, step: 1, pad: 0, columns: 0, gap: 5 } };

// ---------------------------------------------------------------- colour control
const HEX = /^#?([0-9a-f]{6})$/i;
const toHex = (r, g, b) => "#" + [r, g, b].map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0")).join("").toUpperCase();
const fromHex = (hex) => { const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };
const parseColor = (text) => {
  const t = text.trim();
  const m = t.match(HEX);
  if (m) return "#" + m[1].toUpperCase();
  const rgb = t.match(/^(?:rgb\s*\()?\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*\)?$/i);
  if (rgb && rgb.slice(1).every((v) => +v <= 255)) return toHex(+rgb[1], +rgb[2], +rgb[3]);
  return null;
};

function colorControl(initial, onChange) {
  const el = $("colorTpl").content.firstElementChild.cloneNode(true);
  const swatch = el.querySelector(".swatch"), hex = el.querySelector(".hex");
  const [r, g, b] = ["r", "g", "b"].map((c) => el.querySelector("." + c));
  const set = (color, from) => {
    if (from !== swatch) swatch.value = color.toLowerCase();
    if (from !== hex) { hex.value = color; hex.classList.remove("bad"); }
    const rgb = fromHex(color);
    [r, g, b].forEach((input, i) => { if (from !== input) input.value = rgb[i]; });
  };
  set(initial);
  swatch.addEventListener("input", () => { const c = swatch.value.toUpperCase(); set(c, swatch); onChange(c); });
  hex.addEventListener("input", () => {
    const c = parseColor(hex.value);
    hex.classList.toggle("bad", !c);
    if (c) { set(c, hex); onChange(c); }
  });
  hex.addEventListener("blur", () => { const c = parseColor(hex.value); if (c) hex.value = c; });
  [r, g, b].forEach((input) => input.addEventListener("input", () => {
    if ([r, g, b].some((i) => i.value === "")) return;
    const vals = [r, g, b].map((i) => Number(i.value));
    if (vals.some((v) => !Number.isInteger(v) || v < 0 || v > 255)) return;
    const c = toHex(...vals); set(c, input); onChange(c);
  }));
  el.setColor = (c) => set(c);
  return el;
}

// ---------------------------------------------------------------- 3D view
const view = $("view");
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
view.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x202328);
const camera = new THREE.PerspectiveCamera(40, 1, 0.5, 5000);
camera.up.set(0, 0, 1);
camera.position.set(0, -220, 180);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xffffff, 0x33363b, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.8);
sun.position.set(120, -160, 300);
scene.add(sun);
const grid = new THREE.GridHelper(400, 40, 0x3a3f46, 0x2b2f35);
grid.rotation.x = Math.PI / 2;
scene.add(grid);
const model = new THREE.Group();
scene.add(model);

function resize() {
  const { clientWidth: w, clientHeight: h } = view;
  renderer.setSize(w, h, false);
  camera.aspect = w / Math.max(1, h);
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(view);
resize();
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

const b64 = (s, Type) => { const bin = atob(s); const bytes = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i); return new Type(bytes.buffer); };

function showBodies(bodies) {
  model.children.forEach((m) => { m.geometry.dispose(); m.material.dispose(); });
  model.clear();
  for (const body of bodies) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(b64(body.positions, Float32Array), 3));
    geometry.setIndex(new THREE.BufferAttribute(b64(body.indices, Uint32Array), 1));
    const flat = geometry.toNonIndexed();
    flat.computeVertexNormals();
    geometry.dispose();
    const mesh = new THREE.Mesh(flat, new THREE.MeshStandardMaterial({ color: body.color, roughness: 0.6, metalness: 0.05 }));
    mesh.userData.id = body.id;
    model.add(mesh);
  }
  if (!state.fitted && bodies.length) {
    const box = new THREE.Box3().setFromObject(model);
    const centre = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length();
    controls.target.copy(centre);
    camera.position.copy(centre).add(new THREE.Vector3(0, -0.9, 0.75).multiplyScalar(size * 1.05));
    grid.position.set(Math.round(centre.x / 10) * 10, Math.round(centre.y / 10) * 10, 0);
    state.fitted = true;
  }
}

// ---------------------------------------------------------------- status
let statusTimer;
function status(text, kind = "") {
  const el = $("status");
  el.textContent = text;
  el.className = "status" + (text ? " show" : "") + (kind ? " " + kind : "");
  clearTimeout(statusTimer);
  if (text && kind !== "busy" && kind !== "error") statusTimer = setTimeout(() => status(""), 2500);
}

function showNotes(notes, skipped) {
  const list = [...notes, ...(skipped.length ? [`Not supported, left out: ${skipped.join(", ")}`] : [])];
  $("notesSection").hidden = list.length === 0;
  $("notes").innerHTML = "";
  list.forEach((n) => { const li = document.createElement("li"); li.textContent = n; $("notes").appendChild(li); });
}

// ---------------------------------------------------------------- loading
async function api(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function showDesign(data) {
  Object.assign(state, { design: data, texts: {}, colors: {}, fitted: false, activeChip: null });
  state.bodyColors = Object.fromEntries(data.bodies.map((b) => [b.id, b.color]));
  $("fileInfo").textContent = `${data.name} — ${data.filename}`;
  $("dropHint").hidden = true;
  $("exportBtn").disabled = false;
  state.series = { enabled: false, item: null, occurrence: -1, start: 1, end: 10, step: 1, pad: 0, columns: 0, gap: 5 };
  renderTexts();
  renderSeries(true);
  renderBodies();
  renderPalette();
  showNotes(data.notes, data.skipped);
  return refresh();
}

/** Saves a dropped or picked file in the library and opens it. */
async function load(file) {
  status("Saving to library…", "busy");
  try {
    const form = new FormData();
    form.append("file", file);
    form.append("open_now", "true");
    const data = await api("/api/library", { method: "POST", body: form });
    if (!data.created) status("Already in the library - opened the stored copy");
    closeLibrary();
    await showDesign(data.design);
    loadLibrary();
  } catch (err) {
    status(err.message, "error");
  }
}

async function openFromLibrary(id) {
  status("Opening…", "busy");
  try {
    const data = await api(`/api/library/${id}/open`, { method: "POST" });
    closeLibrary();
    await showDesign(data);
    loadLibrary();
  } catch (err) {
    status(err.message, "error");
  }
}

// ---------------------------------------------------------------- library
const lib = { items: [], selected: new Set(), replacing: null };
const STALE_DAYS = 90;
const DAY = 86400;

function ago(t) {
  if (!t) return "never";
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < DAY) return `${Math.floor(s / 3600)} h ago`;
  if (s < 30 * DAY) return `${Math.floor(s / DAY)} days ago`;
  return new Date(t * 1000).toLocaleDateString();
}
const fmtSize = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1048576).toFixed(1)} MB`);

async function loadLibrary() {
  try {
    const data = await api("/api/library");
    lib.items = data.designs;
    const ids = new Set(lib.items.map((d) => d.id));
    [...lib.selected].forEach((id) => { if (!ids.has(id)) lib.selected.delete(id); });
    $("libUsage").textContent = `${data.usage.count} design${data.usage.count === 1 ? "" : "s"} · ${fmtSize(data.usage.bytes)}`;
    renderLibrary();
  } catch (err) {
    status(err.message, "error");
  }
}

function sortedLibrary() {
  const q = $("libSearch").value.trim().toLowerCase();
  const items = lib.items.filter((d) => !q || [d.name, d.filename, d.note, d.project_name].some((v) => (v || "").toLowerCase().includes(q)));
  const used = (d) => d.last_used_at || d.uploaded_at;
  const by = {
    used: (a, b) => used(b) - used(a),
    stale: (a, b) => used(a) - used(b),
    name: (a, b) => a.name.localeCompare(b.name),
    uploaded: (a, b) => b.uploaded_at - a.uploaded_at,
    size: (a, b) => b.size - a.size,
  }[$("libSort").value];
  return items.sort(by);
}

function renderLibrary() {
  const host = $("libList");
  host.innerHTML = "";
  const items = sortedLibrary();
  $("libEmpty").hidden = lib.items.length !== 0;
  for (const d of items) {
    const row = document.createElement("div");
    row.className = "lib-row" + (state.design?.libraryId === d.id ? " current" : "");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = lib.selected.has(d.id);
    check.addEventListener("change", () => { check.checked ? lib.selected.add(d.id) : lib.selected.delete(d.id); updateSelection(); });
    const thumb = document.createElement("div");
    thumb.className = "lib-thumb";
    if (d.has_thumbnail) thumb.style.backgroundImage = `url(/api/library/${d.id}/thumbnail?v=${d.updated_at})`;
    else thumb.textContent = "▦";
    thumb.title = "Open";
    thumb.style.cursor = "pointer";
    thumb.addEventListener("click", () => openFromLibrary(d.id));

    const info = document.createElement("div");
    info.className = "lib-info";
    const name = document.createElement("input");
    name.className = "lib-name";
    name.value = d.name;
    name.title = "Click to rename";
    name.addEventListener("keydown", (e) => { if (e.key === "Enter") name.blur(); if (e.key === "Escape") { name.value = d.name; name.blur(); } });
    name.addEventListener("change", () => patchEntry(d.id, { name: name.value }));
    const meta = document.createElement("div");
    meta.className = "lib-meta";
    const unused = (Date.now() / 1000 - (d.last_used_at || d.uploaded_at)) / DAY;
    meta.textContent = `${d.filename} · ${fmtSize(d.size)} · uploaded ${ago(d.uploaded_at)}` + (d.updated_at - d.uploaded_at > 1 ? ` · replaced ${ago(d.updated_at)}` : "") +
      ` · last used ${ago(d.last_used_at)}` + (d.times_used ? ` (${d.times_used}×)` : "");
    if (unused >= STALE_DAYS) { const b = document.createElement("span"); b.className = "badge stale"; b.textContent = `unused ${Math.floor(unused)} days`; meta.appendChild(b); }
    else if (!d.times_used) { const b = document.createElement("span"); b.className = "badge new"; b.textContent = "never opened"; meta.appendChild(b); }
    const note = document.createElement("input");
    note.className = "lib-note";
    note.placeholder = "Add a note…";
    note.value = d.note || "";
    note.addEventListener("keydown", (e) => { if (e.key === "Enter") note.blur(); });
    note.addEventListener("change", () => patchEntry(d.id, { note: note.value }));
    info.append(name, meta, note);

    const actions = document.createElement("div");
    actions.className = "lib-actions";
    const button = (label, cls, fn, title) => { const b = document.createElement("button"); b.className = `btn small ${cls}`; b.textContent = label; if (title) b.title = title; b.addEventListener("click", fn); actions.appendChild(b); };
    button("Open", "primary", () => openFromLibrary(d.id));
    button("Replace…", "", () => { lib.replacing = d.id; $("replaceInput").click(); }, "Upload a newer version of this design; the name and note stay");
    button("Download", "", () => { location.href = `/api/library/${d.id}/download`; }, "Download the stored .lyl");
    button("Delete", "danger", () => deleteEntries([d.id]));
    row.append(check, thumb, info, actions);
    host.appendChild(row);
  }
  updateSelection();
}

function updateSelection() {
  const n = lib.selected.size;
  $("libDeleteSel").disabled = n === 0;
  $("libDeleteSel").textContent = n ? `Delete selected (${n})` : "Delete selected";
  const visible = sortedLibrary();
  $("libSelectAll").checked = visible.length > 0 && visible.every((d) => lib.selected.has(d.id));
}

async function patchEntry(id, body) {
  try {
    await api(`/api/library/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    await loadLibrary();
    status("Saved");
  } catch (err) {
    status(err.message, "error");
  }
}

async function deleteEntries(ids) {
  const names = ids.map((id) => lib.items.find((d) => d.id === id)?.name).filter(Boolean);
  const what = names.length === 1 ? `"${names[0]}"` : `${names.length} designs`;
  if (!confirm(`Delete ${what} from the library? The stored .lyl file${names.length === 1 ? " is" : "s are"} removed for good.`)) return;
  for (const id of ids) {
    try {
      await api(`/api/library/${id}`, { method: "DELETE" });
      lib.selected.delete(id);
      if (state.design?.libraryId === id) state.design.libraryId = null;
    } catch (err) {
      status(err.message, "error");
    }
  }
  status(`Deleted ${what}`);
  loadLibrary();
}

async function uploadMany(files) {
  let added = 0, dupes = 0, failed = [];
  for (const file of files) {
    status(`Uploading ${file.name}…`, "busy");
    const form = new FormData();
    form.append("file", file);
    form.append("open_now", "false");
    try {
      const data = await api("/api/library", { method: "POST", body: form });
      data.created ? added++ : dupes++;
    } catch (err) {
      failed.push(`${file.name}: ${err.message}`);
    }
  }
  await loadLibrary();
  const parts = [`${added} added`];
  if (dupes) parts.push(`${dupes} already in the library`);
  if (failed.length) status(`${parts.join(", ")}. Failed: ${failed.join("; ")}`, "error");
  else status(parts.join(", "));
}

function openLibrary() { $("library").hidden = false; loadLibrary(); }
function closeLibrary() { $("library").hidden = true; }

$("libraryBtn").addEventListener("click", () => ($("library").hidden ? openLibrary() : closeLibrary()));
$("libClose").addEventListener("click", closeLibrary);
$("library").addEventListener("click", (e) => { if (e.target === $("library") && state.design) closeLibrary(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("library").hidden && state.design) closeLibrary(); });
$("libUpload").addEventListener("change", (e) => { const files = [...e.target.files]; e.target.value = ""; if (files.length) uploadMany(files); });
$("libSearch").addEventListener("input", renderLibrary);
$("libSort").addEventListener("change", renderLibrary);
$("libSelectAll").addEventListener("change", (e) => {
  sortedLibrary().forEach((d) => (e.target.checked ? lib.selected.add(d.id) : lib.selected.delete(d.id)));
  renderLibrary();
});
$("libDeleteSel").addEventListener("click", () => deleteEntries([...lib.selected]));
$("replaceInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  const id = lib.replacing;
  lib.replacing = null;
  if (!file || !id) return;
  status("Replacing…", "busy");
  try {
    const form = new FormData();
    form.append("file", file);
    await api(`/api/library/${id}/file`, { method: "PUT", body: form });
    await loadLibrary();
    status("Replaced with the new version");
    if (state.design?.libraryId === id) openFromLibrary(id);
  } catch (err) {
    status(err.message, "error");
  }
});

function renderTexts() {
  const host = $("texts");
  host.innerHTML = "";
  const items = state.design.texts;
  $("textsSection").hidden = items.length === 0;
  for (const item of items) {
    const box = document.createElement("div");
    box.className = "text-item";
    const row = document.createElement("div");
    row.className = "row";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = item.name;
    row.appendChild(name);
    const pill = item.kind === "nametag" ? "all layers" : item.kind === "label" ? "fits the label" : "";
    if (pill) { const tag = document.createElement("span"); tag.className = "tag"; tag.textContent = pill; row.appendChild(tag); }
    const font = document.createElement("select");
    for (const f of state.design.fonts) { const o = new Option(f.name, f.id, false, f.id === item.font); font.add(o); }
    row.appendChild(font);
    box.appendChild(row);
    const area = document.createElement("textarea");
    area.value = item.text;
    area.rows = Math.max(1, item.text.split("\n").length);
    area.placeholder = "Text (Enter for a new line)";
    box.appendChild(area);
    let backArea = null;
    if (item.back !== null && item.back !== undefined) {
      const label = document.createElement("div");
      label.className = "sub-label";
      label.textContent = "Back of the tag (mirrored, sunk into the bottom layer)";
      box.appendChild(label);
      backArea = document.createElement("textarea");
      backArea.value = item.back;
      backArea.rows = Math.max(1, item.back.split("\n").length);
      backArea.maxLength = 200;
      backArea.placeholder = "Back text, up to 6 lines";
      box.appendChild(backArea);
    }
    if (item.curved) {
      area.disabled = font.disabled = true;
      const note = document.createElement("div"); note.className = "disabled-note"; note.textContent = "Curved text can't be rebuilt here yet.";
      box.appendChild(note);
    }
    const update = () => {
      state.texts[item.id] = { text: area.value, font: font.value, ...(backArea ? { back: backArea.value } : {}) };
      if (state.series.item === item.id) renderSeriesNumbers(false);
      if (backArea) backArea.rows = Math.min(6, Math.max(1, backArea.value.split("\n").length));
      area.rows = Math.min(8, Math.max(1, area.value.split("\n").length));
      schedule();
    };
    area.addEventListener("input", update);
    font.addEventListener("change", update);
    backArea?.addEventListener("input", update);
    host.appendChild(box);
  }
}

function renderBodies() {
  const host = $("bodies");
  host.innerHTML = "";
  const bodies = state.design.bodies;
  $("bodiesSection").hidden = bodies.length === 0;
  $("bodyCount").textContent = `${bodies.length} part${bodies.length === 1 ? "" : "s"}`;
  for (const body of bodies) {
    const row = document.createElement("div");
    row.className = "body-item";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = body.name;
    row.appendChild(name);
    const ctl = colorControl(state.bodyColors[body.id], (c) => { setBodyColor(body.id, c); renderPalette(); });
    ctl.dataset.body = body.id;
    row.appendChild(ctl);
    host.appendChild(row);
  }
}

function setBodyColor(id, color) {
  state.bodyColors[id] = color;
  state.colors[id] = color;
  model.children.forEach((m) => { if (m.userData.id === id) m.material.color.set(color); });
  schedule(true);
}

function renderPalette() {
  const host = $("palette");
  const groups = {};
  for (const b of state.design.bodies) (groups[state.bodyColors[b.id]] ??= []).push(b.id);
  const colors = Object.keys(groups);
  $("paletteSection").hidden = colors.length === 0;
  // keep an open editor while it is being used
  if (state.activeChip && document.activeElement?.closest?.(".pal-editor")) return;
  host.innerHTML = "";
  for (const color of colors) {
    const chip = document.createElement("button");
    chip.className = "pal-chip" + (state.activeChip?.color === color ? " active" : "");
    chip.innerHTML = `<i style="background:${color}"></i>${color} <span class="muted">×${groups[color].length}</span>`;
    chip.addEventListener("click", () => {
      state.activeChip = state.activeChip?.color === color ? null : { color, ids: groups[color] };
      renderPalette();
    });
    host.appendChild(chip);
  }
  if (state.activeChip) {
    const editor = document.createElement("div");
    editor.className = "pal-editor";
    const ids = state.activeChip.ids;
    editor.appendChild(colorControl(state.activeChip.color, (c) => {
      ids.forEach((id) => setBodyColor(id, c));
      state.activeChip.color = c;
      document.querySelectorAll("#bodies .color-ctl").forEach((el) => { if (ids.includes(el.dataset.body)) el.setColor(c); });
      const chip = host.querySelector(".pal-chip.active");
      if (chip) chip.innerHTML = `<i style="background:${c}"></i>${c} <span class="muted">×${ids.length}</span>`;
    }));
    host.appendChild(editor);
  }
}

// ---------------------------------------------------------------- numbered copies
const escapeHtml = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const currentText = (id) => {
  const edit = state.texts[id];
  if (edit && edit.text != null) return edit.text;
  return state.design.texts.find((t) => t.id === id)?.text ?? "";
};
const numbersIn = (text) => [...text.matchAll(/\d+/g)];

function renderSeries(reset) {
  const items = state.design.texts.filter((t) => !t.curved);
  $("seriesSection").hidden = items.length === 0;
  $("seriesOn").checked = state.series.enabled;
  $("seriesBody").hidden = !state.series.enabled;
  const select = $("seriesItem");
  select.innerHTML = "";
  for (const t of items) select.add(new Option(`${t.name}: ${currentText(t.id).split("\n")[0]}`, t.id));
  if (reset || !items.some((t) => t.id === state.series.item)) {
    // default to the first text that has a number in it
    state.series.item = (items.find((t) => numbersIn(currentText(t.id)).length) || items[0])?.id ?? null;
  }
  select.value = state.series.item ?? "";
  renderSeriesNumbers(true);
}

function renderSeriesNumbers(resetRange) {
  const host = $("seriesNumbers");
  host.innerHTML = "";
  const text = currentText(state.series.item);
  const found = numbersIn(text);
  if (!found.length) {
    host.innerHTML = `<span class="muted small">No number in "${escapeHtml(text)}". Add one to the text (for example S-1-01).</span>`;
    return;
  }
  let occ = state.series.occurrence < 0 || state.series.occurrence >= found.length ? found.length - 1 : state.series.occurrence;
  if (state.series.occurrence >= found.length) resetRange = true;
  state.series.occurrence = occ;
  found.forEach((m, i) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "num-chip" + (i === occ ? " active" : "");
    chip.innerHTML = escapeHtml(text.slice(0, m.index)).replace(/\n/g, " ") + `<b>${m[0]}</b>` + escapeHtml(text.slice(m.index + m[0].length)).replace(/\n/g, " ");
    chip.addEventListener("click", () => { state.series.occurrence = i; renderSeriesNumbers(true); schedule(); });
    host.appendChild(chip);
  });
  if (resetRange) {
    const m = found[occ];
    const start = parseInt(m[0], 10);
    Object.assign(state.series, { start, end: start + 9, step: 1, pad: m[0].length });
  }
  $("seriesStart").value = state.series.start;
  $("seriesEnd").value = state.series.end;
  $("seriesStep").value = state.series.step;
  $("seriesPad").value = state.series.pad;
  $("seriesCols").value = state.series.columns;
  $("seriesGap").value = state.series.gap;
  showSeriesSummary(null);
}

function seriesLabel(v) {
  const text = currentText(state.series.item);
  const m = numbersIn(text)[state.series.occurrence];
  if (!m) return text;
  return text.slice(0, m.index) + (v < 0 ? "-" : "") + String(Math.abs(v)).padStart(state.series.pad, "0") + text.slice(m.index + m[0].length);
}

function showSeriesSummary(info) {
  const el = $("seriesSummary");
  if (!state.series.enabled) { el.innerHTML = ""; return; }
  const { start, end } = state.series;
  const step = Math.max(1, Math.abs(state.series.step || 1));
  const count = Math.floor(Math.abs(end - start) / step) + 1;
  const dir = end >= start ? 1 : -1;
  const last = start + dir * step * (count - 1);
  let html = `<b>${count}</b> cop${count === 1 ? "y" : "ies"}: ${escapeHtml(seriesLabel(start).split("\n")[0])}` +
    (count > 1 ? ` … ${escapeHtml(seriesLabel(last).split("\n")[0])}` : "");
  if (count > 200) html += `<br><span class="err">The most is 200 copies.</span>`;
  if (info) {
    const big = info.width > 250 || info.depth > 250;
    html += `<br>Layout <span class="${big ? "big" : ""}">${info.width} × ${info.depth} mm</span> (${info.columns} × ${info.rows})`;
    if (big) html += `<br><span class="big">Larger than many beds - try more/fewer columns, a smaller gap, or split the range.</span>`;
  }
  el.innerHTML = html;
}

function seriesInput(id, key, parse) {
  $(id).addEventListener("input", () => {
    const v = parse($(id).value);
    if (Number.isFinite(v)) { state.series[key] = v; state.fitted = false; showSeriesSummary(null); schedule(); }
  });
}
seriesInput("seriesStart", "start", (v) => parseInt(v, 10));
seriesInput("seriesEnd", "end", (v) => parseInt(v, 10));
seriesInput("seriesStep", "step", (v) => Math.max(1, parseInt(v, 10)));
seriesInput("seriesPad", "pad", (v) => Math.min(12, Math.max(0, parseInt(v, 10))));
seriesInput("seriesCols", "columns", (v) => Math.max(0, parseInt(v, 10)));
seriesInput("seriesGap", "gap", (v) => Math.max(0, parseFloat(v)));
$("seriesOn").addEventListener("change", () => {
  state.series.enabled = $("seriesOn").checked;
  $("seriesBody").hidden = !state.series.enabled;
  state.fitted = false;   // re-frame the view around the copies
  showSeriesSummary(null);
  schedule();
});
$("seriesItem").addEventListener("change", () => {
  state.series.item = $("seriesItem").value;
  state.series.occurrence = -1;
  renderSeriesNumbers(true);
  schedule();
});

// ---------------------------------------------------------------- preview / export
const payload = () => ({ texts: state.texts, colors: state.colors, keepSize: $("keepSize").checked, series: state.series });

function schedule(colorOnly = false) {
  clearTimeout(state.timer);
  // colours are already shown live; only geometry changes need the server
  if (colorOnly) return;
  state.timer = setTimeout(refresh, 350);
}

async function updateExportName() {
  if (!state.design) return;
  try {
    const data = await api(`/api/designs/${state.design.id}/export-name`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload()) });
    $("exportBtn").title = `Saves as: ${data.name}`;
    $("exportName").textContent = data.name;
  } catch { /* the name is only a hint */ }
}

async function refresh() {
  if (!state.design) return;
  updateExportName();
  state.previewAbort?.abort();
  const abort = new AbortController();
  state.previewAbort = abort;
  status("Updating preview…", "busy");
  try {
    const res = await fetch(`/api/designs/${state.design.id}/preview`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload()), signal: abort.signal,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    showBodies(data.bodies);
    showNotes(data.notes, data.skipped);
    showSeriesSummary(data.series);
    status("");
  } catch (err) {
    if (err.name !== "AbortError") {
      status(err.message, "error");
      if (state.series.enabled) $("seriesSummary").innerHTML = `<span class="err">${escapeHtml(err.message)}</span>`;
    }
  }
}

// ---------------------------------------------------------------- export dialog
const NAME_OK = /^[\p{L}\p{N} .-]*$/u;
let suggestedName = "";

function checkExportName() {
  const value = $("exportFile").value;
  const bad = !NAME_OK.test(value);
  const empty = !value.trim();
  $("exportHint").classList.toggle("warn", bad || empty);
  $("exportHint").textContent = empty
    ? "Empty: the suggested name will be used."
    : bad
      ? "Characters other than letters, numbers, spaces, dots and dashes will be left out."
      : "Letters, numbers, spaces, dots and dashes. Other characters are left out.";
}

async function openExportDialog() {
  if (!state.design) return;
  suggestedName = "";
  try {
    const data = await api(`/api/designs/${state.design.id}/export-name`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload()) });
    suggestedName = data.name.replace(/\.3mf$/i, "");
  } catch { /* keep an empty suggestion */ }
  $("exportFile").value = suggestedName;
  checkExportName();
  $("exportDialog").hidden = false;
  $("exportFile").focus();
  $("exportFile").select();
}

function closeExportDialog() { $("exportDialog").hidden = true; }

async function doExport(filename) {
  closeExportDialog();
  status("Building 3MF…", "busy");
  try {
    const res = await fetch(`/api/designs/${state.design.id}/export`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...payload(), filename }),
    });
    if (!res.ok) { const data = await res.json().catch(() => ({})); throw new Error(data.detail || res.statusText); }
    const blob = await res.blob();
    const name = decodeURIComponent(res.headers.get("X-Export-Name") || "") || "design.3mf";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    status(`Saved ${name}`);
  } catch (err) {
    status(err.message, "error");
  }
}

$("exportBtn").addEventListener("click", openExportDialog);
$("exportFile").addEventListener("input", checkExportName);
$("exportReset").addEventListener("click", () => { $("exportFile").value = suggestedName; checkExportName(); $("exportFile").focus(); });
$("exportCancel").addEventListener("click", closeExportDialog);
$("exportForm").addEventListener("submit", (e) => { e.preventDefault(); doExport($("exportFile").value.trim()); });
$("exportDialog").addEventListener("click", (e) => { if (e.target === $("exportDialog")) closeExportDialog(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("exportDialog").hidden) closeExportDialog(); });

$("keepSize").addEventListener("change", () => schedule());
$("fileInput").addEventListener("change", (e) => { if (e.target.files[0]) load(e.target.files[0]); e.target.value = ""; });
const drop = $("dropHint");
["dragenter", "dragover"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); if (t === "drop" || e.target === document.documentElement) drop.classList.remove("over"); }));
document.addEventListener("drop", (e) => {
  const files = [...(e.dataTransfer?.files || [])];
  if (!files.length) return;
  if (!$("library").hidden || files.length > 1) { openLibrary(); uploadMany(files); } else load(files[0]);
});

// Start with the library when there is anything in it.
api("/api/library").then((data) => { if (data.designs.length) openLibrary(); }).catch(() => {});
