"use strict";
// The planning model: a list of steps and pure functions over it. No interface code here.
//
// Steps:
//   { type: "move",   module, path }          move or rename; `path` is the new file
//   { type: "create", module, path }          `module` is an invented reference, "new:1"
//   { type: "delete", module }
//   { type: "link",   from, to, strength }    the wanted import; null means "no import"
//   { type: "note",   text }
// Every step also has `id` and `done`. Modules are referred to by their file path at the time
// of planning, so a saved plan stays readable and survives a new analysis.

const PLAN_FORMAT = "prostodevatlas-plan";
const TEST_PATH = /(^|\/)(tests?|testing)\/|(^|\/)(test_[^/]*|[^/]*_test|conftest)\.py$/;

const splitPath = (path) => {
  const cut = path.lastIndexOf("/");
  return { package: cut < 0 ? "" : path.slice(0, cut), label: path.slice(cut + 1).replace(/\.py$/, "") };
};

/**
 * Apply the steps to the analysis data. Returns data of the same shape, plus `info`:
 * step id -> { state, module?, from?, to? } with resolved node ids.
 * State: "planned", "in_code" (already true in the analyzed code), "stale" (refers to a module
 * that is gone) or "conflict" (the new path is taken).
 */
function applyPlan(data, steps) {
  const nodes = new Map(data.nodes.map((node) => [node.id, { ...node }]));
  const idByPath = new Map(data.nodes.map((node) => [node.path, node.id]));
  const byReference = new Map();
  const resolve = (reference) => byReference.get(reference) ?? idByPath.get(reference);
  const taken = (path, except) => [...nodes.values()].some((node) => node.path === path && node.id !== except && isAlive(node));
  const importName = importNamer(data);
  const info = new Map();
  const each = (type, action) => steps.filter((step) => step.type === type).forEach((step) => info.set(step.id, action(step)));

  each("note", () => ({ state: "planned" }));
  each("delete", (step) => {
    const module = resolve(step.module);
    if (!module) return { state: step.module.startsWith("new:") ? "stale" : "in_code" };
    nodes.get(module).change = "deleted";
    return { state: "planned", module };
  });
  each("move", (step) => {
    let module = resolve(step.module);
    // The plan may leave a new file at the old path. Once both exist, the move has happened.
    const replaced = idByPath.has(step.path) && steps.some((other) => other.type === "create" && other.path === step.module);
    if (!module || replaced) {
      module = idByPath.get(step.path);
      if (!module) return { state: "stale" };
      byReference.set(step.module, module); // later steps may still use the old path
      return { state: "in_code", module };
    }
    const node = nodes.get(module);
    if (node.path === step.path) return { state: "in_code", module };
    if (taken(step.path, module)) return { state: "conflict", module };
    if (!node.change) node.change = "moved";
    Object.assign(node, { was: node.path, path: step.path, module: importName(step.path), is_test: TEST_PATH.test(step.path) }, splitPath(step.path));
    return { state: "planned", module };
  });
  each("create", (step) => {
    const existing = idByPath.get(step.path);
    if (existing && nodes.get(existing).path === step.path && isAlive(nodes.get(existing))) {
      byReference.set(step.module, existing);
      return { state: "in_code", module: existing };
    }
    if (taken(step.path)) return { state: "conflict" };
    nodes.set(step.module, {
      id: step.module, path: step.path, module: importName(step.path), ...splitPath(step.path), lines: 0, parsed: true,
      kind: step.path.endsWith("__init__.py") ? "python_package" : "python_module",
      is_test: TEST_PATH.test(step.path), change: "created",
    });
    byReference.set(step.module, step.module);
    return { state: "planned", module: step.module };
  });

  const edges = new Map(data.edges.map((edge) => [pairKey(edge.source, edge.target), { ...edge }]));
  each("link", (step) => {
    const from = resolve(step.from);
    const to = resolve(step.to);
    if (!from || !to) return { state: step.strength ? "stale" : "in_code", from, to };
    const key = pairKey(from, to);
    const edge = edges.get(key);
    if ((edge?.strength ?? null) === step.strength) return { state: "in_code", from, to };
    if (!step.strength) edge.change = "removed";
    else if (edge) Object.assign(edge, { was: edge.strength, strength: step.strength, change: "changed" });
    else edges.set(key, { source: from, target: to, kind: "imports", strength: step.strength, resolution: "exact", locations: [], change: "added" });
    return { state: "planned", from, to };
  });
  for (const [key, edge] of edges) {
    if (isAlive(nodes.get(edge.source)) && isAlive(nodes.get(edge.target))) continue;
    if (edge.change === "added") edges.delete(key);
    else edge.change = "removed";
  }

  const result = { ...data, nodes: [...nodes.values()], edges: [...edges.values()], info };
  result.cycles = findCycles(result.edges);
  return result;
}

/** Import names depend on source roots; learn them from modules that are already there. */
function importNamer(data) {
  const roots = new Set([""]);
  for (const node of data.nodes) {
    const parts = node.path.replace(/(\/__init__)?\.py$/, "").split("/");
    roots.add(parts.slice(0, parts.length - node.module.split(".").length).join("/"));
  }
  const sorted = [...roots].sort((a, b) => b.length - a.length);
  return (path) => {
    const root = sorted.find((item) => !item || path.startsWith(`${item}/`));
    return path.slice(root ? root.length + 1 : 0).replace(/(\/__init__)?\.py$/, "").replaceAll("/", ".");
  };
}

/**
 * Where the code has to be edited for a step: { places: [{ path, lines }], hints: [[code, ...]] }.
 * Paths are the current ones, because this is what the reader has open in the editor.
 */
function workFor(step, data, planned) {
  const details = planned.info.get(step.id);
  const places = new Map();
  const hints = [];
  const add = (locations) => locations.forEach(({ path, line }) => {
    if (!places.has(path)) places.set(path, new Set());
    places.get(path).add(line);
  });
  if (details?.state === "planned") {
    const base = data.nodes.find((node) => node.id === details.module);
    const node = planned.nodes.find((item) => item.id === details.module);
    if (step.type === "move" && base) {
      data.edges.filter((edge) => edge.target === base.id).forEach((edge) => add(edge.locations));
      if (base.package !== node.package) {
        data.edges.filter((edge) => edge.source === base.id).forEach((edge) => add(edge.locations.filter((place) => place.relative)));
      }
      for (const item of data.entry_points.find((entry) => entry.module === base.id)?.evidence ?? []) {
        if (item.code === "declared_script") hints.push(["script", item.detail, item.path]);
      }
    }
    if (step.type === "delete") data.edges.filter((edge) => edge.target === details.module).forEach((edge) => add(edge.locations));
    if (step.type === "link") {
      const edge = data.edges.find((item) => item.source === details.from && item.target === details.to);
      const rank = STRENGTHS.indexOf(step.strength);
      if (!edge) hints.push(["addImport", planned.nodes.find((item) => item.id === details.from).path]);
      else add(edge.locations.filter((place) => rank < 0 || STRENGTHS.indexOf(place.strength) !== rank));
    }
    if (step.type === "move" || step.type === "create") {
      for (const folder of missingInits(node.package, data.nodes, planned.nodes)) hints.push(["needsInit", folder]);
    }
  }
  return {
    places: [...places].map(([path, lines]) => ({ path, lines: [...lines].sort((a, b) => a - b) })).sort((a, b) => (a.path < b.path ? -1 : 1)),
    hints,
  };
}

/** New directories inside a regular package have to become packages too. */
function missingInits(folder, now, planned) {
  const files = new Set(planned.filter(isAlive).map((node) => node.path));
  const missing = [];
  for (; folder; folder = splitPath(folder).package) {
    if (files.has(`${folder}/__init__.py`)) return missing.reverse();
    if (now.some((node) => node.path.startsWith(`${folder}/`))) return []; // works without it already
    missing.push(folder);
  }
  return [];
}

/** Compare the project with the plan. A cycle that only got smaller or weaker is not a new one. */
function planImpact(before, after) {
  const count = (cycles, strength) => cycles.filter((cycle) => cycle.strength === strength).length;
  const covers = (big, small) => STRENGTHS.indexOf(big.strength) <= STRENGTHS.indexOf(small.strength)
    && small.modules.every((id) => big.modules.includes(id));
  return {
    rows: [
      ["modules", before.summary.modules, after.summary.modules],
      ["links", before.summary.links, after.summary.links],
      ...STRENGTHS.map((strength) => [strength, count(before.cycles, strength), count(after.cycles, strength)]),
    ],
    appeared: after.cycles.filter((cycle) => !before.cycles.some((old) => covers(old, cycle))),
  };
}

/** Check a new file path. Returns { path } or { error }. */
function checkPath(folder, name, nodes, except) {
  const cleanFolder = folder.trim().replaceAll("\\", "/").replace(/^\/+|\/+$/g, "");
  const cleanName = name.trim().replace(/\.py$/, "");
  if (!/^[\p{L}_][\p{L}\p{N}_]*$/u.test(cleanName)) return { error: "badName" };
  if (cleanFolder && !cleanFolder.split("/").every((part) => /^[\p{L}\p{N}_-]+$/u.test(part))) {
    // Existing directories may have unusual names; only new ones are checked strictly.
    if (![...nodes.values()].some((node) => node.package === cleanFolder)) return { error: "badPackage" };
  }
  const path = `${cleanFolder ? `${cleanFolder}/` : ""}${cleanName}.py`;
  const busy = [...nodes.values()].some((node) => node.path === path && node.id !== except && isAlive(node));
  return busy ? { error: "taken" } : { path };
}

/** Read a saved plan. The file may come from anyone, so only known fields are taken. */
function parsePlan(text) {
  const data = JSON.parse(text);
  if (data?.format !== PLAN_FORMAT || data.version !== 1 || !Array.isArray(data.steps)) throw new Error("not a plan");
  const fields = { move: ["module", "path"], create: ["module", "path"], delete: ["module"], link: ["from", "to"], note: ["text"] };
  const steps = data.steps.map((raw, index) => {
    const names = Object.hasOwn(fields, raw?.type) ? fields[raw.type] : null;
    if (!names || names.some((name) => typeof raw[name] !== "string" || !raw[name] || raw[name].length > 2000)) throw new Error("bad step");
    const step = { id: index + 1, type: raw.type, done: raw.done === true };
    for (const name of names) step[name] = raw[name];
    if (raw.type === "create" && !/^new:\d+$/.test(raw.module)) throw new Error("bad step");
    if (raw.type === "link") step.strength = STRENGTHS.includes(raw.strength) ? raw.strength : null;
    return step;
  });
  return { project: typeof data.project === "string" ? data.project : "", steps };
}

function serializePlan(project, steps) {
  const saved = steps.map(({ id, ...step }) => step);
  return `${JSON.stringify({ format: PLAN_FORMAT, version: 1, project, steps: saved }, null, 2)}\n`;
}
