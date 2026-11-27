"use strict";

const PRESETS = [
  { id: "lilith", label: "Lilith", hex: "#c084fc" },
  { id: "vesper", label: "Vesper", hex: "#7aa2ff" },
  { id: "vira", label: "Vira", hex: "#5ee0a0" },
  { id: "nyx", label: "Nyx", hex: "#ff6b8a" },
  { id: "viora", label: "Viora", hex: "#f3efe6" },
  { id: "crimson", label: "Crimson", hex: "#e24b6a" },
  { id: "gold", label: "Gold", hex: "#e3c56b" },
  { id: "amber", label: "Amber", hex: "#f0a05a" },
  { id: "ice", label: "Ice", hex: "#7fd4e8" },
  { id: "rose", label: "Rose", hex: "#ff8ec4" },
];
const HEX_COLOR = /^#[0-9a-fA-F]{6}$/;
const SVG_NS = "http://www.w3.org/2000/svg";
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;

const svg = document.getElementById("board");
const world = document.getElementById("world");
const statusEl = document.getElementById("status");
const titleEl = document.getElementById("title");
const mapMenuBtn = document.getElementById("map-menu-btn");
const mapMenu = document.getElementById("map-menu");

let map = null;
let mapRevision = "";
let maps = [];
let catalog = { folders: [], maps: [] };
let selectedId = null;
let brush = "vesper";
let dirtyFlag = false;
let drag = null;
let editor = null;
let lastTap = null;

function el(name, attrs) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, String(value));
  return node;
}

const MIN_W = 156;
const MAX_W = 268;
const TEXT_X = 32;
const PAD_R = 16;
const LINE_H = 20;
const MIN_H = 52;

const MAX_LINES = 12;

function cleanLabel(value) {
  const raw = String(value || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const lines = raw.split("\n").map((line) => line.replace(/[ \t]+/g, " ").trim());
  while (lines.length && lines[0] === "") lines.shift();
  while (lines.length && lines[lines.length - 1] === "") lines.pop();
  return lines.join("\n");
}

let textProbe = null;

function textBox() {
  if (textProbe) return textProbe;
  textProbe = document.createElement("div");
  textProbe.className = "node-label";
  textProbe.style.position = "absolute";
  textProbe.style.left = "-10000px";
  textProbe.style.top = "0";
  textProbe.style.visibility = "hidden";
  textProbe.style.pointerEvents = "none";
  document.body.append(textProbe);
  return textProbe;
}

function layoutText(value) {
  const raw = String(value || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const keepTail = raw.endsWith("\n");
  const lines = raw.split("\n").map((line) => line.replace(/[ \t]+/g, " ").trim());
  while (lines.length && lines[0] === "") lines.shift();
  if (!keepTail) {
    while (lines.length && lines[lines.length - 1] === "") lines.pop();
  }
  return lines.join("\n") || " ";
}

function nodeBox(text, fileCount) {
  const raw = layoutText(text);
  const gutter = fileCount ? 22 : 0;
  const probe = textBox();
  probe.style.whiteSpace = "nowrap";
  probe.style.width = "max-content";
  let widest = 0;
  for (const line of raw.split("\n")) {
    probe.textContent = line || " ";
    widest = Math.max(widest, probe.scrollWidth);
  }
  const natural = Math.ceil(widest + TEXT_X + PAD_R + gutter);
  const width = Math.max(MIN_W, Math.min(MAX_W, natural));
  const inner = Math.max(48, width - TEXT_X - PAD_R - gutter);
  probe.style.whiteSpace = "pre-wrap";
  probe.style.width = `${inner}px`;
  probe.textContent = raw;
  const block = Math.max(LINE_H, probe.scrollHeight);
  const height = Math.max(MIN_H, block + 32);
  return { width, height, inner, textX: TEXT_X, lineH: LINE_H, block, raw };
}

function nodeLabel(node) {
  if (editor && editor.id === node.id) return editor.input.value;
  return node.text;
}

function appendUrlText(parent, text) {
  const pattern = /https?:\/\/[^\s<>"']+/gi;
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    const raw = match[0];
    const index = match.index;
    let href = raw;
    while (href.length > "https://".length && /[),.;:!?]$/.test(href)) href = href.slice(0, -1);
    if (!/^https?:\/\//i.test(href)) {
      if (index > cursor) parent.append(document.createTextNode(text.slice(cursor, index)));
      parent.append(document.createTextNode(raw));
      cursor = index + raw.length;
      continue;
    }
    if (index > cursor) parent.append(document.createTextNode(text.slice(cursor, index)));
    const link = document.createElementNS("http://www.w3.org/1999/xhtml", "a");
    link.setAttribute("class", "node-link");
    link.setAttribute("href", href);
    link.setAttribute("target", "_blank");
    link.setAttribute("rel", "noopener noreferrer");
    link.textContent = href;
    link.addEventListener("click", (event) => event.preventDefault());
    parent.append(link);
    const tail = raw.slice(href.length);
    if (tail) parent.append(document.createTextNode(tail));
    cursor = index + raw.length;
  }
  if (cursor < text.length) parent.append(document.createTextNode(text.slice(cursor)));
}

function findNode(id) {
  return map.nodes.find((node) => node.id === id) || null;
}

function setStatus(text, kind) {
  statusEl.textContent = text;
  statusEl.dataset.kind = kind || "";
}

function markDirty() {
  dirtyFlag = true;
  setStatus("Unsaved", "dirty");
  document.getElementById("save").classList.add("dirty");
}

function markClean(text) {
  dirtyFlag = false;
  setStatus(text || "Saved", "ok");
  document.getElementById("save").classList.remove("dirty");
}

async function api(path, options) {
  const opts = options || {};
  const response = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (response.ok) {
    const revision = response.headers.get("X-LewdMind-Revision");
    if (revision) mapRevision = revision;
  }
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function edgePoint(from, toward, halfW, halfH) {
  const dx = toward.x - from.x;
  const dy = toward.y - from.y;
  if (dx === 0 && dy === 0) return { x: from.x, y: from.y };
  const scale = 1 / Math.max(Math.abs(dx) / halfW, Math.abs(dy) / halfH);
  return { x: from.x + dx * scale, y: from.y + dy * scale };
}

function curve(a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 1;
  const bend = Math.min(28, len * 0.12);
  const mx = (a.x + b.x) / 2 + (-dy / len) * bend;
  const my = (a.y + b.y) / 2 + (dx / len) * bend;
  return `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
}

function colorHex(color) {
  const found = PRESETS.find((item) => item.id === color);
  if (found) return found.hex;
  return HEX_COLOR.test(color || "") ? color.toLowerCase() : "#f3efe6";
}

function shade(hex) {
  const value = parseInt(hex.slice(1), 16);
  const channels = [(value >> 16) & 255, (value >> 8) & 255, value & 255];
  const base = [16, 12, 20];
  const mixed = channels.map((channel, index) => Math.round(channel * 0.3 + base[index] * 0.7));
  return `rgb(${mixed.join(", ")})`;
}

function paintColors() {
  const dot = document.getElementById("color-dot");
  if (dot) dot.style.background = colorHex(brush);
  for (const button of document.querySelectorAll("#palette-grid .swatch")) {
    button.classList.toggle("on", button.dataset.color === brush);
  }
}

function render() {
  world.replaceChildren();
  const byId = Object.fromEntries(map.nodes.map((node) => [node.id, node]));
  for (const node of map.nodes) {
    if (!node.parent || !byId[node.parent]) continue;
    const parent = byId[node.parent];
    const parentBox = nodeBox(parent.text, (parent.files || []).length);
    const childBox = nodeBox(node.text, (node.files || []).length);
    const start = edgePoint(parent, node, parentBox.width / 2, parentBox.height / 2);
    const end = edgePoint(node, parent, childBox.width / 2, childBox.height / 2);
    const ink = colorHex(node.color);
    world.append(el("path", { d: curve(start, end), class: "link", stroke: ink }));
  }
  const ordered = map.nodes.slice().sort((a, b) => Number(a.id === selectedId) - Number(b.id === selectedId));
  for (const node of ordered) {
    const count = (node.files || []).length;
    const box = nodeBox(nodeLabel(node), count);
    const { width, height } = box;
    let groupClass = "node";
    if (node.id === selectedId) groupClass += " selected";
    if (drag && drag.hover === node.id) groupClass += " drop-target";
    const group = el("g", {
      class: groupClass,
      transform: `translate(${node.x - width / 2} ${node.y - height / 2})`,
    });
    const ink = colorHex(node.color);
    group.dataset.id = node.id;
    group.append(el("rect", {
      width, height, rx: 14, class: "card", fill: shade(ink), stroke: ink,
    }));
    const textTop = (height - box.block) / 2;
    group.append(el("circle", { cx: 18, cy: textTop + box.lineH / 2, r: 4.5, class: "gem", fill: ink }));
    const editing = editor && editor.id === node.id;
    if (!editing) {
      const holder = el("foreignObject", {
        x: box.textX,
        y: (height - box.block) / 2,
        width: box.inner,
        height: box.block,
      });
      const label = document.createElementNS("http://www.w3.org/1999/xhtml", "div");
      label.setAttribute("class", "node-label");
      if (node.link) {
        const link = document.createElementNS("http://www.w3.org/1999/xhtml", "a");
        link.setAttribute("class", "node-label node-link");
        link.setAttribute("href", node.link);
        link.textContent = box.raw;
        link.addEventListener("click", (event) => event.preventDefault());
        holder.append(link);
      } else {
        appendUrlText(label, box.raw);
        holder.append(label);
      }
      group.append(holder);
    }
    if (count) {
      const badge = el("text", { x: width - 12, y: 16, class: "badge" });
      badge.textContent = String(count);
      group.append(badge);
    }
    world.append(group);
  }
  const { x, y, zoom } = map.viewport;
  world.setAttribute("transform", `translate(${x} ${y}) scale(${zoom})`);
  paintColors();
  if (editor) placeEditor();
  renderFileTray();
}

function isDefaultView(view) {
  if (!view) return true;
  return Math.abs(view.x) < 0.01 && Math.abs(view.y) < 0.01 && Math.abs(view.zoom - 1) < 0.01;
}

function fit(makeDirty) {
  const rect = svg.getBoundingClientRect();
  if (!map || rect.width < 40 || rect.height < 40) return false;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const node of map.nodes) {
    const box = nodeBox(node.text, (node.files || []).length);
    minX = Math.min(minX, node.x - box.width / 2);
    maxX = Math.max(maxX, node.x + box.width / 2);
    minY = Math.min(minY, node.y - box.height / 2);
    maxY = Math.max(maxY, node.y + box.height / 2);
  }
  const boundsW = Math.max(40, maxX - minX);
  const boundsH = Math.max(40, maxY - minY);
  const zoom = clamp(Math.min((rect.width - 120) / boundsW, (rect.height - 120) / boundsH), 0.35, 1.6);
  map.viewport = {
    zoom,
    x: rect.width / 2 - ((minX + maxX) / 2) * zoom,
    y: rect.height / 2 - ((minY + maxY) / 2) * zoom,
  };
  render();
  if (makeDirty) markDirty();
  return true;
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function zoomBy(factor) {
  if (!map) return;
  const rect = svg.getBoundingClientRect();
  const sx = rect.width / 2;
  const sy = rect.height / 2;
  const { x, y, zoom } = map.viewport;
  const next = clamp(zoom * factor, 0.35, 2.2);
  const worldX = (sx - x) / zoom;
  const worldY = (sy - y) / zoom;
  map.viewport = { zoom: next, x: sx - worldX * next, y: sy - worldY * next };
  render();
  markDirty();
}

function viewCenter() {
  const rect = svg.getBoundingClientRect();
  const { x, y, zoom } = map.viewport;
  return { x: (rect.width / 2 - x) / zoom, y: (rect.height / 2 - y) / zoom };
}

function freshId() {
  let id;
  do {
    id = "n" + Math.random().toString(36).slice(2, 8);
  } while (!ID_RE.test(id) || findNode(id));
  return id;
}

function addNode() {
  if (!map) return;
  closeEditor(true);
  const parent = findNode(selectedId);
  let x;
  let y;
  if (parent) {
    const siblings = map.nodes.filter((node) => node.parent === parent.id).length;
    const angle = -Math.PI / 2 + siblings * 0.62;
    x = parent.x + Math.cos(angle) * 230;
    y = parent.y + Math.sin(angle) * 170;
  } else {
    const center = viewCenter();
    x = center.x;
    y = center.y;
  }
  const node = {
    id: freshId(),
    text: "New thought",
    x: Math.round(x),
    y: Math.round(y),
    color: brush,
    parent: parent ? parent.id : null,
    files: [],
    link: "",
  };
  map.nodes.push(node);
  selectedId = node.id;
  markDirty();
  render();
  openEditor(node.id);
}

function deleteSelected() {
  if (!selectedId || editor) return;
  if (map.nodes.length === 1) {
    setStatus("Keep at least one node", "err");
    return;
  }
  const target = findNode(selectedId);
  if (!target) return;
  const label = target.text || "this node";
  const confirmed = window.confirm(`Delete node "${label}"?`);
  if (!confirmed) return;
  for (const node of map.nodes) {
    if (node.parent === target.id) node.parent = target.parent;
  }
  map.nodes = map.nodes.filter((node) => node.id !== target.id);
  selectedId = target.parent;
  markDirty();
  render();
}

function setBrush(color, applyToNode) {
  brush = color;
  if (applyToNode && selectedId) {
    const node = findNode(selectedId);
    if (node && node.color !== color) {
      node.color = color;
      markDirty();
    }
  }
  render();
}

function openEditor(id) {
  closeEditor(false);
  const node = findNode(id);
  if (!node) return;
  selectedId = id;
  brush = node.color;
  const input = document.createElement("textarea");
  input.className = "node-edit";
  input.maxLength = 400;
  input.rows = 1;
  input.wrap = "soft";
  input.value = node.text;
  input.spellcheck = false;
  input.setAttribute("aria-label", "Node text");
  document.body.append(input);
  editor = { id, input, origin: node.text };
  placeEditor();
  input.focus();
  const end = input.value.length;
  input.setSelectionRange(end, end);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      closeEditor(true);
      return;
    }
    if (event.key === "Enter") {
      if (input.value.split("\n").length >= MAX_LINES) {
        event.preventDefault();
        setStatus("12 lines at most", "err");
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      closeEditor(false);
    }
  });
  input.addEventListener("input", () => render());
  input.addEventListener("blur", () => closeEditor(true));
  render();
}

function placeEditor() {
  if (!editor) return;
  const node = findNode(editor.id);
  if (!node) return;
  const rect = svg.getBoundingClientRect();
  const { x, y, zoom } = map.viewport;
  const box = nodeBox(editor.input.value, (node.files || []).length);
  const worldLeft = node.x - box.width / 2 + box.textX;
  const worldTop = node.y - box.height / 2 + (box.height - box.block) / 2;
  editor.input.style.left = `${rect.left + worldLeft * zoom + x}px`;
  editor.input.style.top = `${rect.top + worldTop * zoom + y}px`;
  editor.input.style.width = `${Math.max(48, box.inner * zoom)}px`;
  editor.input.style.height = `${Math.max(box.lineH, box.block * zoom)}px`;
  editor.input.style.fontSize = `${15 * zoom}px`;
  editor.input.style.lineHeight = `${box.lineH * zoom}px`;
}

function closeEditor(commit) {
  if (!editor) return;
  const { id, input, origin } = editor;
  editor = null;
  const node = findNode(id);
  if (commit && node) {
    let next = cleanLabel(input.value);
    const lines = next ? next.split("\n") : [];
    if (lines.length > MAX_LINES) {
      next = lines.slice(0, MAX_LINES).join("\n");
      setStatus("Kept the first 12 lines", "err");
    }
    if (next.length > 400) {
      next = cleanLabel(next.slice(0, 400));
      setStatus("Kept the first 400 characters", "err");
    }
    if (next !== origin) {
      node.text = next;
      markDirty();
    }
  }
  input.remove();
  render();
}

function roundMap() {
  map.viewport.x = Math.round(map.viewport.x * 100) / 100;
  map.viewport.y = Math.round(map.viewport.y * 100) / 100;
  map.viewport.zoom = Math.round(map.viewport.zoom * 1000) / 1000;
  for (const node of map.nodes) {
    node.x = Math.round(node.x * 100) / 100;
    node.y = Math.round(node.y * 100) / 100;
  }
}

async function saveMap() {
  closeEditor(true);
  const title = titleEl.value.replace(/\s+/g, " ").trim();
  if (!title) {
    setStatus("Title is required", "err");
    return;
  }
  map.title = title;
  roundMap();
  const headers = {};
  if (mapRevision) headers["X-LewdMind-Base"] = mapRevision;
  const saved = await api(`/api/maps/${encodeURIComponent(map.id)}`, {
    method: "PUT",
    headers,
    body: JSON.stringify(map),
  });
  map = saved;
  titleEl.value = map.title;
  markClean("Saved");
  await refreshList();
  setChosenMap(map.id);
}

function mapRowLabel(row) {
  return row.error ? `${row.id} (unreadable)` : row.title;
}

function closeMapMenu() {
  mapMenu.hidden = true;
  mapMenuBtn.setAttribute("aria-expanded", "false");
}

function setChosenMap(id) {
  const row = maps.find((item) => item.id === id);
  mapMenuBtn.dataset.id = id || "";
  mapMenuBtn.textContent = row ? mapRowLabel(row) : (id || "Map");
  for (const item of mapMenu.querySelectorAll("[role='option']")) {
    item.setAttribute("aria-selected", item.dataset.map === id ? "true" : "false");
  }
}

function chooseMap(id) {
  closeMapMenu();
  openMap(id, false).then((opened) => {
    if (opened) enterEditor(id);
    else if (map) setChosenMap(map.id);
  }).catch((error) => {
    if (map) setChosenMap(map.id);
    setStatus(error.message, "err");
  });
}

async function refreshList() {
  const payload = await api("/api/maps");
  maps = payload.maps;
  mapMenu.replaceChildren();
  for (const row of maps) {
    const item = document.createElement("li");
    item.setAttribute("role", "option");
    item.dataset.map = row.id;
    item.tabIndex = -1;
    item.textContent = mapRowLabel(row);
    if (row.error) item.setAttribute("aria-disabled", "true");
    item.addEventListener("click", () => {
      if (row.error) return;
      chooseMap(row.id);
    });
    mapMenu.append(item);
  }
  if (map) setChosenMap(map.id);
}

async function openMap(id, force) {
  closeEditor(false);
  if (!force && dirtyFlag && map && map.id !== id) {
    const discard = window.confirm("Discard unsaved changes on this map?");
    if (!discard) {
      setChosenMap(map.id);
      return false;
    }
  }
  map = await api(`/api/maps/${encodeURIComponent(id)}`);
  selectedId = map.nodes[0] ? map.nodes[0].id : null;
  brush = (findNode(selectedId) || { color: "vesper" }).color;
  titleEl.value = map.title;
  dirtyFlag = false;
  document.getElementById("save").classList.remove("dirty");
  const shouldFit = isDefaultView(map.viewport);
  render();
  if (shouldFit && !fit(false)) requestAnimationFrame(() => fit(false));
  markClean("Loaded");
  setChosenMap(id);
  return true;
}

function slug(title) {
  const base = title.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return (base || "map").slice(0, 64);
}

function freeId(base) {
  let id = base || "map";
  if (!maps.some((row) => row.id === id)) return id;
  for (let index = 2; index < 100; index += 1) {
    const next = `${id.slice(0, 60)}-${index}`;
    if (!maps.some((row) => row.id === next)) return next;
  }
  return id;
}

function buildColors() {
  const box = document.getElementById("colors");
  const button = document.createElement("button");
  button.type = "button";
  button.id = "color-btn";
  button.className = "swatch";
  button.title = "Colors";
  button.setAttribute("aria-label", "Colors");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-controls", "palette");
  const dot = document.createElement("span");
  dot.id = "color-dot";
  dot.className = "dot";
  button.append(dot);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    if (palette.hidden) showPalette(button);
    else hidePalette();
  });
  box.append(button);
  const grid = document.getElementById("palette-grid");
  for (const color of PRESETS) {
    const swatch = document.createElement("button");
    swatch.type = "button";
    swatch.className = "swatch";
    swatch.dataset.color = color.id;
    swatch.title = color.label;
    swatch.setAttribute("aria-label", color.label);
    const mark = document.createElement("span");
    mark.className = "dot";
    mark.style.background = color.hex;
    swatch.append(mark);
    swatch.addEventListener("click", () => {
      setBrush(color.id, true);
      hidePalette();
    });
    grid.append(swatch);
  }
  paintColors();
}

function isInside(nodeId, ancestorId) {
  let cursor = nodeId;
  const seen = new Set();
  while (cursor) {
    if (cursor === ancestorId) return true;
    if (seen.has(cursor)) return true;
    seen.add(cursor);
    const node = findNode(cursor);
    cursor = node ? node.parent : null;
  }
  return false;
}

function subtreeIds(rootId) {
  const children = new Map();
  for (const node of map.nodes) {
    if (!node.parent) continue;
    const list = children.get(node.parent) || [];
    list.push(node.id);
    children.set(node.parent, list);
  }
  const ids = [];
  const stack = [rootId];
  const seen = new Set();
  while (stack.length) {
    const id = stack.pop();
    if (seen.has(id)) continue;
    seen.add(id);
    ids.push(id);
    for (const child of children.get(id) || []) stack.push(child);
  }
  return ids;
}

function shiftSubtree(root, x, y) {
  const dx = x - root.x;
  const dy = y - root.y;
  if (!dx && !dy) return;
  for (const id of subtreeIds(root.id)) {
    const node = findNode(id);
    node.x = clamp(node.x + dx, -20000, 20000);
    node.y = clamp(node.y + dy, -20000, 20000);
  }
}

function parentUnderPointer(event, draggedId) {
  const rect = svg.getBoundingClientRect();
  const { x, y, zoom } = map.viewport;
  const wx = (event.clientX - rect.left - x) / zoom;
  const wy = (event.clientY - rect.top - y) / zoom;
  const ordered = map.nodes.slice().sort((a, b) => Number(a.id === selectedId) - Number(b.id === selectedId));
  let best = null;
  for (const node of ordered) {
    if (isInside(node.id, draggedId)) continue;
    const box = nodeBox(node.text, (node.files || []).length);
    if (Math.abs(wx - node.x) <= box.width / 2 && Math.abs(wy - node.y) <= box.height / 2) best = node.id;
  }
  if (!best) return { id: null, blocked: false };
  if (isInside(best, draggedId)) return { id: null, blocked: true };
  const dragged = findNode(draggedId);
  if (dragged && dragged.parent === best) return { id: null, blocked: false };
  return { id: best, blocked: false };
}

function parkBeside(node, parent) {
  const distance = Math.hypot(node.x - parent.x, node.y - parent.y);
  if (distance >= 170) return;
  const siblings = map.nodes.filter((item) => item.parent === parent.id && item.id !== node.id).length;
  const angle = -Math.PI / 2 + siblings * 0.62;
  const nx = clamp(Math.round(parent.x + Math.cos(angle) * 230), -20000, 20000);
  const ny = clamp(Math.round(parent.y + Math.sin(angle) * 170), -20000, 20000);
  shiftSubtree(node, nx, ny);
}

function nodeFromEvent(event) {
  const target = event.target && event.target.closest ? event.target.closest("[data-id]") : null;
  return target ? target.dataset.id : null;
}

svg.addEventListener("pointerdown", (event) => {
  hideMenu();
  hidePalette();
  if (event.button !== 0 || !map) return;
  const id = nodeFromEvent(event);
  if (editor && (!id || id !== editor.id)) closeEditor(true);
  try {
    svg.setPointerCapture(event.pointerId);
  } catch (_err) {
    // Untrusted pointer events cannot capture. Drag still follows the move events.
  }
  if (id) {
    const node = findNode(id);
    selectedId = id;
    brush = node.color;
    const linkEl = event.target.closest && event.target.closest(".node-link");
    drag = {
      kind: "node",
      id,
      px: event.clientX,
      py: event.clientY,
      origins: subtreeIds(id).map((itemId) => {
        const item = findNode(itemId);
        return { id: itemId, x: item.x, y: item.y };
      }),
      moved: false,
      travel: 0,
      hover: null,
      blocked: false,
      onLink: Boolean(linkEl),
      linkHref: linkEl ? (linkEl.getAttribute("href") || "") : "",
    };
    render();
  } else {
    drag = {
      kind: "pan",
      px: event.clientX,
      py: event.clientY,
      ox: map.viewport.x,
      oy: map.viewport.y,
      moved: false,
    };
    svg.classList.add("panning");
  }
});

svg.addEventListener("pointermove", (event) => {
  if (!drag) return;
  const dx = event.clientX - drag.px;
  const dy = event.clientY - drag.py;
  drag.travel = Math.hypot(dx, dy);
  if (drag.travel > 3) drag.moved = true;
  if (!drag.moved) return;
  if (drag.kind === "pan") {
    map.viewport.x = drag.ox + dx;
    map.viewport.y = drag.oy + dy;
  } else {
    let worldDx = dx / map.viewport.zoom;
    let worldDy = dy / map.viewport.zoom;
    for (const origin of drag.origins) {
      worldDx = clamp(worldDx, -20000 - origin.x, 20000 - origin.x);
      worldDy = clamp(worldDy, -20000 - origin.y, 20000 - origin.y);
    }
    for (const origin of drag.origins) {
      const item = findNode(origin.id);
      item.x = origin.x + worldDx;
      item.y = origin.y + worldDy;
    }
    const next = parentUnderPointer(event, drag.id);
    if (next.id !== drag.hover || next.blocked !== drag.blocked) {
      drag.hover = next.id;
      drag.blocked = next.blocked;
      if (next.id) {
        const label = findNode(next.id).text || "node";
        setStatus(`Release to place under "${label}"`, "dirty");
      } else if (next.blocked) {
        setStatus("Cannot place a node under its own child", "err");
      } else {
        setStatus("Unsaved", "dirty");
      }
    }
    svg.classList.toggle("panning", Boolean(drag.hover));
  }
  render();
});

function endDrag() {
  if (!drag) return;
  const finished = drag;
  drag = null;
  svg.classList.remove("panning");
  if (finished.kind === "node" && finished.moved && finished.hover) {
    const node = findNode(finished.id);
    const parent = findNode(finished.hover);
    if (node && parent && node.parent !== parent.id && !isInside(parent.id, node.id)) {
      node.parent = parent.id;
      parkBeside(node, parent);
      markDirty();
      render();
      setStatus(`Placed under "${parent.text || "node"}". Save to keep it.`, "dirty");
      return;
    }
  }
  if (finished.moved) markDirty();
  render();
  if (finished.kind === "node" && finished.blocked) {
    setStatus("Cannot place a node under its own child", "err");
  }
  if (finished.kind === "node" && finished.travel < 10) {
    const now = performance.now();
    if (lastTap && lastTap.id === finished.id && now - lastTap.time < 450) {
      const tapped = finished.id;
      lastTap = null;
      setTimeout(() => {
        if (!drag && map && findNode(tapped)) openEditor(tapped);
      }, 0);
    } else if (finished.onLink && finished.linkHref) {
      lastTap = { id: finished.id, time: now };
      if (/^https?:\/\//i.test(finished.linkHref)) {
        window.open(finished.linkHref, "_blank", "noopener,noreferrer");
      } else if (/^obsidian:\/\//i.test(finished.linkHref)) {
        window.location.assign(finished.linkHref);
      }
    } else {
      lastTap = { id: finished.id, time: now };
    }
  } else {
    lastTap = null;
  }
}

svg.addEventListener("pointerup", endDrag);
svg.addEventListener("pointercancel", endDrag);

svg.addEventListener("dblclick", (event) => {
  const id = nodeFromEvent(event);
  if (!id) return;
  event.preventDefault();
  openEditor(id);
});

svg.addEventListener("dragover", (event) => {
  if (!map || !event.dataTransfer) return;
  event.preventDefault();
});

svg.addEventListener("drop", (event) => {
  if (!map || !event.dataTransfer) return;
  const files = event.dataTransfer.files;
  if (!files || !files.length) return;
  event.preventDefault();
  event.stopPropagation();
  const id = nodeFromEvent(event) || selectedId;
  if (!id) {
    setStatus("Drop the file on a node", "err");
    return;
  }
  selectedId = id;
  attachFiles(id, files).catch((error) => setStatus(error.message, "err"));
});

window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => event.preventDefault());

svg.addEventListener("wheel", (event) => {
  if (!map) return;
  event.preventDefault();
  const rect = svg.getBoundingClientRect();
  const sx = event.clientX - rect.left;
  const sy = event.clientY - rect.top;
  const { x, y, zoom } = map.viewport;
  const next = clamp(zoom * (event.deltaY < 0 ? 1.08 : 1 / 1.08), 0.35, 2.2);
  const worldX = (sx - x) / zoom;
  const worldY = (sy - y) / zoom;
  map.viewport = { zoom: next, x: sx - worldX * next, y: sy - worldY * next };
  render();
  markDirty();
}, { passive: false });

document.getElementById("add").addEventListener("click", () => addNode());
document.getElementById("delete").addEventListener("click", () => deleteSelected());
function cardHalf(node) {
  const box = nodeBox(node.text, (node.files || []).length);
  return { w: box.width / 2, h: box.height / 2 };
}

function positionsChanged(before) {
  return map.nodes.some((node) => {
    const prior = before.get(node.id);
    return !prior || prior.x !== node.x || prior.y !== node.y;
  });
}

function tidyMap() {
  if (!map || map.nodes.length < 2) return;
  closeEditor(true);
  const before = new Map(map.nodes.map((node) => [node.id, { x: node.x, y: node.y }]));
  const halves = new Map(map.nodes.map((node) => [node.id, cardHalf(node)]));
  const gap = 28;
  for (let pass = 0; pass < 60; pass += 1) {
    let moved = false;
    const nodes = map.nodes;
    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = nodes[i];
        const b = nodes[j];
        const ha = halves.get(a.id);
        const hb = halves.get(b.id);
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const penX = ha.w + hb.w + gap - Math.abs(dx);
        const penY = ha.h + hb.h + gap - Math.abs(dy);
        if (penX <= 0 || penY <= 0) continue;
        let shiftX = 0;
        let shiftY = 0;
        if (Math.abs(dx) >= Math.abs(dy)) {
          const sign = dx === 0 ? (a.id < b.id ? -1 : 1) : Math.sign(dx);
          shiftX = sign * penX / 2;
        } else {
          const sign = dy === 0 ? (a.id < b.id ? -1 : 1) : Math.sign(dy);
          shiftY = sign * penY / 2;
        }
        a.x = clamp(a.x - shiftX, -20000, 20000);
        a.y = clamp(a.y - shiftY, -20000, 20000);
        b.x = clamp(b.x + shiftX, -20000, 20000);
        b.y = clamp(b.y + shiftY, -20000, 20000);
        moved = true;
      }
    }
    if (!moved) break;
  }
  if (!positionsChanged(before)) {
    setStatus("Spacing already fits", "ok");
    return;
  }
  markDirty();
  render();
  setStatus("Spaced the nodes. Save to keep it.", "dirty");
}

document.getElementById("fit").addEventListener("click", () => fit(true));
document.getElementById("tidy").addEventListener("click", () => tidyMap());
document.getElementById("zoom-in").addEventListener("click", () => zoomBy(1.12));
document.getElementById("zoom-out").addEventListener("click", () => zoomBy(1 / 1.12));
document.getElementById("attach").addEventListener("click", () => {
  if (!selectedId) {
    setStatus("Select a node", "err");
    return;
  }
  document.getElementById("file-input").click();
});
document.getElementById("file-input").addEventListener("change", (event) => {
  const files = Array.from(event.target.files || []);
  event.target.value = "";
  if (!files.length || !selectedId) return;
  attachFiles(selectedId, files).catch((error) => setStatus(error.message, "err"));
});
document.getElementById("save").addEventListener("click", () => {
  saveMap().catch((error) => setStatus(error.message, "err"));
});
document.getElementById("reload").addEventListener("click", () => {
  if (!map) return;
  if (dirtyFlag && !window.confirm("Discard unsaved changes and reload this file?")) return;
  openMap(map.id, true).catch((error) => setStatus(error.message, "err"));
});

titleEl.addEventListener("input", () => {
  if (!map) return;
  map.title = titleEl.value;
  markDirty();
});

mapMenuBtn.addEventListener("click", () => {
  const open = mapMenu.hidden;
  if (!open) {
    closeMapMenu();
    return;
  }
  mapMenu.hidden = false;
  mapMenuBtn.setAttribute("aria-expanded", "true");
});

document.addEventListener("pointerdown", (event) => {
  if (mapMenu.hidden) return;
  if (event.target.closest && event.target.closest(".map-menu-wrap")) return;
  closeMapMenu();
});

document.getElementById("delete-map").addEventListener("click", async () => {
  if (!map) return;
  const confirmed = window.confirm(`Delete map "${map.title}"? This removes the file.`);
  if (!confirmed) return;
  try {
    await api(`/api/maps/${encodeURIComponent(map.id)}`, { method: "DELETE" });
    dirtyFlag = false;
    map = null;
    mapRevision = "";
    await enterLibrary(true);
  } catch (error) {
    setStatus(error.message, "err");
  }
});

const dialog = document.getElementById("create");
const newTitle = document.getElementById("new-title");
const newId = document.getElementById("new-id");
let idManual = false;

document.getElementById("new-map").addEventListener("click", () => {
  openCreate("").catch((error) => setStatus(error.message, "err"));
});

newTitle.addEventListener("input", () => {
  if (!idManual) newId.value = freeId(slug(newTitle.value));
});

newId.addEventListener("input", () => {
  idManual = true;
});

document.getElementById("new-cancel").addEventListener("click", () => dialog.close());

document.getElementById("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const title = newTitle.value.replace(/\s+/g, " ").trim();
  const id = newId.value.trim();
  const errorEl = document.getElementById("new-error");
  if (!ID_RE.test(id)) {
    errorEl.textContent = "Id must start with a letter or number, then letters, numbers, hyphen, or underscore.";
    return;
  }
  try {
    const folder = document.getElementById("new-folder-pick").value;
    await api("/api/maps", {
      method: "POST",
      body: JSON.stringify({ id, title, folder: folder || null }),
    });
    dialog.close();
    await refreshList();
    const opened = await openMap(id, true);
    if (opened) enterEditor(id);
  } catch (error) {
    errorEl.textContent = error.message;
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && (!mapMenu.hidden || !nodeMenu.hidden || !palette.hidden)) {
    closeMapMenu();
    hideMenu();
    hidePalette();
    event.preventDefault();
    return;
  }
  const typing = event.target.matches("input, textarea");
  const editing = document.body.classList.contains("editor-mode") && map;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    if (!editing) return;
    event.preventDefault();
    saveMap().catch((error) => setStatus(error.message, "err"));
    return;
  }
  if (typing || !editing) return;
  if (event.key === "n" || event.key === "N") {
    event.preventDefault();
    addNode();
  } else if (event.key === "Delete" || event.key === "Backspace") {
    event.preventDefault();
    deleteSelected();
  } else if (event.key === "f" || event.key === "F") {
    event.preventDefault();
    fit(true);
  } else if (event.key === "+" || event.key === "=") {
    event.preventDefault();
    zoomBy(1.12);
  } else if (event.key === "-" || event.key === "_") {
    event.preventDefault();
    zoomBy(1 / 1.12);
  } else if (event.key === "Enter" && selectedId) {
    event.preventDefault();
    openEditor(selectedId);
  } else {
    const index = "12345".indexOf(event.key);
    if (index >= 0) setBrush(PRESETS[index].id, true);
  }
});

window.addEventListener("beforeunload", (event) => {
  if (!dirtyFlag) return;
  event.preventDefault();
  event.returnValue = "";
});

window.addEventListener("resize", () => {
  if (map) render();
});

if (document.fonts) {
  document.fonts.ready.then(() => {
    if (map) render();
  });
}

function renderFileTray() {
  const tray = document.getElementById("file-tray");
  const list = document.getElementById("file-list");
  const node = map && selectedId ? findNode(selectedId) : null;
  const files = node && node.files ? node.files : [];
  if (!node || !files.length) {
    tray.hidden = true;
    list.replaceChildren();
    return;
  }
  tray.hidden = false;
  document.getElementById("file-tray-title").textContent = "Files";
  list.replaceChildren();
  for (const file of files) {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.className = "file-link";
    link.href = `/api/maps/${encodeURIComponent(map.id)}/nodes/${encodeURIComponent(node.id)}/files/${encodeURIComponent(file.id)}`;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = file.name;
    link.title = `${file.bytes} bytes`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "file-remove ghost";
    remove.textContent = "Remove";
    remove.addEventListener("click", () => {
      node.files = node.files.filter((entry) => entry.id !== file.id);
      markDirty();
      render();
    });
    item.append(link, remove);
    list.append(item);
  }
}

async function uploadBlob(mapId, nodeId, file) {
  const response = await fetch(
    `/api/maps/${encodeURIComponent(mapId)}/nodes/${encodeURIComponent(nodeId)}/files`,
    {
      method: "POST",
      headers: { "X-File-Name": encodeURIComponent(file.name) },
      body: file,
    },
  );
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function attachFiles(nodeId, fileList) {
  if (!map) return;
  if (dirtyFlag) await saveMap();
  const node = findNode(nodeId);
  if (!node) {
    setStatus("Select a node", "err");
    return;
  }
  const incoming = Array.from(fileList);
  if (!incoming.length) return;
  if ((node.files || []).length + incoming.length > 20) {
    setStatus("A node holds at most 20 files", "err");
    return;
  }
  selectedId = nodeId;
  for (const file of incoming) {
    if (file.size > 25 * 1024 * 1024) {
      setStatus("File is larger than 25 MB", "err");
      return;
    }
    const record = await uploadBlob(map.id, nodeId, file);
    const current = findNode(nodeId);
    current.files = current.files || [];
    current.files.push(record);
  }
  markDirty();
  render();
  setStatus("Attached. Save to keep the link.", "dirty");
}

function freeFolderId(base) {
  let id = base || "folder";
  const used = new Set(catalog.folders.map((folder) => folder.id));
  if (!used.has(id)) return id;
  for (let index = 2; index < 100; index += 1) {
    const next = `${id.slice(0, 60)}-${index}`;
    if (!used.has(next)) return next;
  }
  return id;
}

function foldersByParent() {
  const groups = new Map();
  for (const folder of catalog.folders) {
    const key = folder.parent || "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(folder);
  }
  return groups;
}

function orderedFolders() {
  const groups = foldersByParent();
  const ordered = [];
  const walk = (parentId) => {
    for (const folder of groups.get(parentId) || []) {
      ordered.push(folder);
      walk(folder.id);
    }
  };
  walk("");
  return ordered;
}

function folderDepth(folder) {
  const byId = new Map(catalog.folders.map((item) => [item.id, item]));
  let depth = 0;
  let cursor = folder.parent || "";
  const seen = new Set();
  while (cursor && !seen.has(cursor)) {
    seen.add(cursor);
    depth += 1;
    const next = byId.get(cursor);
    cursor = next && next.parent ? next.parent : "";
  }
  return depth;
}

function folderChoiceLabel(folder) {
  return `${"— ".repeat(folderDepth(folder))}${folder.name}`;
}

function descendantIds(folderId) {
  const groups = foldersByParent();
  const ids = new Set();
  const stack = (groups.get(folderId) || []).map((folder) => folder.id);
  while (stack.length) {
    const id = stack.pop();
    if (ids.has(id)) continue;
    ids.add(id);
    for (const child of groups.get(id) || []) stack.push(child.id);
  }
  return ids;
}

function fillFolderPick(selected) {
  const pick = document.getElementById("new-folder-pick");
  pick.replaceChildren();
  const none = document.createElement("option");
  none.value = "";
  none.textContent = "Unfiled";
  pick.append(none);
  for (const folder of orderedFolders()) {
    const option = document.createElement("option");
    option.value = folder.id;
    option.textContent = folderChoiceLabel(folder);
    pick.append(option);
  }
  pick.value = selected && [...pick.options].some((option) => option.value === selected) ? selected : "";
}

async function openCreate(folderId) {
  catalog = await api("/api/library");
  maps = catalog.maps;
  idManual = false;
  newTitle.value = "";
  newId.value = "";
  document.getElementById("new-error").textContent = "";
  fillFolderPick(folderId || "");
  dialog.showModal();
  newTitle.focus();
}

function folderSelect(selected) {
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Folder");
  const unfiled = document.createElement("option");
  unfiled.value = "";
  unfiled.textContent = "Unfiled";
  select.append(unfiled);
  for (const folder of orderedFolders()) {
    const option = document.createElement("option");
    option.value = folder.id;
    option.textContent = folderChoiceLabel(folder);
    select.append(option);
  }
  select.value = selected || "";
  return select;
}

function mapCard(row) {
  const card = document.createElement("article");
  card.className = "map-card";
  if (row.error) {
    const title = document.createElement("p");
    title.className = "map-meta";
    title.textContent = `${row.id} (unreadable)`;
    card.append(title);
    return card;
  }
  const open = document.createElement("button");
  open.type = "button";
  open.className = "map-open";
  open.textContent = row.title;
  open.addEventListener("click", () => {
    openMap(row.id, false).then((opened) => {
      if (opened) enterEditor(row.id);
    }).catch((error) => setStatus(error.message, "err"));
  });
  const meta = document.createElement("p");
  meta.className = "map-meta";
  meta.textContent = row.updated ? `${row.id}  ${row.updated}` : row.id;
  const label = document.createElement("label");
  label.append(document.createTextNode("Folder"));
  const select = folderSelect(row.folder);
  select.addEventListener("change", () => {
    moveMap(row.id, select.value).catch((error) => setStatus(error.message, "err"));
  });
  label.append(select);
  card.append(open, meta, label);
  return card;
}

function folderSection(folder, rows, depth) {
  const section = document.createElement("section");
  section.className = "folder";
  if (depth) section.style.marginLeft = `${Math.min(depth, 8) * 18}px`;
  const head = document.createElement("div");
  head.className = "folder-head";
  if (folder) head.dataset.folderHead = folder.id;
  const title = document.createElement("h2");
  title.textContent = folder ? folder.name : "Unfiled";
  head.append(title);
  if (folder) {
    const inside = document.createElement("label");
    inside.className = "folder-inside";
    inside.append(document.createTextNode("Inside"));
    const pick = document.createElement("select");
    pick.setAttribute("aria-label", `Folder that contains ${folder.name}`);
    const top = document.createElement("option");
    top.value = "";
    top.textContent = "Library";
    pick.append(top);
    const blocked = descendantIds(folder.id);
    blocked.add(folder.id);
    for (const candidate of orderedFolders()) {
      if (blocked.has(candidate.id)) continue;
      const option = document.createElement("option");
      option.value = candidate.id;
      option.textContent = folderChoiceLabel(candidate);
      pick.append(option);
    }
    pick.value = folder.parent || "";
    pick.addEventListener("change", () => {
      setFolderParent(folder.id, pick.value).catch((error) => setStatus(error.message, "err"));
    });
    inside.append(pick);
    const rename = document.createElement("button");
    rename.type = "button";
    rename.textContent = "Rename";
    rename.addEventListener("click", () => beginRename(folder));
    const nested = document.createElement("button");
    nested.type = "button";
    nested.textContent = "New folder";
    nested.addEventListener("click", () => openFolderDialog(folder.id));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "ghost";
    remove.textContent = "Delete folder";
    remove.addEventListener("click", () => {
      removeFolder(folder).catch((error) => setStatus(error.message, "err"));
    });
    head.append(inside, rename, nested, remove);
  }
  const add = document.createElement("button");
  add.type = "button";
  add.textContent = "New map";
  add.addEventListener("click", () => {
    openCreate(folder ? folder.id : "").catch((error) => setStatus(error.message, "err"));
  });
  head.append(add);
  const grid = document.createElement("div");
  grid.className = "map-grid";
  if (!rows.length) {
    const empty = document.createElement("p");
    empty.className = "empty-shelf";
    empty.textContent = "No maps in this folder.";
    grid.append(empty);
  } else {
    for (const row of rows) grid.append(mapCard(row));
  }
  section.append(head, grid);
  return section;
}

async function renderLibrary() {
  catalog = await api("/api/library");
  maps = catalog.maps;
  const board = document.getElementById("library-board");
  board.replaceChildren();
  const known = new Set(catalog.folders.map((folder) => folder.id));
  const unfiled = catalog.maps.filter((row) => !row.folder || !known.has(row.folder));
  if (!catalog.maps.length && !catalog.folders.length) {
    const empty = document.createElement("p");
    empty.className = "empty-shelf";
    empty.textContent = "No maps yet.";
    board.append(empty);
    setStatus("Library", "ok");
    return;
  }
  if (!catalog.folders.length) {
    const grid = document.createElement("div");
    grid.className = "map-grid";
    for (const row of catalog.maps) grid.append(mapCard(row));
    board.append(grid);
  } else {
    if (unfiled.length) board.append(folderSection(null, unfiled, 0));
    const walk = (parentId, depth) => {
      for (const folder of foldersByParent().get(parentId) || []) {
        const rows = catalog.maps.filter((row) => row.folder === folder.id);
        board.append(folderSection(folder, rows, depth));
        walk(folder.id, depth + 1);
      }
    };
    walk("", 0);
  }
  setStatus("Library", "ok");
}

function beginRename(folder) {
  const head = document.querySelector(`[data-folder-head="${CSS.escape(folder.id)}"]`);
  const title = head && head.querySelector("h2");
  if (!title) return;
  const input = document.createElement("input");
  input.className = "folder-rename";
  input.maxLength = 40;
  input.value = folder.name;
  input.setAttribute("aria-label", "Folder name");
  title.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const commit = (save) => {
    if (done) return;
    done = true;
    const next = input.value.replace(/\s+/g, " ").trim();
    if (!save || !next || next === folder.name) {
      renderLibrary().catch((error) => setStatus(error.message, "err"));
      return;
    }
    api(`/api/folders/${encodeURIComponent(folder.id)}`, {
      method: "PUT",
      body: JSON.stringify({ name: next }),
    }).then(() => renderLibrary()).catch((error) => {
      setStatus(error.message, "err");
      return renderLibrary();
    });
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      commit(true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      commit(false);
    }
  });
  input.addEventListener("blur", () => commit(true));
}

async function removeFolder(folder) {
  const nested = descendantIds(folder.id).size;
  const inside = nested === 1 ? " and 1 folder inside it" : nested > 1 ? ` and ${nested} folders inside it` : "";
  const confirmed = window.confirm(`Delete folder "${folder.name}"${inside}? Maps stay, and move to Unfiled.`);
  if (!confirmed) return;
  await api(`/api/folders/${encodeURIComponent(folder.id)}`, { method: "DELETE" });
  await renderLibrary();
}

async function setFolderParent(folderId, parentId) {
  await api(`/api/folders/${encodeURIComponent(folderId)}`, {
    method: "PUT",
    body: JSON.stringify({ parent: parentId || null }),
  });
  await renderLibrary();
}

async function moveMap(mapId, folderId) {
  await api(`/api/maps/${encodeURIComponent(mapId)}/folder`, {
    method: "PUT",
    body: JSON.stringify({ folder: folderId || null }),
  });
  await renderLibrary();
}

const nodeMenu = document.getElementById("node-menu");
const palette = document.getElementById("palette");
const customColor = document.getElementById("custom-color");
const customHex = document.getElementById("custom-hex");

function hideMenu() {
  nodeMenu.hidden = true;
}

function hidePalette() {
  palette.hidden = true;
  const button = document.getElementById("color-btn");
  if (button) button.setAttribute("aria-expanded", "false");
}

function syncPicker() {
  const hex = colorHex(brush);
  customColor.value = hex;
  customHex.value = hex;
}

function showPaletteAt(x, y) {
  syncPicker();
  palette.hidden = false;
  const box = palette.getBoundingClientRect();
  let top = y - box.height - 8;
  if (top < 8) top = y + 8;
  const left = Math.max(8, Math.min(x, window.innerWidth - box.width - 8));
  palette.style.left = `${left}px`;
  palette.style.top = `${Math.max(8, top)}px`;
  const button = document.getElementById("color-btn");
  if (button) button.setAttribute("aria-expanded", "true");
  paintColors();
}

function showPalette(anchor) {
  const box = anchor.getBoundingClientRect();
  showPaletteAt(box.left, box.top);
}

function showMenu(x, y) {
  hidePalette();
  nodeMenu.hidden = false;
  const box = nodeMenu.getBoundingClientRect();
  const left = Math.max(8, Math.min(x, window.innerWidth - box.width - 8));
  const top = Math.max(8, Math.min(y, window.innerHeight - box.height - 8));
  nodeMenu.style.left = `${left}px`;
  nodeMenu.style.top = `${top}px`;
}

svg.addEventListener("contextmenu", (event) => {
  event.preventDefault();
  const id = nodeFromEvent(event);
  if (!id || !map) {
    hideMenu();
    return;
  }
  if (editor) closeEditor(true);
  const node = findNode(id);
  selectedId = id;
  brush = node.color;
  render();
  showMenu(event.clientX, event.clientY);
});

nodeMenu.addEventListener("contextmenu", (event) => event.preventDefault());

nodeMenu.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const act = button.dataset.act;
  if (act === "color") {
    const box = button.getBoundingClientRect();
    hideMenu();
    showPaletteAt(box.left, box.bottom);
    return;
  }
  hideMenu();
  if (act === "add") addNode();
  else if (act === "delete") deleteSelected();
  else if (act === "out") zoomBy(1 / 1.12);
  else if (act === "in") zoomBy(1.12);
  else if (act === "fit") fit(true);
  else if (act === "attach" && selectedId) document.getElementById("file-input").click();
});

document.addEventListener("click", (event) => {
  if (event.target.closest("#node-menu, #palette, #color-btn")) return;
  hideMenu();
  hidePalette();
});

customColor.addEventListener("input", () => {
  customHex.value = customColor.value.toLowerCase();
  setBrush(customHex.value, true);
});

customHex.addEventListener("input", () => {
  const value = customHex.value.trim().toLowerCase();
  if (HEX_COLOR.test(value)) customColor.value = value;
});

document.getElementById("custom-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const value = customHex.value.trim().toLowerCase();
  if (!HEX_COLOR.test(value)) {
    setStatus("Use a color like #c084fc", "err");
    return;
  }
  setBrush(value, true);
  hidePalette();
});

function mapFromLocation() {
  const path = location.pathname.match(/^\/m\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})$/);
  if (path) return path[1];
  return new URLSearchParams(location.search).get("map");
}

function enterEditor(id) {
  document.body.classList.add("editor-mode");
  const next = `/m/${id}`;
  if (location.pathname !== next) history.pushState({ view: "map", id }, "", next);
}

async function enterLibrary(push) {
  document.body.classList.remove("editor-mode");
  if (push && location.pathname !== "/") history.pushState({ view: "library" }, "", "/");
  await renderLibrary();
}

async function boot() {
  buildColors();
  const requested = mapFromLocation();
  if (!requested) {
    try {
      await renderLibrary();
    } catch (error) {
      setStatus(error.message, "err");
    }
    return;
  }
  try {
    await refreshList();
    const opened = await openMap(requested, true);
    if (opened) {
      document.body.classList.add("editor-mode");
      if (location.pathname !== `/m/${requested}`) {
        history.replaceState({ view: "map", id: requested }, "", `/m/${requested}`);
      }
    }
  } catch (error) {
    setStatus(error.message, "err");
  }
}

document.getElementById("go-library").addEventListener("click", () => {
  if (dirtyFlag && !window.confirm("Discard unsaved changes on this map?")) return;
  dirtyFlag = false;
  document.getElementById("save").classList.remove("dirty");
  enterLibrary(true).catch((error) => setStatus(error.message, "err"));
});

const folderDialog = document.getElementById("folder-dialog");
const folderName = document.getElementById("folder-name");
const folderIdInput = document.getElementById("folder-id");
let folderIdManual = false;
let folderParent = null;

function openFolderDialog(parentId) {
  folderIdManual = false;
  folderParent = parentId || null;
  folderName.value = "";
  folderIdInput.value = "";
  document.getElementById("folder-error").textContent = "";
  const hint = document.getElementById("folder-parent-hint");
  const parent = folderParent && catalog.folders.find((folder) => folder.id === folderParent);
  hint.textContent = parent ? `Inside ${parent.name}.` : "At the top of the library.";
  folderDialog.showModal();
  folderName.focus();
}

document.getElementById("new-folder").addEventListener("click", () => openFolderDialog(""));

folderName.addEventListener("input", () => {
  if (folderIdManual) return;
  const base = folderName.value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "folder";
  folderIdInput.value = freeFolderId(base.slice(0, 64));
});

folderIdInput.addEventListener("input", () => {
  folderIdManual = true;
});

document.getElementById("folder-cancel").addEventListener("click", () => folderDialog.close());

document.getElementById("folder-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = folderName.value.replace(/\s+/g, " ").trim();
  const id = folderIdInput.value.trim();
  const errorEl = document.getElementById("folder-error");
  if (!ID_RE.test(id)) {
    errorEl.textContent = "Id must start with a letter or number, then letters, numbers, hyphen, or underscore.";
    return;
  }
  try {
    await api("/api/folders", {
      method: "POST",
      body: JSON.stringify({ id, name, parent: folderParent }),
    });
    folderDialog.close();
    await renderLibrary();
  } catch (error) {
    errorEl.textContent = error.message;
  }
});

window.addEventListener("popstate", () => {
  const id = mapFromLocation();
  if (map && dirtyFlag) {
    const discard = window.confirm("Discard unsaved changes on this map?");
    if (!discard) {
      history.pushState({ view: "map", id: map.id }, "", `/m/${map.id}`);
      return;
    }
    dirtyFlag = false;
  }
  if (!id) {
    enterLibrary(false).catch((error) => setStatus(error.message, "err"));
    return;
  }
  openMap(id, true).then((opened) => {
    if (opened) document.body.classList.add("editor-mode");
  }).catch((error) => setStatus(error.message, "err"));
});

boot();
