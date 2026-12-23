"use strict";
// Layered layout for nested packages. Importers go above what they import, so entry points
// end up at the top and foundations at the bottom. Fully deterministic.
//
// Item: { key, w, h, group?: { children: Item[], ... } }. Fills in x, y (top-left, relative
// to the parent), and w, h for expanded groups.

const GAP_X = 14;
const GAP_Y = 30;
const PAD = 16;
const HEADER = 32;
const STEP = 26;

/**
 * @param {Item} root        expanded group that holds everything
 * @param {Array} links      [{ from: [root, ..., item], to: [root, ..., item], weight }]
 * @param {number} aspect    desired width / height
 */
function layoutTree(root, links, aspect) {
  // An arrow between two distant modules orders the ancestors where their paths split.
  const perGroup = new Map();
  for (const { from, to, weight } of links) {
    let depth = 0;
    while (from[depth] === to[depth]) depth++;
    const owner = from[depth - 1];
    if (!perGroup.has(owner)) perGroup.set(owner, new Map());
    const pairs = perGroup.get(owner);
    const targets = pairs.get(from[depth]) ?? new Map();
    targets.set(to[depth], (targets.get(to[depth]) ?? 0) + weight);
    pairs.set(from[depth], targets);
  }
  const visit = (item, ratio) => {
    for (const child of item.children) if (child.children) visit(child, 1.5);
    arrange(item, perGroup.get(item) ?? new Map(), ratio);
  };
  visit(root, aspect);
}

function arrange(group, pairs, aspect) {
  const items = group.children;
  const linked = new Set();
  for (const [from, targets] of pairs) for (const to of targets.keys()) linked.add(from).add(to);
  const isolated = items.filter((item) => !linked.has(item));
  const layers = orderLayers(assignLayers(items.filter((item) => linked.has(item)), pairs), pairs);
  if (isolated.length) layers.push(isolated.sort((a, b) => b.h - a.h));

  // Rows are packed for a range of widths; the one closest to the wanted shape wins.
  const widest = Math.max(1, ...items.map((item) => item.w));
  const everything = Math.max(widest, layers.flat().reduce((sum, item) => sum + item.w + GAP_X, 0));
  let best = null;
  for (let limit = widest; ; limit *= 1.12) {
    const rows = pack(layers, Math.min(limit, everything));
    const width = Math.max(group.minWidth ?? 0, ...rows.map((row) => row.w)) + PAD * 2;
    const height = rows.reduce((sum, row) => sum + row.h + GAP_Y, PAD + (group.header ? HEADER : 0));
    const miss = Math.abs(Math.log(width / height / aspect));
    if (!best || miss < best.miss) best = { rows, miss };
    if (limit >= everything) break;
  }

  const inner = Math.max(group.minWidth ?? 0, ...best.rows.map((row) => row.w));
  let y = group.header ? HEADER + PAD / 2 : 0;
  for (const row of best.rows) {
    const shift = PAD + (inner - row.w) / 2;
    for (const cell of row.cells) {
      cell.item.x = shift + cell.x;
      cell.item.y = y + cell.y;
    }
    y += row.h + GAP_Y;
  }
  group.w = inner + PAD * 2;
  group.h = y - GAP_Y + PAD;
}

/** Break mutual links, then put every item one layer below its lowest importer. */
function assignLayers(items, pairs) {
  const order = breakCycles(items, pairs);
  const rank = new Map(order.map((item, index) => [item, index]));
  const layerOf = new Map(items.map((item) => [item, 0]));
  for (const item of order) {
    for (const target of pairs.get(item)?.keys() ?? []) {
      if (rank.get(target) > rank.get(item)) {
        layerOf.set(target, Math.max(layerOf.get(target), layerOf.get(item) + 1));
      }
    }
  }
  const layers = [];
  for (const item of items) (layers[layerOf.get(item)] ??= []).push(item);
  return layers.filter(Boolean);
}

/** Eades–Lin–Smyth heuristic: an order in which few links point backwards. */
function breakCycles(items, pairs) {
  const incoming = new Map(items.map((item) => [item, new Map()]));
  const outgoing = new Map(items.map((item) => [item, new Map()]));
  for (const [from, targets] of pairs) {
    for (const [to, weight] of targets) {
      outgoing.get(from).set(to, weight);
      incoming.get(to).set(from, weight);
    }
  }
  const total = (links) => [...links.values()].reduce((sum, weight) => sum + weight, 0);
  const left = new Set(items);
  const head = [];
  const tail = [];
  const take = (item, list) => {
    list.push(item);
    left.delete(item);
    for (const to of outgoing.get(item).keys()) incoming.get(to).delete(item);
    for (const from of incoming.get(item).keys()) outgoing.get(from).delete(item);
  };
  while (left.size) {
    let moved = true;
    while (moved) {
      moved = false;
      for (const item of left) {
        if (!outgoing.get(item).size) { take(item, tail); moved = true; }
        else if (!incoming.get(item).size) { take(item, head); moved = true; }
      }
    }
    let best = null;
    let bestScore = -Infinity;
    for (const item of left) {
      const score = total(outgoing.get(item)) - total(incoming.get(item));
      if (score > bestScore) { best = item; bestScore = score; }
    }
    if (best) take(best, head);
  }
  return [...head, ...tail.reverse()];
}

/** Reduce crossings: keep items near the average position of their neighbours. */
function orderLayers(layers, pairs) {
  const neighbours = new Map();
  const add = (a, b) => (neighbours.get(a) ?? neighbours.set(a, []).get(a)).push(b);
  for (const [from, targets] of pairs) for (const to of targets.keys()) { add(from, to); add(to, from); }
  const place = new Map();
  const remember = (layer) => {
    const width = layer.reduce((sum, item) => sum + item.w, 0);
    let x = -width / 2;
    for (const item of layer) { place.set(item, x + item.w / 2); x += item.w; }
  };
  layers.forEach(remember);
  for (let sweep = 0; sweep < 8; sweep++) {
    const down = sweep % 2 === 0;
    for (const layer of down ? layers : [...layers].reverse()) {
      const mean = new Map(layer.map((item) => {
        const near = neighbours.get(item).filter((other) => !layer.includes(other));
        const sum = near.reduce((acc, other) => acc + place.get(other), 0);
        return [item, near.length ? sum / near.length : place.get(item)];
      }));
      layer.sort((a, b) => mean.get(a) - mean.get(b));
      remember(layer);
    }
  }
  return layers;
}

/**
 * Pack layers into rows no wider than the limit. A narrow layer shares its row with the
 * next ones, each a step lower, so an import still always leads downwards.
 */
function pack(layers, limit) {
  const rows = [];
  let row = null;
  for (const layer of layers) {
    for (const block of splitLayer(layer, limit)) {
      const joins = row && row.w + GAP_X * 2 + block.w <= limit;
      if (!joins) rows.push((row = { cells: [], w: 0, h: 0, step: 0 }));
      const x = joins ? row.w + GAP_X * 2 : 0;
      const y = joins ? (row.step += STEP) : 0;
      for (const cell of block.cells) row.cells.push({ item: cell.item, x: x + cell.x, y: y + cell.y });
      row.w = x + block.w;
      row.h = Math.max(row.h, y + block.h);
    }
  }
  return rows;
}

/** Lay one layer out in blocks no wider than the limit; small items stack next to tall ones. */
function splitLayer(layer, limit) {
  const height = Math.max(...layer.map((item) => item.h));
  const columns = [];
  for (const item of layer) {
    const column = columns[columns.length - 1];
    if (column && column.h + GAP_Y + item.h <= height) {
      column.items.push(item);
      column.h += GAP_Y + item.h;
      column.w = Math.max(column.w, item.w);
    } else {
      columns.push({ items: [item], w: item.w, h: item.h });
    }
  }
  const total = columns.reduce((sum, column) => sum + column.w + GAP_X, -GAP_X);
  // Even blocks look better than full ones followed by a single leftover.
  const target = total <= limit ? limit : total / Math.ceil(total / limit);
  const blocks = [];
  let block = null;
  for (const column of columns) {
    const full = block && (block.w + GAP_X + column.w / 2 > target || block.w + GAP_X + column.w > limit);
    if (!block || full) blocks.push((block = { cells: [], w: -GAP_X, h: 0 }));
    const x = block.w + GAP_X;
    let y = 0;
    for (const item of column.items) {
      block.cells.push({ item, x: x + (column.w - item.w) / 2, y });
      y += item.h + GAP_Y;
    }
    block.w = x + column.w;
    block.h = Math.max(block.h, column.h);
  }
  return blocks;
}
