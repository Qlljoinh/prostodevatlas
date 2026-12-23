"use strict";
// Turns analysis data into linked objects the map can use. The same code serves the real
// project and the planned one, so both views always follow the same rules.

const COLORS = {
  sea: "#d6e4e9", table: "#eceff0", ink: "#1d2830", muted: "#56646d", road: "#96a1a2",
  out: "#1b5fae", in: "#a84e10", cycle: "#c1272d", plan: "#1d7a46", paper: "#ffffff",
  land: { fill: "#f5f2ea", border: "#c9c2b0" },
  tints: [
    { fill: "#f7edbd", border: "#cdb95c" },
    { fill: "#d9e8c4", border: "#9fba78" },
    { fill: "#f6d8d0", border: "#d79c8e" },
    { fill: "#e2d9ec", border: "#b09dca" },
    { fill: "#f9ddb8", border: "#d9a864" },
    { fill: "#e6dfd0", border: "#b9ac90" },
  ],
};
const STRENGTHS = ["import_time", "deferred", "type_only"];

const pairKey = (source, target) => `${source}\n${target}`;
const isIdleInit = (node) => node.kind === "python_package" && !node.in.length && !node.out.length && !node.change;
const isAlive = (node) => node.change !== "deleted";

/** `reference` is a model whose colours should be kept. */
function buildModel(data, reference) {
  const nodes = new Map(data.nodes.map((node) => [node.id, { ...node, out: [], in: [], removed: [], cycles: [] }]));
  for (const edge of data.edges) {
    const source = nodes.get(edge.source);
    const target = nodes.get(edge.target);
    if (edge.change === "removed") {
      source.removed.push(edge);
      target.removed.push(edge);
    } else {
      source.out.push(edge);
      target.in.push(edge);
    }
  }
  for (const cycle of data.cycles) for (const id of cycle.modules) nodes.get(id).cycles.push(cycle);
  for (const entry of data.entry_points) nodes.get(entry.module).entry = entry;

  const cyclePairs = new Map();
  for (const cycle of [...data.cycles].reverse()) {
    const members = new Set(cycle.modules);
    for (const id of members) {
      for (const edge of nodes.get(id).out) {
        if (members.has(edge.target)) cyclePairs.set(pairKey(edge.source, edge.target), cycle.strength);
      }
    }
  }

  const groups = buildGroups(nodes);
  if (reference) keepTints(groups, reference.groups);
  else assignTints(groups.get(""));
  return {
    nodes, groups, cyclePairs, rootGroup: groups.get(""), edges: data.edges, cycles: data.cycles,
    summary: {
      modules: [...nodes.values()].filter(isAlive).length,
      links: data.edges.filter((edge) => edge.change !== "removed").length,
    },
  };
}

function buildGroups(nodes) {
  const groups = new Map();
  const root = { path: "", name: "", groups: [], modules: [], parent: null };
  groups.set("", root);
  const ensure = (path) => {
    if (groups.has(path)) return groups.get(path);
    const cut = path.lastIndexOf("/");
    const parent = ensure(cut < 0 ? "" : path.slice(0, cut));
    const group = { path, name: path.slice(cut + 1), groups: [], modules: [], parent };
    parent.groups.push(group);
    groups.set(path, group);
    return group;
  };
  for (const node of nodes.values()) ensure(node.package).modules.push(node);

  // "src" that only holds "src/app" is not worth a border of its own.
  const compress = (group) => {
    group.groups.forEach(compress);
    if (group === root || group.modules.length || group.groups.length !== 1) return;
    const [only] = group.groups;
    groups.delete(only.path);
    Object.assign(group, { path: only.path, name: `${group.name}/${only.name}`, groups: only.groups, modules: only.modules });
    group.groups.forEach((child) => { child.parent = group; });
  };
  compress(root);
  groups.clear();
  const register = (group) => {
    groups.set(group.path, group);
    group.groups.forEach(register);
    group.all = [...group.modules, ...group.groups.flatMap((child) => child.all)];
    group.isTest = group.all.every((node) => node.is_test);
    for (const node of group.modules) node.group = group;
  };
  register(root);
  return groups;
}

/** Colour the level at which the project really branches, like countries on a political map. */
function assignTints(root) {
  let level = root;
  const countries = [];
  const size = (group) => group.all.filter((node) => !node.is_test).length;
  const half = size(root) / 2;
  for (;;) {
    const main = level.groups.find((group) => size(group) > half && group.groups.length > 1);
    countries.push(...level.groups.filter((group) => group !== main));
    if (!main) break;
    main.tint = COLORS.land;
    level = main;
  }
  const paint = (group, tint) => { group.tint = tint; group.groups.forEach((child) => paint(child, tint)); };
  countries.forEach((group, index) => paint(group, COLORS.tints[index % COLORS.tints.length]));
}

/** A planned change must not repaint the packages it does not touch. */
function keepTints(groups, known) {
  let next = known.size;
  for (const group of groups.values()) {
    if (!group.path) continue;
    const inherited = group.parent.tint === COLORS.land ? undefined : group.parent.tint;
    const wrapsKnown = group.groups.some((child) => known.has(child.path));
    group.tint = known.get(group.path)?.tint
      ?? (wrapsKnown ? COLORS.land : inherited ?? COLORS.tints[next++ % COLORS.tints.length]);
  }
}

// --- Cycles: the same algorithm as analyzers/cycles.py, a test compares the two -----------------

function findCycles(edges) {
  const found = [];
  const seen = new Set();
  STRENGTHS.forEach((strength, limit) => {
    const targets = new Map();
    for (const edge of edges) {
      if (edge.change === "removed" || STRENGTHS.indexOf(edge.strength) > limit) continue;
      if (!targets.has(edge.source)) targets.set(edge.source, []);
      targets.get(edge.source).push(edge.target);
    }
    for (const component of components(targets)) {
      const modules = component.sort();
      const key = modules.join("\n");
      if (modules.length < 2 || seen.has(key)) continue;
      seen.add(key);
      found.push({ strength, modules, example: shortestCycle(targets, modules) });
    }
  });
  const order = (a, b) => STRENGTHS.indexOf(a.strength) - STRENGTHS.indexOf(b.strength)
    || a.modules.length - b.modules.length || compareLists(a.modules, b.modules);
  return found.sort(order).map((cycle, index) => ({ id: `cycle-${index + 1}`, ...cycle }));
}

function compareLists(a, b) {
  const index = a.findIndex((item, position) => item !== b[position]);
  return index < 0 ? 0 : a[index] < b[index] ? -1 : 1;
}

/** Tarjan's strongly connected components, without recursion. */
function components(targets) {
  const index = new Map();
  const low = new Map();
  const onStack = new Set();
  const stack = [];
  const result = [];
  for (const start of targets.keys()) {
    if (index.has(start)) continue;
    const work = [[start, 0]];
    while (work.length) {
      const frame = work[work.length - 1];
      const [node, position] = frame;
      if (position === 0) {
        index.set(node, index.size);
        low.set(node, index.get(node));
        stack.push(node);
        onStack.add(node);
      }
      const next = targets.get(node) ?? [];
      if (position < next.length) {
        frame[1]++;
        const target = next[position];
        if (!index.has(target)) work.push([target, 0]);
        else if (onStack.has(target)) low.set(node, Math.min(low.get(node), index.get(target)));
        continue;
      }
      work.pop();
      if (work.length) {
        const [parent] = work[work.length - 1];
        low.set(parent, Math.min(low.get(parent), low.get(node)));
      }
      if (low.get(node) === index.get(node)) {
        const component = stack.splice(stack.lastIndexOf(node));
        component.forEach((item) => onStack.delete(item));
        result.push(component);
      }
    }
  }
  return result;
}

function shortestCycle(targets, modules) {
  const members = new Set(modules);
  const near = new Map(modules.map((id) => [id, [...new Set(targets.get(id))].filter((other) => members.has(other)).sort()]));
  let best = [];
  for (const start of modules) {
    const path = pathBack(near, start, best.length || modules.length + 1);
    if (path.length && (!best.length || path.length < best.length)) best = path;
    if (best.length === 2) break;
  }
  return best;
}

function pathBack(near, start, limit) {
  const previous = new Map();
  const queue = [[start, 1]];
  for (let head = 0; head < queue.length; head++) {
    const [node, length] = queue[head];
    if (length > limit) return [];
    for (const target of near.get(node)) {
      if (target === start) {
        const path = [node];
        while (path[path.length - 1] !== start) path.push(previous.get(path[path.length - 1]));
        return path.reverse();
      }
      if (!previous.has(target)) {
        previous.set(target, node);
        queue.push([target, length + 1]);
      }
    }
  }
  return [];
}
