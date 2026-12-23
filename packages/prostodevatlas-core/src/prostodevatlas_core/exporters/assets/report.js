"use strict";

const DATA = JSON.parse(document.getElementById("data").textContent);

// Beyond these numbers the map turns into noise, and very large ones slow the browser down.
const COMFORTABLE = 50;
const RENDER_LIMIT = 600;
const LIST_LIMIT = 200;

const MAP_FONT = '"PT Sans Narrow", "Arial Narrow", sans-serif';

// The model on the screen: the real project or the planned one.
const reality = buildModel(DATA);
let model;
let nodes;
let groups;
let rootGroup;
let cyclePairs;
const useModel = (next) => { model = next; ({ nodes, groups, rootGroup, cyclePairs } = next); };
useModel(reality);

// --- State ----------------------------------------------------------------------------------

const state = {
  lang: (navigator.language || "en").toLowerCase().startsWith("ru") ? "ru" : "en",
  mode: "map", // or "plan"
  tests: true,
  deferred: true,
  types: true,
  expanded: new Set(),
  focus: null, // { ids: Set, title: () => string, cycle? }
  selected: null, // { type: "module" | "group" | "cycle", id }
  tab: "overview",
  query: "",
  form: null, // an open form of the planning mode
  pick: null, // id of the module that waits for the target of a new import
};
const planning = () => state.mode === "plan";
let t = STRINGS[state.lang];

const plural = (count, forms) => {
  const form = forms[new Intl.PluralRules(state.lang).select(count)] ?? forms.many ?? forms.other;
  return `${count.toLocaleString(state.lang)} ${form}`;
};

function visibleModules() {
  return [...nodes.values()].filter((node) => {
    if (state.focus) return state.focus.ids.has(node.id) || node.change === "created";
    return (state.tests || !node.is_test) && !isIdleInit(node);
  });
}

function edgeAllowed(edge) {
  return (edge.strength !== "deferred" || state.deferred) && (edge.strength !== "type_only" || state.types);
}

/** Open the largest packages first while the map still has room. Returns modules shown. */
function autoExpand(budget, withTests) {
  const visible = new Set(visibleModules());
  const count = (group) => group.all.filter((node) => visible.has(node)).length;
  const own = (group) => group.modules.filter((node) => visible.has(node)).length + group.groups.filter(count).length;
  state.expanded = new Set([""]);
  let shown = own(rootGroup);
  const queue = [...rootGroup.groups];
  while (queue.length) {
    queue.sort((a, b) => count(b) - count(a) || (a.path < b.path ? -1 : 1));
    const group = queue.shift();
    if (!count(group) || (group.isTest && !withTests)) continue;
    const next = shown - 1 + own(group);
    if (next > budget) continue;
    shown = next;
    state.expanded.add(group.path);
    queue.push(...group.groups);
  }
  return shown;
}

// --- Map ------------------------------------------------------------------------------------

const cy = cytoscape({
  container: document.getElementById("map"),
  autoungrabify: true, // modules can only be dragged while planning, see planner.js
  autounselectify: true,
  boxSelectionEnabled: false,
  minZoom: 0.05,
  maxZoom: 3,
  style: [
    { selector: "node", style: { "font-family": MAP_FONT, color: COLORS.ink, "z-index-compare": "manual" } },
    { selector: ".region", style: {
      shape: "round-rectangle", "corner-radius": 6, width: "data(w)", height: "data(h)",
      "background-color": "data(fill)", "border-color": "data(border)", "border-width": 1.5,
      "z-index": "data(depth)", "overlay-opacity": 0,
    } },
    // Titles are separate elements: borders belong under the arrows, names above them.
    { selector: ".title", style: {
      shape: "rectangle", width: "data(w)", height: 24, "background-opacity": 0, "overlay-opacity": 0,
      label: "data(label)", "font-size": 17, "font-weight": "bold", "font-family": '"PT Sans", sans-serif',
      "text-valign": "center", "text-outline-width": 2.5, "text-outline-color": "data(fill)", "z-index": 58,
    } },
    { selector: ".package", style: {
      shape: "round-rectangle", "corner-radius": 6, width: "data(w)", height: "data(h)",
      "background-color": "data(fill)", "border-color": "data(border)", "border-width": 4, "border-style": "double",
      label: "data(label)", "font-size": 15, "text-wrap": "wrap", "text-valign": "center", "line-height": 1.25, "z-index": 60,
    } },
    { selector: ".module", style: {
      shape: "ellipse", width: "data(size)", height: "data(size)", "background-color": COLORS.paper,
      "border-width": 2, "border-color": COLORS.ink, label: "data(label)", "font-size": 14,
      "text-valign": "bottom", "text-margin-y": 3, "min-zoomed-font-size": 5, "z-index": 60,
      "text-outline-width": 2, "text-outline-color": "data(land)",
    } },
    { selector: ".test", style: { "border-color": "#7d8a91", color: COLORS.muted } },
    { selector: ".entry", style: { "background-color": COLORS.ink, "border-style": "double", "border-width": 5, "border-color": COLORS.ink } },
    { selector: ".guess", style: { "background-color": COLORS.paper } },
    { selector: ".unparsed", style: { "border-style": "dotted" } },
    { selector: ".module.planned", style: { "border-color": COLORS.plan, "border-width": 4, "border-style": "solid", color: COLORS.plan } },
    { selector: ".module.ghost", style: { "border-color": COLORS.muted, "border-width": 1.5, "border-style": "dashed", "background-opacity": 0, opacity: 0.6 } },
    { selector: ".cyclic", style: { "border-color": COLORS.cycle } },
    { selector: "edge", style: {
      "curve-style": "bezier", "control-point-step-size": 16, width: "data(width)", "line-color": COLORS.road, "target-arrow-color": COLORS.road,
      "target-arrow-shape": "triangle", "arrow-scale": 0.8, "z-index-compare": "manual", "z-index": 40,
      "target-distance-from-node": 2, events: "no",
    } },
    { selector: "edge.weak", style: { "line-style": "dashed", "line-dash-pattern": [5, 4] } },
    { selector: "edge.planned", style: { "line-color": COLORS.plan, "target-arrow-color": COLORS.plan, "z-index": 42 } },
    { selector: "edge.ghost", style: { "line-style": "dotted", width: 1.8, opacity: 0.8, "target-arrow-shape": "none", "z-index": 38 } },
    { selector: "edge.cyclic", style: { "line-color": COLORS.cycle, "target-arrow-color": COLORS.cycle, "z-index": 41 } },
    { selector: ".hover", style: { "underlay-color": COLORS.ink, "underlay-opacity": 0.12, "underlay-padding": 5 } },
    { selector: "node.faded", style: { opacity: 0.22 } },
    { selector: "edge.faded", style: { opacity: 0.16, "target-arrow-shape": "none", "z-index": 39 } },
    { selector: "edge.outgoing", style: { "line-color": COLORS.out, "target-arrow-color": COLORS.out, "z-index": 50 } },
    { selector: "edge.incoming", style: { "line-color": COLORS.in, "target-arrow-color": COLORS.in, "z-index": 50 } },
    { selector: ".selected", style: { "underlay-color": "#ffc400", "underlay-opacity": 0.75, "underlay-padding": 7 } },
    { selector: ".package.planned", style: { "border-color": COLORS.plan } },
    { selector: ".module.dragged", style: { "z-index": 90, "overlay-opacity": 0 } },
    { selector: ".drop", style: { "border-color": COLORS.plan, "border-width": 5, "border-style": "solid" } },
    { selector: ".module.selected, .module.hover", style: { "underlay-shape": "ellipse" } },
  ],
});

const measure = (() => {
  const context = document.createElement("canvas").getContext("2d");
  return (text, font) => { context.font = font; return context.measureText(text).width; };
})();
const shorten = (text, limit = 30) => (text.length > limit ? `${text.slice(0, limit - 1)}…` : text);
const moduleKey = (id) => `m:${id}`;
const groupKey = (path) => `g:${path}`;

/**
 * Rebuild the map.
 * anchor: key of an element that should stay where it is on the screen;
 * keep: do not move the view if the user has already moved it;
 * smooth: show how things move to their new places.
 */
function drawMap({ anchor, keep = false, smooth = false } = {}) {
  const before = anchor && !(keep && fitted) && cy.getElementById(anchor);
  const hold = before && before.length ? before.renderedBoundingBox({ includeLabels: false }) : null;
  const old = smooth ? new Map(cy.nodes().map((node) => [node.id(), { position: { ...node.position() }, w: node.data("w"), h: node.data("h") }])) : null;

  glide = null;

  const visible = visibleModules();
  const visibleSet = new Set(visible);
  const items = new Map();
  const leafOf = new Map();
  const root = makeGroupItem(rootGroup, 0);

  function makeGroupItem(group, depth) {
    const shown = group.all.filter((node) => visibleSet.has(node));
    const alive = shown.filter(isAlive).length;
    const item = { key: groupKey(group.path), group, depth };
    items.set(item.key, item);
    if (group === rootGroup || state.expanded.has(group.path)) {
      item.header = group !== rootGroup;
      item.minWidth = measure(group.name, `bold 17px "PT Sans"`) + 6;
      item.children = [
        ...group.groups.filter((child) => child.all.some((node) => visibleSet.has(node))).map((child) => makeGroupItem(child, depth + 1)),
        ...group.modules.filter((node) => visibleSet.has(node)).map(makeModuleItem),
      ];
    } else {
      item.label = `${shorten(group.name)}\n${plural(alive, t.modules)}`;
      item.w = Math.max(...item.label.split("\n").map((line) => measure(line, `15px ${MAP_FONT}`))) + 34;
      item.h = 54;
      item.changed = shown.some((node) => node.change);
      for (const node of shown) leafOf.set(node.id, item);
    }
    return item;
  }
  function makeModuleItem(node) {
    const size = Math.min(44, 11 + 4.6 * Math.sqrt(node.in.length)) + (node.entry ? 4 : 0);
    const label = shorten(node.label);
    const item = { key: moduleKey(node.id), node, size, label };
    item.w = Math.max(size, measure(label, `14px ${MAP_FONT}`)) + 6;
    item.h = size + 20;
    items.set(item.key, item);
    leafOf.set(node.id, item);
    return item;
  }

  const example = state.focus?.cycle?.example ?? [];
  const exampleSteps = new Set(example.map((id, index) => pairKey(id, example[(index + 1) % example.length])));

  // Merge links between the same two items and remember the strongest of them.
  const merged = new Map();
  for (const edge of model.edges) {
    const from = leafOf.get(edge.source);
    const to = leafOf.get(edge.target);
    if (!from || !to || from === to || !edgeAllowed(edge)) continue;
    const pair = pairKey(edge.source, edge.target);
    if (state.focus?.cycle && !cyclePairs.has(pair)) continue;
    const key = `${from.key}\n${to.key}`;
    const link = merged.get(key) ?? { from, to, count: 0, strong: false, cyclic: false, planned: false, weight: 0 };
    merged.set(key, link);
    // Editing an import must not shuffle the map, so the layout keeps following the real
    // imports. New modules have no real ones and are placed by the planned.
    const isNew = [edge.source, edge.target].some((id) => nodes.get(id).change === "created");
    if (edge.change !== "added" || isNew) link.weight += { import_time: 1, deferred: 0.2, type_only: 0.05 }[edge.was ?? edge.strength];
    if (edge.change === "removed") continue;
    link.count++;
    link.planned ||= Boolean(edge.change);
    link.strong ||= edge.strength === "import_time";
    // Red everywhere would hide the cycles that matter, so by default only those are red.
    const cycle = cyclePairs.get(pair);
    link.cyclic ||= cycle === "import_time" || Boolean(cycle && state.focus?.cycle);
    link.main ||= exampleSteps.has(pair);
  }

  const chain = (item) => {
    const path = [item];
    let group = item.group ? item.group.parent : item.node.group;
    for (; group; group = group.parent) path.unshift(items.get(groupKey(group.path)));
    return path;
  };
  const area = document.getElementById("map");
  const links = [...merged.values()].filter((link) => link.weight).map((link) => ({ from: chain(link.from), to: chain(link.to), weight: link.weight }));
  layoutTree(root, links, Math.max(0.6, Math.min(2.4, area.clientWidth / Math.max(1, area.clientHeight))));

  const elements = [];
  const place = (item, left, top) => {
    const x = left + (item.x ?? 0);
    const y = top + (item.y ?? 0);
    if (item.node) {
      const { node, size } = item;
      const classes = ["module"];
      if (node.is_test) classes.push("test");
      if (node.entry) classes.push("entry");
      if (node.entry?.confidence === "low") classes.push("guess");
      if (!node.parsed) classes.push("unparsed");
      if (node.change) classes.push(node.change === "deleted" ? "ghost" : "planned");
      if (node.cycles.some((cycle) => cycle.strength === "import_time") || state.focus?.cycle) classes.push("cyclic");
      elements.push({
        data: { id: item.key, label: item.label, size, land: node.group.tint?.fill ?? background() },
        position: { x: x + item.w / 2, y: y + size / 2 }, classes: classes.join(" "),
      });
      return;
    }
    if (item.group !== rootGroup) {
      const { fill, border } = item.group.tint;
      elements.push({
        data: { id: item.key, label: item.label ?? item.group.name, w: item.w, h: item.h, fill, border, depth: item.depth },
        position: { x: x + item.w / 2, y: y + item.h / 2 }, classes: item.children ? "region" : item.changed ? "package planned" : "package",
      });
      if (item.children) {
        elements.push({
          data: { id: `t:${item.group.path}`, label: item.group.name, w: item.minWidth, fill },
          position: { x: x + item.w / 2, y: y + 21 }, classes: "title",
        });
      }
    }
    for (const child of item.children ?? []) place(child, x, y);
  };
  place(root, 0, 0);
  for (const [key, link] of merged) {
    const classes = link.count
      ? [link.strong ? "" : "weak", link.cyclic ? "cyclic" : "", link.planned ? "planned" : ""].join(" ")
      : "ghost";
    elements.push({
      data: { id: `e:${key}`, source: link.from.key, target: link.to.key, width: link.main ? 4 : Math.min(4, 1.1 + Math.log2(link.count || 1) * 0.4) },
      classes,
    });
  }

  cy.batch(() => {
    cy.elements().remove();
    cy.add(elements);
    cy.nodes().panify(); // the map can be dragged by any point, not only by the empty sea
    // While planning, a drag that starts on a module moves this module.
    cy.nodes().ungrabify();
    if (planning()) cy.nodes(".module").filter((item) => canMove(item.id().slice(2))).unpanify().grabify();
  });
  const after = hold && cy.getElementById(anchor);
  if (after && after.length) {
    const now = after.renderedBoundingBox({ includeLabels: false });
    cy.panBy({ x: (hold.x1 + hold.x2 - now.x1 - now.x2) / 2, y: hold.y1 - now.y1 });
  } else if (!keep || fitted) {
    fitMap();
  }
  highlight();
  drawBanner(visible.length);
  if (old && !calm()) glideFrom(old);
}

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const background = () => (planning() ? COLORS.table : COLORS.sea);

// Own animation: the one in Cytoscape loses track when the elements are replaced on the way.
let glide = null;
const finishGlide = () => glide?.(1);

function glideFrom(old) {
  const mix = (from, to, part) => from + (to - from) * part;
  const moves = cy.nodes().toArray().filter((node) => old.has(node.id())).map((node) => ({
    node, from: old.get(node.id()), to: { position: { ...node.position() }, w: node.data("w"), h: node.data("h") },
  }));
  const put = (part) => {
    cy.batch(() => {
      for (const { node, from, to } of moves) {
        node.position({ x: mix(from.position.x, to.position.x, part), y: mix(from.position.y, to.position.y, part) });
        if (to.h && from.h) node.data({ w: mix(from.w, to.w, part), h: mix(from.h, to.h, part) });
      }
    });
    if (part === 1) glide = null;
  };
  const begin = performance.now();
  const frame = () => {
    if (glide !== put) return;
    const part = Math.min(1, (performance.now() - begin) / 320);
    put(part * part * (3 - 2 * part));
    requestAnimationFrame(frame);
  };
  glide = put;
  frame();
}
cy.on("grab", finishGlide);

let fitted = true; // false once the user has moved the map: then it is left alone
cy.on("scrollzoom pinchzoom dragpan", () => { fitted = false; });

function fitMap() {
  if (!cy.elements().length) return;
  const margin = 24;
  const controls = 44; // the zoom buttons take the right edge
  const box = cy.elements().boundingBox();
  const width = cy.width() - margin * 2 - controls;
  const zoom = Math.max(cy.minZoom(), Math.min(1.25, width / box.w, (cy.height() - margin * 2) / box.h));
  cy.viewport({ zoom, pan: {
    x: margin + width / 2 - zoom * (box.x1 + box.x2) / 2,
    y: cy.height() / 2 - zoom * (box.y1 + box.y2) / 2,
  } });
  fitted = true;
}

function highlight() {
  cy.batch(() => {
    cy.elements().removeClass("faded outgoing incoming selected");
    if (!state.selected) return;
    if (state.selected.type === "cycle") return;
    const key = state.selected.type === "module" ? moduleKey(state.selected.id) : groupKey(state.selected.id);
    const target = cy.getElementById(key);
    if (!target.length) return;
    let inside = target;
    if (target.hasClass("region")) {
      const own = new Set(groups.get(state.selected.id).all.map((node) => moduleKey(node.id)));
      const nested = [...groups.keys()].filter((path) => path.startsWith(`${state.selected.id}/`)).map(groupKey);
      nested.forEach((id) => own.add(id));
      inside = cy.nodes().filter((node) => own.has(node.id()));
    }
    const outgoing = inside.outgoers("edge").filter((edge) => !inside.contains(edge.target()));
    const incoming = inside.incomers("edge").filter((edge) => !inside.contains(edge.source()));
    const near = outgoing.targets().union(incoming.sources()).union(inside).union(target);
    cy.nodes(".module, .package").not(near).addClass("faded");
    cy.edges().not(outgoing).not(incoming).not(inside.edgesWith(inside)).addClass("faded");
    outgoing.addClass("outgoing");
    incoming.addClass("incoming");
    target.addClass("selected");
  });
}

function drawBanner(count = visibleModules().length) {
  const banner = document.getElementById("banner");
  let text = !count ? t.empty : "";
  if (state.focus) text = `${state.focus.title()} · ${plural(count, t.modules)}`;
  if (state.notice) text = state.notice();
  if (state.pick) text = t.pickHint(nodes.get(state.pick).module);
  if (drag) text = drag.target ? t.dropHere(nodes.get(drag.id).module, drag.target.path) : t.dropNowhere;
  banner.hidden = !text;
  banner.replaceChildren();
  if (!text) return;
  banner.append(h("span", {}, text));
  if (drag) return;
  if (state.pick) {
    banner.append(h("button", { class: "btn", onclick: () => startPick(null) }, t.cancel));
    return;
  }
  if (state.focus) banner.append(h("button", { class: "btn", onclick: () => {
    if (state.selected?.type === "cycle") state.selected = null;
    setFocus(null);
  } }, t.reset));
}

cy.on("tap", (event) => {
  if (event.target === cy) return select(null);
  const id = event.target.id();
  select(id.startsWith("m:") ? { type: "module", id: id.slice(2) } : { type: "group", id: id.slice(2) }, { keepView: true });
});
cy.on("dbltap", ".package, .region, .title", (event) => toggleGroup(event.target.id().slice(2)));
cy.on("mouseover", ".module, .package", (event) => {
  event.target.addClass("hover");
  document.getElementById("map").classList.add(event.target.grabbable() ? "over-movable" : "over-item");
});
cy.on("mouseout", ".module, .package", (event) => {
  event.target.removeClass("hover");
  document.getElementById("map").classList.remove("over-item", "over-movable");
});

// --- Actions --------------------------------------------------------------------------------

function toggleGroup(path) {
  state.notice = null;
  if (state.expanded.has(path)) {
    for (const open of [...state.expanded]) if (open === path || open.startsWith(`${path}/`)) state.expanded.delete(open);
  } else {
    state.expanded.add(path);
  }
  drawMap({ anchor: groupKey(path) });
  drawPanel();
}

function setFocus(focus) {
  if (focus && !state.focus) state.before = new Set(state.expanded);
  state.focus = focus;
  state.notice = null;
  if (focus) autoExpand(RENDER_LIMIT, true);
  else if (state.before) state.expanded = state.before;
  drawMap();
  drawPanel(true);
}

function select(target, { keepView = false } = {}) {
  if (state.pick) {
    if (target?.type === "module") finishPick(target.id);
    else if (target?.type === "group" && !state.expanded.has(target.id)) toggleGroup(target.id);
    return;
  }
  state.form = null;
  state.notice = null;
  const changed = state.selected?.id !== target?.id || state.selected?.type !== target?.type;
  state.selected = target;
  if (target) state.query = "";
  let redraw = false;
  if (target?.type === "module") {
    const node = nodes.get(target.id);
    if (state.focus && !state.focus.ids.has(node.id)) { state.focus = null; redraw = true; }
    if (!state.focus && node.is_test && !state.tests) { state.tests = true; drawTop(); redraw = true; }
    for (let group = node.group; group; group = group.parent) {
      if (!state.expanded.has(group.path)) { state.expanded.add(group.path); redraw = true; }
    }
  }
  if (redraw) {
    drawMap();
  } else {
    highlight();
    drawBanner();
  }
  drawPanel(!changed);
  if (planning()) {
    if (target && !keepView) reveal(target);
    return;
  }
  const address = target?.type === "module" ? `#${encodeURIComponent(target.id)}` : "#";
  try { history.replaceState(null, "", address); } catch { /* not allowed in an embedded preview */ }
  if (target && !keepView) reveal(target);
}

function reveal(target) {
  const element = cy.getElementById(target.type === "module" ? moduleKey(target.id) : groupKey(target.id));
  if (!element.length) return;
  // Show the neighbours too when they fit at a readable size; do not move without a need.
  const near = element.union(cy.edges(".outgoing, .incoming").connectedNodes());
  const box = near.boundingBox();
  const margin = 50;
  const room = Math.min((cy.width() - margin * 2) / box.w, (cy.height() - margin * 2) / box.h);
  const seen = near.renderedBoundingBox();
  const inView = seen.x1 >= 0 && seen.y1 >= 0 && seen.x2 <= cy.width() && seen.y2 <= cy.height();
  if (inView && cy.zoom() >= 0.6) return;
  const all = room >= 0.6;
  const zoom = all ? Math.min(room, 1.25) : Math.max(cy.zoom(), 0.85);
  fitted = false;
  cy.stop().animate({ center: { eles: all ? near : element }, zoom }, { duration: calm() ? 0 : 260 });
}

async function savePng() {
  const box = cy.elements().boundingBox();
  const scale = Math.min(2, 9000 / Math.max(box.w, box.h, 1));
  const picture = new Image();
  const blob = await cy.png({ output: "blob-promise", full: true, scale, bg: background() });
  picture.src = URL.createObjectURL(blob);
  await picture.decode();
  const margin = 40;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(picture.width + margin * 2, 900);
  canvas.height = picture.height + margin * 2 + 50;
  const context = canvas.getContext("2d");
  context.fillStyle = background();
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(picture, (canvas.width - picture.width) / 2, margin);
  URL.revokeObjectURL(picture.src);
  context.fillStyle = COLORS.ink;
  context.textBaseline = "alphabetic";
  context.font = 'bold 26px "PT Sans"';
  context.fillText(planning() ? `${DATA.project.name}: ${t.plannedMap}` : DATA.project.name, margin, canvas.height - 30);
  context.font = '20px "PT Sans"';
  context.fillStyle = COLORS.muted;
  context.textAlign = "right";
  context.fillText(t.visualized, canvas.width - margin, canvas.height - 30);
  download(planning() ? "plan.png" : "atlas.png", await new Promise((done) => canvas.toBlob(done, "image/png")));
}

function download(suffix, blob) {
  const link = document.createElement("a");
  link.download = `${DATA.project.name.replace(/[^\p{L}\p{N}._-]+/gu, "-")}-${suffix}`;
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

// --- Interface ------------------------------------------------------------------------------

/** Create an element. Text always goes in as text, never as markup. */
function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "checked") element.checked = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== ""));
  return element;
}

function icon(paths) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", paths);
  svg.append(path);
  return svg;
}

function drawTop() {
  const { summary, cycles } = model;
  const openSteps = plan.steps.filter((step) => !isDone(step)).length;
  const mode = (name, text) => h("button", { "aria-current": state.mode === name ? "true" : undefined, onclick: () => switchMode(name) }, text);
  const toggle = (name, text) => h("label", {},
    h("input", { type: "checkbox", checked: state[name], onchange: (event) => { state[name] = event.target.checked; drawMap(); } }), text);
  const has = (strength) => model.edges.some((edge) => edge.strength === strength);
  const hasBoth = DATA.nodes.some((node) => node.is_test) && DATA.nodes.some((node) => !node.is_test);
  document.getElementById("top").replaceChildren(
    h("h1", {}, DATA.project.name),
    h("span", { class: "counts" }, [
      plural(summary.modules, t.modules),
      plural(summary.links, t.links),
      cycles.length ? plural(cycles.length, t.cycles) : t.noCycles,
    ].join(", ")),
    h("div", { class: "tabs modes" }, mode("map", t.modeMap), mode("plan", openSteps ? `${t.modePlan} (${openSteps})` : t.modePlan)),
    h("div", { class: "tools" },
      hasBoth ? toggle("tests", t.showTests) : null,
      has("deferred") ? toggle("deferred", t.showDeferred) : null,
      has("type_only") ? toggle("types", t.showTypes) : null,
      h("button", { class: "btn", onclick: expandAll }, t.expandAll),
      h("button", { class: "btn", onclick: () => { state.expanded = new Set([""]); state.notice = null; drawMap(); drawPanel(true); } }, t.collapseAll),
      h("button", { class: "btn", onclick: savePng }, t.savePng),
      h("button", { class: "btn", lang: state.lang === "ru" ? "en" : "ru", onclick: switchLanguage }, t.language)),
  );
}

function expandAll() {
  autoExpand(RENDER_LIMIT, true);
  const visible = visibleModules();
  const shown = visible.filter((node) => state.expanded.has(node.group.path)).length;
  state.notice = shown < visible.length ? () => t.capped(shown, visible.length) : null;
  drawMap();
  drawPanel(true);
}

function switchLanguage() {
  state.lang = state.lang === "ru" ? "en" : "ru";
  t = STRINGS[state.lang];
  drawAll();
  document.querySelector("#top .tools button:last-child").focus();
}

function drawZoom() {
  const step = (factor) => { fitted = false; cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } }); };
  const button = (label, shape, action) => h("button", { class: "btn", title: label, "aria-label": label, onclick: action }, icon(shape));
  document.getElementById("zoom").replaceChildren(
    button(t.zoomIn, "M8 3v10M3 8h10", () => step(1.35)),
    button(t.zoomOut, "M3 8h10", () => step(1 / 1.35)),
    button(t.fit, "M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10", fitMap),
  );
}

function drawLegend() {
  const { ink, cycle, paper, road } = COLORS;
  const sample = (width, body, text) => {
    const box = h("span");
    // Static markup written here, no project data in it.
    box.innerHTML = `<svg width="${width}" height="18" viewBox="0 0 ${width} 18" fill="none" aria-hidden="true">${body}</svg>`;
    box.append(text);
    return box;
  };
  document.getElementById("legend").replaceChildren(
    sample(34, `<circle cx="6" cy="9" r="4" fill="${paper}" stroke="${ink}" stroke-width="1.6"/><circle cx="23" cy="9" r="8" fill="${paper}" stroke="${ink}" stroke-width="1.6"/>`, t.legend.size),
    sample(18, `<circle cx="9" cy="9" r="7.4" fill="${paper}" stroke="${ink}" stroke-width="1.5"/><circle cx="9" cy="9" r="4.6" fill="${ink}"/>`, t.legend.entry),
    sample(36, `<path d="M1 9h27" stroke="${road}" stroke-width="1.6"/><path d="M27 5l7 4-7 4z" fill="${road}"/>`, t.legend.arrow),
    sample(30, `<path d="M1 9h28" stroke="${road}" stroke-width="1.6" stroke-dasharray="5 4"/>`, t.legend.weak),
    sample(30, `<path d="M1 9h28" stroke="${cycle}" stroke-width="2.2"/>`, t.legend.cycle),
    planning() ? sample(18, `<circle cx="9" cy="9" r="6.5" fill="${paper}" stroke="${COLORS.plan}" stroke-width="3"/>`, t.legend.planned) : "",
    planning() ? sample(30, `<path d="M1 9h28" stroke="${road}" stroke-width="2" stroke-dasharray="1.5 3"/>`, t.legend.ghost) : "",
    sample(26, `<rect x="1" y="2" width="24" height="14" rx="2.5" stroke="${road}" stroke-width="1.2"/><rect x="3.5" y="4.5" width="19" height="9" rx="1" stroke="${road}" stroke-width="1.2"/>`, t.legend.group),
  );
}

// --- Side panel -----------------------------------------------------------------------------

function drawPanel(keepScroll = false) {
  const panel = document.getElementById("panel");
  if (!panel.firstChild) {
    panel.append(h("div", { class: "search" }, h("input", {
      type: "search", id: "search", autocomplete: "off", spellcheck: "false",
      oninput: (event) => { state.query = event.target.value; drawPanel(); },
    })), h("div", { class: "tabs" }), h("div", { id: "content" }));
  }
  const search = document.getElementById("search");
  search.placeholder = t.search;
  search.setAttribute("aria-label", t.search);
  if (search.value !== state.query) search.value = state.query;

  const active = state.query ? "" : state.selected ? "" : state.tab;
  const tab = (name) => h("button", {
    "aria-current": active === name ? "true" : undefined,
    onclick: () => { state.tab = name; state.query = ""; state.pick = null; select(null); },
  }, name === "overview" && planning() ? t.planTab : t[name]);
  panel.querySelector(".tabs").replaceChildren(tab("overview"), tab("index"), ...(planning()
    ? [h("button", { class: "undo", "data-key": "undo", disabled: !plan.history.length, title: "Ctrl+Z", onclick: undoPlan }, t.undo)] : []));

  const content = document.getElementById("content");
  const scroll = keepScroll ? content.scrollTop : 0;
  const focused = document.activeElement?.dataset.key; // redrawing must not lose the keyboard focus
  content.replaceChildren(...panelBody().flat(Infinity).filter(Boolean));
  content.scrollTop = scroll;
  if (focused) [...panel.querySelectorAll("[data-key]")].find((element) => element.dataset.key === focused)?.focus();
}

function panelBody() {
  if (state.query.trim()) return searchResults(state.query.trim().toLowerCase());
  if (state.pick) return pickBody();
  if (state.selected?.type === "module") return moduleCard(nodes.get(state.selected.id));
  if (state.selected?.type === "cycle") return cycleCard(model.cycles.find((cycle) => cycle.id === state.selected.id));
  if (state.selected?.type === "group") return groupCard(groups.get(state.selected.id));
  if (state.tab === "index") return moduleIndex();
  return planning() ? planBody() : overview();
}

const row = ({ name, num, note, onclick, title, gone, extra }) => h("li", { class: gone ? "gone" : undefined }, h(onclick ? "button" : "div", { class: "row", onclick, title },
  h("span", { class: "name" }, name), num !== undefined ? h("span", { class: "num" }, String(num)) : null,
  note ? h("span", { class: "note" }, note) : null), extra);

/** A list that shows a few rows and opens the rest on demand. */
function rows(items, render, limit = 8) {
  const list = h("ul", { class: "rows" }, items.slice(0, limit).map(render));
  if (items.length <= limit) return [list];
  let shown = limit;
  const left = () => Math.min(LIST_LIMIT, items.length - shown);
  const button = h("button", { class: "link more", onclick: () => {
    list.append(...items.slice(shown, shown + LIST_LIMIT).map(render));
    shown += left();
    if (left()) button.textContent = t.more(left());
    else button.remove();
  } }, t.more(left()));
  return [list, button];
}

const openModule = (id) => () => select({ type: "module", id });
const moduleRow = (node) => row({ name: node.module, num: node.in.length, note: node.path, gone: !isAlive(node), onclick: openModule(node.id) });
const byName = (a, b) => (a.module < b.module ? -1 : a.module > b.module ? 1 : 0);
const reasonText = ({ evidence: [best] }) => t.evidence[best.code](best.detail);

function overview() {
  const entries = DATA.entry_points.filter((entry) => !entry.is_test);
  const testEntries = DATA.entry_points.filter((entry) => entry.is_test);
  const entryRow = (entry) => row({ name: entry.path, num: t.level[entry.confidence], note: reasonText(entry), onclick: openModule(entry.module) });
  const core = [...nodes.values()].filter((node) => node.in.length > 1).sort((a, b) => b.in.length - a.in.length || byName(a, b));
  const libraries = DATA.external_dependencies.filter((item) => item.kind === "external").sort((a, b) => b.imported_by.length - a.imported_by.length);
  const idle = [...nodes.values()].filter(isIdleInit).length;
  return [
    h("h3", {}, t.start),
    h("p", { class: "hint" }, entries.length ? t.startHint : t.startNone),
    entries.length ? rows(entries, entryRow, 6) : null,
    testEntries.length ? [h("p", { class: "hint", style: "margin-top:12px" }, t.startTests), rows(testEntries, entryRow, 2)].flat() : null,
    cycleSection(),
    core.length ? [h("h3", {}, t.core), h("p", { class: "hint" }, t.coreHint), rows(core, (node) => row({ name: node.module, num: node.in.length, onclick: openModule(node.id) }), 8)].flat() : null,
    libraries.length ? [h("h3", {}, t.libraries), h("p", { class: "hint" }, t.librariesHint), libraryList(libraries)] : null,
    unknownSection(),
    DATA.excluded.length ? [h("h3", {}, t.excluded), rows(DATA.excluded, (item) => row({ name: item.path, note: t.excludedReason[item.reason] }), 5)].flat() : null,
    idle ? h("p", { class: "made" }, t.hiddenInits(idle)) : null,
    h("p", { class: "made", style: idle ? "margin-top:8px" : undefined }, t.made),
  ].flat();
}

function libraryList(libraries) {
  return h("div", { class: "libs" }, libraries.map((library) => h("span", {},
    h("button", { class: "link", onclick: () => setFocus({ ids: new Set(library.imported_by), title: () => t.focusLibrary(library.name) }) }, library.name),
    " ", h("span", { class: "num" }, String(library.imported_by.length)))));
}

function cycleSection() {
  const parts = [h("h3", {}, t.cyclesTitle)];
  if (!model.cycles.length) return [...parts, h("p", { class: "hint" }, t.cyclesNone)];
  for (const strength of ["import_time", "deferred", "type_only"]) {
    const cycles = model.cycles.filter((cycle) => cycle.strength === strength);
    if (!cycles.length) continue;
    parts.push(
      h("p", { style: "margin-top:10px;font-weight:700" }, strength === "import_time" ? h("span", { class: "key cycle" }) : null, t.cycleKind[strength]),
      h("p", { class: "hint" }, t.cycleHint[strength]),
      ...rows(cycles, cycleRow, strength === "import_time" ? 6 : 2),
    );
  }
  if (model.cycles.length > 1) parts.push(h("button", { class: "link more", style: "margin-top:12px", onclick: showAllCycles }, t.cyclesAll));
  return parts;
}

function showCycle(cycle) {
  state.selected = { type: "cycle", id: cycle.id };
  state.query = "";
  setFocus({ ids: new Set(cycle.modules), title: () => t.focusCycle, cycle });
  document.getElementById("content").scrollTop = 0;
}

function showAllCycles() {
  state.selected = null;
  setFocus({ ids: new Set(model.cycles.flatMap((cycle) => cycle.modules)), title: () => t.focusCycles, cycle: {} });
}

function cycleRow(cycle) {
  const names = cycle.example.map((id) => nodes.get(id).module).join(", ");
  const large = cycle.modules.length > cycle.example.length;
  return row({
    name: names, note: large ? t.cycleMembers(plural(cycle.modules.length, t.modules)) : undefined,
    onclick: () => showCycle(cycle),
  });
}

function unknownSection() {
  const parts = [h("h3", {}, t.unknown)];
  if (!DATA.unresolved_imports.length && !DATA.warnings.length) return [...parts, h("p", { class: "hint" }, t.unknownNone)];
  for (const [reason, title] of Object.entries(t.reason)) {
    const found = DATA.unresolved_imports.filter((item) => item.reason === reason);
    if (found.length) parts.push(h("p", { style: "margin-top:10px;font-weight:700" }, title), ...rows(found, unresolvedRow, 3));
  }
  if (DATA.warnings.length) {
    parts.push(h("p", { style: "margin-top:10px;font-weight:700" }, t.warnings));
    if (DATA.warnings.some((item) => item.code === "syntax_error")) parts.push(h("p", { class: "hint" }, t.warningsHint(DATA.tool.python_grammar)));
    parts.push(...rows(DATA.warnings, (item) => row({
      name: item.line ? `${item.path}, ${t.line} ${item.line}` : item.path,
      note: `${t.warningCode[item.code]}: ${item.message}`,
    }), 5));
  }
  return parts;
}

const unresolvedRow = (item) => row({
  name: item.reason === "dynamic" ? t.dynamicImport : item.target,
  note: `${item.path}, ${t.line} ${item.line}`,
  onclick: openModule(item.source),
});

function searchResults(query) {
  const score = (node) => {
    const label = node.label.toLowerCase();
    return label === query ? 0 : label.startsWith(query) ? 1 : node.module.toLowerCase().includes(query) ? 2 : 3;
  };
  const found = [...nodes.values()]
    .filter((node) => node.module.toLowerCase().includes(query) || node.path.toLowerCase().includes(query))
    .sort((a, b) => score(a) - score(b) || b.in.length - a.in.length || byName(a, b));
  const packages = [...groups.values()].filter((group) => group.path && group.path.toLowerCase().includes(query)).slice(0, 5);
  document.getElementById("status").textContent = plural(found.length, t.modules);
  if (!found.length && !packages.length) return [h("p", { class: "hint" }, t.nothingFound)];
  return [
    h("ul", { class: "rows" },
      packages.map((group) => row({ name: `${group.path}/`, num: plural(group.all.length, t.modules), onclick: () => select({ type: "group", id: group.path }) })),
      found.slice(0, LIST_LIMIT).map(moduleRow)),
    found.length > LIST_LIMIT ? h("p", { class: "hint" }, t.refine(LIST_LIMIT)) : null,
  ];
}

function moduleIndex() {
  const all = [...nodes.values()].sort(byName);
  return [
    h("p", { class: "hint" }, t.indexHint),
    h("ul", { class: "rows" }, all.slice(0, LIST_LIMIT).map(moduleRow)),
    all.length > LIST_LIMIT ? h("p", { class: "hint" }, t.refine(LIST_LIMIT)) : null,
  ];
}

const backButton = () => h("button", { class: "back", onclick: () => {
  if (state.selected?.type === "cycle") { state.selected = null; setFocus(null); } else select(null);
} }, planning() ? t.backToPlan : t.back);

function moduleCard(node) {
  const facts = [];
  if (node.entry) facts.push(h("li", {}, `${t.entryFact}: ${node.entry.evidence.map((item) => t.evidence[item.code](item.detail)).join(", ")} (${t.confidence[node.entry.confidence]}).`));
  if (node.cycles.length) {
    const [cycle] = node.cycles;
    facts.push(h("li", {}, h("button", { class: "link", onclick: () => showCycle(cycle) },
      `${t.inCycle}: ${plural(cycle.modules.length, t.modules)}`), `. ${t.cycleHint[cycle.strength]}`));
  }
  if (!node.parsed) facts.push(h("li", {}, t.notParsed));
  if (node.is_test) facts.push(h("li", {}, t.testFact));
  if (node.change) facts.push(h("li", { class: "plan-fact" }, t.changeFact[node.change](node.was)));

  const linkRow = (edge, other) => {
    const target = nodes.get(other);
    const lines = edge.locations.map((place) => place.line);
    const names = [...new Set(edge.locations.flatMap((place) => place.names))].filter((name) => name !== target.label);
    const where = !lines.length ? "" : `${lines.length > 1 ? t.linesShort : t.line} ${lines.slice(0, 6).join(", ")}${lines.length > 6 ? "…" : ""}`;
    const extra = [planning() ? "" : t.strength[edge.strength], edge.resolution === "heuristic" ? t.heuristic : ""].filter(Boolean);
    const gone = edge.change === "removed";
    return row({ name: target.module, num: where || undefined, gone, extra: planning() ? importChoice(edge) : undefined, note: [names.slice(0, 12).join(", ") + (names.length > 12 ? "…" : ""), ...extra].filter(Boolean).join("; "), onclick: openModule(other) });
  };
  const linked = (side) => [...node[side], ...node.removed.filter((edge) => edge[side === "in" ? "target" : "source"] === node.id)];
  const order = (list, side) => [...list].sort((a, b) => byName(nodes.get(a[side]), nodes.get(b[side])));
  const libraries = DATA.external_dependencies.filter((item) => item.kind === "external" && item.imported_by.includes(node.id));
  const unresolved = DATA.unresolved_imports.filter((item) => item.source === node.id);
  return [
    backButton(),
    h("h2", {}, node.module),
    h("p", { class: "path" }, node.change === "created" ? node.path : `${node.path}, ${plural(node.lines, t.lines)}`),
    facts.length ? h("ul", { class: "facts" }, facts) : null,
    state.form?.id === node.id ? moveForm(node) : h("div", { class: "actions" },
      planning() ? moduleActions(node) : h("button", { class: "btn", onclick: () => switchMode("plan", state.selected) }, t.planThis),
      node.in.length + node.out.length ? h("button", { class: "btn", onclick: () => {
        const ids = new Set([node.id, ...node.in.map((edge) => edge.source), ...node.out.map((edge) => edge.target)]);
        setFocus({ ids, title: () => t.focusNeighbours(node.module) });
      } }, t.neighbours) : null),
    h("h3", {}, h("span", { class: "key in" }), `${t.importedBy}: ${node.in.length}`),
    linked("in").length ? rows(order(linked("in"), "source"), (edge) => linkRow(edge, edge.source), 12) : h("p", { class: "hint" }, t.nobody),
    h("h3", {}, h("span", { class: "key out" }), `${t.imports}: ${node.out.length}`),
    linked("out").length ? rows(order(linked("out"), "target"), (edge) => linkRow(edge, edge.target), 12) : h("p", { class: "hint" }, t.nothing),
    libraries.length ? [h("h3", {}, t.libraries), libraryList(libraries)] : null,
    unresolved.length ? [h("h3", {}, t.fromLine), rows(unresolved, (item) => row({
      name: item.reason === "dynamic" ? t.dynamicImport : item.target, num: `${t.line} ${item.line}`, note: t.reason[item.reason],
    }))].flat() : null,
  ].flat();
}

function cycleCard(cycle) {
  const steps = cycle.example.map((id, index) => {
    const next = cycle.example[(index + 1) % cycle.example.length];
    return nodes.get(id).out.find((edge) => edge.target === next);
  });
  return [
    backButton(),
    h("h2", {}, `${t.focusCycle}: ${plural(cycle.modules.length, t.modules)}`),
    h("p", { class: "path" }, `${t.cycleKind[cycle.strength]}. ${t.cycleHint[cycle.strength]}`),
    planning() ? null : h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => switchMode("plan", null, cycle) }, t.planCycle)),
    h("h3", {}, h("span", { class: "key cycle" }), t.shortest),
    h("p", { class: "hint" }, t.shortestHint),
    rows(steps, (edge) => {
      const place = edge.locations.find((item) => item.strength === edge.strength) ?? edge.locations[0];
      return row({
        name: nodes.get(edge.source).module, num: place ? `${t.line} ${place.line}` : undefined,
        note: [t.importsWhat(nodes.get(edge.target).module), planning() ? "" : t.strength[edge.strength]].filter(Boolean).join(", "),
        onclick: openModule(edge.source), extra: planning() ? importChoice(edge) : undefined,
      });
    }, 12),
    h("h3", {}, t.wholeGroup),
    rows(cycle.modules.map((id) => nodes.get(id)), moduleRow, 15),
  ].flat();
}

function groupCard(group) {
  const own = new Set(group.all.map((node) => node.id));
  const tally = (side, other) => {
    const counts = new Map();
    for (const node of group.all) {
      for (const edge of node[side]) {
        if (own.has(edge[other])) continue;
        const outside = nodes.get(edge[other]).group;
        counts.set(outside, (counts.get(outside) ?? 0) + 1);
      }
    }
    return [...counts].sort((a, b) => b[1] - a[1]);
  };
  const groupRow = ([other, count]) => row({
    name: other.path ? `${other.path}/` : DATA.project.name, num: plural(count, t.links),
    onclick: other.path ? () => select({ type: "group", id: other.path }) : undefined,
  });
  const usedBy = tally("in", "source");
  const uses = tally("out", "target");
  const open = state.expanded.has(group.path);
  return [
    backButton(),
    h("h2", {}, `${group.path}/`),
    h("p", { class: "path" }, plural(group.all.filter(isAlive).length, t.modules)),
    state.form?.folder === group.path ? createForm(group.path) : h("div", { class: "actions" },
      planning() ? h("button", { class: "btn", onclick: () => openForm({ folder: group.path }) }, t.newModuleHere) : null,
      h("button", { class: "btn", onclick: () => toggleGroup(group.path) }, open ? t.collapse : t.expand)),
    h("h3", {}, h("span", { class: "key in" }), t.packageUsedBy),
    usedBy.length ? rows(usedBy, groupRow) : h("p", { class: "hint" }, t.nobody),
    h("h3", {}, h("span", { class: "key out" }), t.packageUses),
    uses.length ? rows(uses, groupRow) : h("p", { class: "hint" }, t.nothing),
    h("h3", {}, t.insideGroup),
    rows([...group.all].sort((a, b) => b.in.length - a.in.length || byName(a, b)), (node) => row({ name: node.module, num: node.in.length, gone: !isAlive(node), onclick: openModule(node.id) }), 15),
  ].flat();
}

// --- Start ----------------------------------------------------------------------------------

function drawAll(options) {
  document.documentElement.lang = state.lang;
  document.body.dataset.mode = state.mode;
  document.getElementById("map").setAttribute("aria-label", t.mapLabel);
  drawTop();
  drawZoom();
  drawLegend();
  cy.resize();
  drawMap(options);
  drawPanel();
}

document.addEventListener("keydown", (event) => {
  const typing = event.target instanceof HTMLInputElement && event.target.type !== "checkbox";
  if (event.key === "/" && !typing) {
    event.preventDefault();
    document.getElementById("search").focus();
  } else if (planning() && !typing && (event.ctrlKey || event.metaKey) && event.code === "KeyZ" && !event.shiftKey) {
    event.preventDefault();
    undoPlan();
  } else if (event.key === "Escape") {
    if (state.pick) startPick(null);
    else if (state.form) openForm(null);
    else if (state.query) { state.query = ""; drawPanel(); }
    else if (state.selected && state.selected.type !== "cycle") select(null);
    else if (state.focus) { state.selected = null; setFocus(null); }
  }
});

let resizeTimer;
new ResizeObserver(() => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { cy.resize(); if (fitted) fitMap(); }, 120);
}).observe(document.getElementById("map"));

(async () => {
  // The map is drawn on a canvas and measured before drawing, so fonts have to be ready.
  await Promise.all(["14px 'PT Sans Narrow'", "15px 'PT Sans'", "bold 17px 'PT Sans'"].map((font) => document.fonts.load(font, "abcабв"))).catch(() => {});
  autoExpand(COMFORTABLE, false);
  if (state.expanded.size === 1 && rootGroup.groups.every((group) => group.isTest)) autoExpand(COMFORTABLE, true);
  loadStoredPlan();
  drawAll();
  let wanted = "";
  try { wanted = decodeURIComponent(location.hash.slice(1)); } catch { /* malformed address */ }
  if (nodes.has(wanted)) select({ type: "module", id: wanted });
})();
