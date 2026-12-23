"use strict";
// The planning tab: turns clicks and dragging into steps of a plan. Rules live in plan.js.

const plan = {
  steps: [], // never edited in place, so older versions stay valid for undo
  history: [],
  applied: null, // result of applyPlan
  model: null,
  message: null,
  stored: true,
  open: new Set(), // steps whose list of files is unfolded
};
const realNodes = new Map(DATA.nodes.map((node) => [node.id, node]));
const STORE_KEY = `prostodevatlas-plan:${location.pathname}:${DATA.project.name}`;

const infoOf = (step) => plan.applied.info.get(step.id);
const isDone = (step) => step.done || infoOf(step)?.state === "in_code";
const plannedNode = (id) => plan.model.nodes.get(id);
/** How a module is called inside a step: by its file, or "new:1" if there is no file yet. */
const referenceTo = (id) => realNodes.get(id)?.path ?? id;
const findStep = (type, matches) => plan.steps.find((step) => step.type === type && infoOf(step).state !== "in_code" && matches(infoOf(step)));
const canMove = (id) => isAlive(nodes.get(id)) && nodes.get(id).kind !== "python_package";

// --- Changing the plan ----------------------------------------------------------------------

function rebuildPlan() {
  plan.applied = applyPlan(DATA, plan.steps);
  plan.model = buildModel(plan.applied, reality);
}
rebuildPlan();

/** `onlyList`: the change does not touch the map, for example a done mark. */
function changePlan(steps, { onlyList = false } = {}) {
  plan.history = [...plan.history.slice(-99), plan.steps];
  setSteps(steps, onlyList);
}

function undoPlan() {
  if (plan.history.length) setSteps(plan.history.pop());
}

function setSteps(steps, onlyList = false) {
  const before = plan.model;
  plan.steps = steps;
  plan.message = null;
  state.form = null;
  state.notice = null;
  rebuildPlan();
  storePlan();
  useModel(plan.model);
  const sameView = adaptState(before);
  drawTop();
  if (!onlyList) drawMap(sameView ? { keep: true, smooth: true } : {});
  drawPanel(true);
}

const nextStep = (type, fields) => ({ id: Math.max(0, ...plan.steps.map((step) => step.id)) + 1, type, done: false, ...fields });
const without = (step) => plan.steps.filter((other) => other !== step);
const replaced = (step, fields) => plan.steps.map((other) => (other === step ? { ...step, ...fields } : other));

/**
 * After a switch to another model some things on the screen may be gone. Returns false when
 * the map shows something else now and has to be fitted again.
 */
function adaptState(before) {
  let sameView = true;
  if (state.selected?.type === "module" && !nodes.has(state.selected.id)) state.selected = null;
  if (state.selected?.type === "group" && !groups.has(state.selected.id)) state.selected = null;
  if (state.pick && !nodes.has(state.pick)) state.pick = null;
  const known = state.focus?.cycle;
  if (known) {
    const cycle = known.modules ? sameCycle(known) : {};
    if (cycle && model.cycles.length) {
      state.focus = { ...state.focus, cycle, ids: new Set(cycle.modules ?? model.cycles.flatMap((item) => item.modules)) };
      if (state.selected?.type === "cycle") state.selected = { type: "cycle", id: cycle.id };
    } else {
      if (state.selected?.type === "cycle") state.selected = null;
      state.focus = null;
      state.expanded = state.before;
      state.notice = () => (known.modules ? t.cycleGone : t.cyclesNone);
      sameView = false;
    }
  }
  // Packages that appear with the plan are shown open, and nothing open stays inside a closed one.
  for (const path of groups.keys()) if (!before.groups.has(path)) state.expanded.add(path);
  const open = [...state.expanded].map((path) => groups.get(path)?.parent);
  if (state.selected?.type === "module") open.push(nodes.get(state.selected.id).group);
  for (const start of open) for (let group = start; group; group = group.parent) state.expanded.add(group.path);
  return sameView;
}

/** The same cycle in the current model, or what is left of it. */
function sameCycle(cycle) {
  const members = new Set(cycle.modules);
  const inside = model.cycles.filter((item) => item.modules.every((id) => members.has(id)));
  return inside.sort((a, b) => b.modules.length - a.modules.length)[0];
}

function moveModule(id, path) {
  const created = findStep("create", (info) => info.module === id);
  if (created) return changePlan(replaced(created, { path }));
  const step = findStep("move", (info) => info.module === id);
  if (realNodes.get(id).path === path) return step && changePlan(without(step));
  if (step) return changePlan(replaced(step, { path, done: false }));
  changePlan([...plan.steps, nextStep("move", { module: referenceTo(id), path })]);
}

function createModule(path) {
  const used = plan.steps.filter((step) => step.type === "create").map((step) => Number(step.module.slice(4)));
  const module = `new:${Math.max(0, ...used) + 1}`;
  changePlan([...plan.steps, nextStep("create", { module, path })]);
  select({ type: "module", id: module });
}

function deleteModule(id) {
  const created = findStep("create", (info) => info.module === id);
  if (created) return removeStep(created);
  const rest = plan.steps.filter((step) => {
    const { state: status, module, from, to } = infoOf(step);
    return status === "in_code" || ![module, from, to].includes(id);
  });
  changePlan([...rest, nextStep("delete", { module: referenceTo(id) })]);
}

/** strength null: there should be no import. */
function setImport(from, to, strength) {
  const step = findStep("link", (info) => info.from === from && info.to === to);
  const now = DATA.edges.find((edge) => edge.source === from && edge.target === to)?.strength ?? null;
  if (now === strength) return step && changePlan(without(step));
  if (step) return changePlan(replaced(step, { strength, done: false }));
  changePlan([...plan.steps, nextStep("link", { from: referenceTo(from), to: referenceTo(to), strength })]);
}

function removeStep(step) {
  // Imports of a module that will not be created make no sense without it.
  const orphan = (other) => step.type === "create" && other.type === "link" && [other.from, other.to].includes(step.module);
  changePlan(plan.steps.filter((other) => other !== step && !orphan(other)), { onlyList: step.type === "note" });
}

function raiseStep(step) {
  const index = plan.steps.indexOf(step);
  const steps = without(step);
  steps.splice(index - 1, 0, step);
  changePlan(steps);
}

// --- Saving ---------------------------------------------------------------------------------

function storePlan() {
  try {
    if (plan.steps.length) localStorage.setItem(STORE_KEY, serializePlan(DATA.project.name, plan.steps));
    else localStorage.removeItem(STORE_KEY);
    plan.stored = true;
  } catch { plan.stored = false; /* no storage in an embedded preview or a private window */ }
}

function loadStoredPlan() {
  try {
    const text = localStorage.getItem(STORE_KEY);
    if (text) plan.steps = parsePlan(text).steps;
  } catch { /* nothing to restore */ }
  rebuildPlan();
}

async function openPlanFile(file) {
  let loaded;
  try {
    loaded = parsePlan(await file.text());
  } catch {
    plan.message = () => t.badPlan(file.name);
    return drawPanel(true);
  }
  changePlan(loaded.steps);
  if (loaded.project !== DATA.project.name) plan.message = () => t.otherProject(loaded.project);
  drawPanel();
}

function planAsList() {
  const lines = [`# ${t.planOf(DATA.project.name)}`, ""];
  for (const step of plan.steps) {
    lines.push(`- [${isDone(step) ? "x" : " "}] ${describeStep(step)}`);
    if (!isDone(step)) lines.push(...workLines(step).map((line) => `  - ${line}`));
  }
  return `${lines.join("\n")}\n`;
}

async function copyPlan() {
  const text = planAsList();
  let copied = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Not allowed in an embedded preview; the older way may still work.
    const area = h("textarea", { style: "position:fixed;opacity:0" });
    area.value = text;
    document.body.append(area);
    area.select();
    copied = document.execCommand("copy");
    area.remove();
  }
  if (!copied) download("plan.md", new Blob([text], { type: "text/markdown" }));
  plan.message = () => (copied ? t.copied : t.savedInstead);
  drawPanel(true);
}

// --- Modes ----------------------------------------------------------------------------------

function switchMode(mode, selection = null, cycle = null) {
  const before = model;
  if (state.focus) { state.focus = null; state.expanded = state.before; }
  Object.assign(state, { mode, selected: selection, query: "", tab: "overview", form: null, pick: null, notice: null });
  plan.message = null;
  useModel(planning() ? plan.model : reality);
  adaptState(before);
  cy.autoungrabify(!planning());
  drawAll(before === model ? { keep: true } : { keep: true, smooth: true });
  const same = cycle && sameCycle(cycle);
  if (same) showCycle(same);
}

function openForm(form) {
  state.form = form;
  drawPanel(true);
  if (!form) return;
  const field = document.querySelector(form.note ? `[data-key="edit:${form.note}"]` : '[data-key="file-name"]');
  field.focus();
  field.select();
}

function startPick(id) {
  state.pick = id;
  state.query = "";
  state.form = null;
  drawBanner();
  drawPanel(id === null);
}

function finishPick(target) {
  const source = state.pick;
  if (target === source || !isAlive(nodes.get(target))) return;
  state.pick = null;
  state.query = "";
  const exists = nodes.get(source).out.some((edge) => edge.target === target);
  if (exists) state.notice = () => t.alreadyImports(nodes.get(source).module, nodes.get(target).module);
  else setImport(source, target, "import_time");
  drawBanner();
  drawPanel(true);
}

// --- Dragging a module into another package -------------------------------------------------

let drag = null; // { id, over: group under the module, target: the same if it is a new place }

function groupAt({ x, y }) {
  let found = null;
  cy.nodes(".region, .package").forEach((item) => {
    const middle = item.position();
    const inside = Math.abs(x - middle.x) <= item.data("w") / 2 && Math.abs(y - middle.y) <= item.data("h") / 2;
    if (inside && (!found || item.data("depth") > found.data("depth"))) found = item;
  });
  return found;
}

cy.on("drag", ".module", (event) => {
  const id = event.target.id().slice(2);
  const item = groupAt(event.target.position());
  const over = item && groups.get(item.id().slice(2));
  if (drag && drag.over === over) return;
  drag = { id, over, target: over !== nodes.get(id).group ? over : null };
  event.target.addClass("dragged");
  cy.nodes(".drop").removeClass("drop");
  if (drag.target) item.addClass("drop");
  drawBanner();
});

cy.on("dragfree", ".module", () => {
  if (!drag) return;
  const { id, target } = drag;
  drag = null;
  cy.nodes(".drop").removeClass("drop");
  const node = nodes.get(id);
  const checked = target ? checkPath(target.path, node.label, nodes, id) : {};
  if (checked.path) return moveModule(id, checked.path);
  drawMap({ keep: true, smooth: true }); // back to its place
  if (!checked.error) return;
  select({ type: "module", id }, { keepView: true });
  openForm({ id, folder: target.path, name: node.label, error: checked.error });
});

// --- Panel ----------------------------------------------------------------------------------

function describeStep(step) {
  const { module, from, to } = infoOf(step);
  if (step.type === "note") return step.text;
  if (step.type === "create") return t.step.create(step.path);
  if (step.type === "delete") return t.step.delete(step.module);
  if (step.type === "move") {
    const old = splitPath(step.module);
    const next = splitPath(step.path);
    if (old.package === next.package) return t.step.rename(step.module, `${next.label}.py`);
    if (old.label === next.label) return t.step.move(step.module, next.package ? `${next.package}/` : t.projectRoot);
    return t.step.moveAndRename(step.module, step.path);
  }
  const source = plannedNode(from)?.module ?? step.from;
  const target = plannedNode(to)?.module ?? step.to;
  if (!step.strength) return t.step.unlink(source, target);
  const isNew = !DATA.edges.some((edge) => edge.source === from && edge.target === to);
  return (isNew ? t.step.link : t.step.relink)[step.strength](source, target);
}

/** Lines under a step: new import name, places to edit, reminders. */
function workLines(step) {
  const { places, hints } = workFor(step, DATA, plan.applied);
  const lines = hints.map(([code, ...details]) => t.workHint[code](...details));
  if (step.type === "move" && infoOf(step).state === "planned") {
    lines.unshift(t.newName(realNodes.get(infoOf(step).module).module, plannedNode(infoOf(step).module).module));
  }
  return [...lines, ...places.map(({ path, lines: numbers }) => `${path}, ${numbers.length > 1 ? t.linesShort : t.line} ${numbers.join(", ")}`)];
}

function stepRow(step, index) {
  const { state: status, module, from } = infoOf(step);
  const text = describeStep(step);
  const target = status === "planned" && (module ?? from);
  const done = isDone(step);
  const lines = done ? [] : workLines(step);
  const files = done ? 0 : workFor(step, DATA, plan.applied).places.length;
  const open = plan.open.has(step.id);
  const smallButton = (key, label, shape, action, off) => h("button", {
    class: "small", "data-key": `${key}:${step.id}`, title: label, "aria-label": `${label}: ${text}`, disabled: off, onclick: action,
  }, icon(shape));
  let title = h("span", { class: "text" }, text);
  if (target) title = h("button", { class: "text", onclick: openModule(target) }, text);
  if (step.type === "note") title = h("button", { class: "text", title: t.editNote, onclick: () => openForm({ note: step.id }) }, text);
  if (state.form?.note === step.id) title = noteField(step.text, `edit:${step.id}`, (value) => changePlan(replaced(step, { text: value }), { onlyList: true }));
  return h("li", { class: done ? "step done" : "step" },
    h("input", {
      type: "checkbox", checked: done, disabled: status === "in_code", "aria-label": `${t.markDone}: ${text}`, "data-key": `done:${step.id}`,
      onchange: (event) => changePlan(replaced(step, { done: event.target.checked }), { onlyList: true }),
    }),
    h("div", { class: "body" },
      title,
      status !== "planned" ? h("p", { class: status === "in_code" ? "hint" : "alert" }, t.stepState[status]) : null,
      lines.length ? h("button", {
        class: "link", "aria-expanded": String(open), "data-key": `work:${step.id}`,
        onclick: () => { if (open) plan.open.delete(step.id); else plan.open.add(step.id); drawPanel(true); },
      }, open ? t.hideWork : files ? t.showWork(plural(files, t.files)) : t.showDetails) : null,
      open && lines.length ? h("ul", { class: "work" }, lines.map((line) => h("li", {}, line))) : null),
    h("div", { class: "side" },
      smallButton("up", t.raise, "M8 13V3M4 7l4-4 4 4", () => raiseStep(step), index === 0),
      smallButton("drop", t.removeStep, "M4 4l8 8M12 4l-8 8", () => removeStep(step))));
}

function noteField(value, key, save) {
  const field = h("input", {
    type: "text", value, placeholder: t.addNote, "aria-label": t.addNote, "data-key": key, maxlength: "500",
    onkeydown: (event) => { if (event.key === "Enter" && field.value.trim()) save(field.value.trim()); },
  });
  return h("div", { class: "form note" }, field, h("button", { class: "btn", onclick: () => { if (field.value.trim()) save(field.value.trim()); } }, t.save));
}

function planBody() {
  const parts = [];
  const { steps } = plan;
  const { rows: changes, appeared } = planImpact(reality, plan.model);
  if (plan.message) parts.push(h("p", { class: "message", role: "status" }, plan.message()));
  if (steps.some((step) => step.type !== "note")) {
    parts.push(h("h3", {}, t.impact), impactTable(changes));
    if (appeared.length) parts.push(h("p", { class: "alert" }, t.newCycles), rows(appeared, cycleRow, 4));
  }
  parts.push(h("h3", {}, t.whatToDo));
  if (steps.length) {
    parts.push(
      h("p", { class: "hint" }, t.progress(steps.filter(isDone).length, steps.length)),
      h("ol", { class: "steps" }, steps.map(stepRow)));
  } else {
    parts.push(h("p", { class: "hint" }, t.planIntro), h("ul", { class: "ways" }, t.planWays.map((text) => h("li", {}, text))));
  }
  parts.push(noteField("", "note", (text) => changePlan([...plan.steps, nextStep("note", { text })], { onlyList: true })));
  parts.push(state.form?.folder !== undefined ? createForm(state.form.folder)
    : h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => openForm({ folder: "" }) }, t.newModule)));

  parts.push(cycleSection());

  const chooser = h("input", {
    type: "file", accept: ".json,application/json", hidden: true, "aria-label": t.openPlan,
    onchange: (event) => { if (event.target.files[0]) openPlanFile(event.target.files[0]); },
  });
  parts.push(
    h("h3", {}, t.keepPlan),
    h("p", { class: plan.stored ? "hint" : "alert" }, plan.stored ? t.storedHint : t.notStored),
    h("div", { class: "actions" },
      steps.length ? [
        h("button", { class: "btn", onclick: () => download("plan.json", new Blob([serializePlan(DATA.project.name, steps)], { type: "application/json" })) }, t.savePlan),
        h("button", { class: "btn", onclick: copyPlan }, t.copyPlan),
      ] : null,
      h("button", { class: "btn", onclick: () => chooser.click() }, t.openPlan),
      steps.length ? h("button", { class: "btn", onclick: () => changePlan([]) }, t.clearPlan) : null,
      chooser));
  return parts;
}

function impactTable(changes) {
  const isCycle = (name) => STRENGTHS.includes(name);
  return h("table", { class: "impact" },
    h("thead", {}, h("tr", {}, h("td"), h("th", { scope: "col" }, t.now), h("th", { scope: "col" }, t.planned))),
    h("tbody", {}, changes.filter(([, before, after]) => before || after).map(([name, before, after]) => {
      const verdict = !isCycle(name) || before === after ? "" : after < before ? "better" : "worse";
      return h("tr", { class: verdict }, h("th", { scope: "row" }, t.impactRow[name]),
        h("td", {}, before.toLocaleString(state.lang)), h("td", {}, after.toLocaleString(state.lang)));
    })));
}

function pickBody() {
  const source = nodes.get(state.pick);
  const taken = new Set([source.id, ...source.out.map((edge) => edge.target)]);
  const all = [...nodes.values()].filter((node) => isAlive(node) && !taken.has(node.id)).sort((a, b) => b.in.length - a.in.length || byName(a, b));
  return [
    h("button", { class: "back", onclick: () => startPick(null) }, t.cancel),
    h("h2", {}, t.pickTitle(source.module)),
    h("p", { class: "path" }, t.pickText),
    rows(all, moduleRow, 30),
  ];
}

function moduleActions(node) {
  const button = (text, action) => h("button", { class: "btn", onclick: action }, text);
  if (!isAlive(node)) return [button(t.restore, () => removeStep(findStep("delete", (info) => info.module === node.id)))];
  return [
    canMove(node.id) ? button(t.move, () => openForm({ id: node.id })) : null,
    node.change === "moved" ? button(t.moveBack, () => moveModule(node.id, realNodes.get(node.id).path)) : null,
    button(t.remove, () => deleteModule(node.id)),
    button(t.addImport, () => startPick(node.id)),
  ];
}

/** Choose how one module imports another, or that it does not. */
function importChoice(edge) {
  const source = nodes.get(edge.source);
  const target = nodes.get(edge.target);
  if (!isAlive(source) || !isAlive(target)) return undefined;
  const current = edge.change === "removed" ? "" : edge.strength;
  return h("select", {
    class: edge.change ? "choice changed" : "choice", "data-key": `${edge.source}>${edge.target}`, "aria-label": t.choiceLabel(source.module, target.module),
    onchange: (event) => setImport(edge.source, edge.target, event.target.value || null),
  }, [...STRENGTHS, ""].map((value) => h("option", { value, selected: value === current }, t.choice[value || "none"])));
}

const moveForm = (node) => pathForm(t.moveTitle, { folder: node.package, name: node.label, ...state.form }, t.apply, node.id, (path) => moveModule(node.id, path));
const createForm = (folder) => pathForm(t.newModule, { folder, name: "", ...state.form }, t.create, null, createModule);

// Not a <form>: embedded previews block form submission together with its event.
function pathForm(title, values, action, id, save) {
  const apply = () => {
    const checked = checkPath(folder.value, name.value, nodes, id);
    if (checked.path === nodes.get(id)?.path) openForm(null);
    else if (checked.path) save(checked.path);
    else openForm({ ...state.form, folder: folder.value, name: name.value, error: checked.error });
  };
  const onkeydown = (event) => { if (event.key === "Enter") apply(); };
  const name = h("input", { type: "text", value: values.name, "data-key": "file-name", spellcheck: "false", autocomplete: "off", onkeydown });
  const folder = h("input", { type: "text", value: values.folder, placeholder: t.projectRoot, list: "folders", spellcheck: "false", autocomplete: "off", onkeydown });
  return h("div", { class: "form", role: "group", "aria-label": title },
    h("p", { class: "title" }, title),
    h("label", {}, t.fileName, name),
    h("label", {}, t.folder, folder),
    h("datalist", { id: "folders" }, [...groups.keys()].filter(Boolean).sort().map((path) => h("option", { value: path }))),
    values.error ? h("p", { class: "alert", role: "alert" }, t.pathError[values.error]) : null,
    h("div", { class: "actions" },
      h("button", { class: "btn main", onclick: apply }, action),
      h("button", { class: "btn", onclick: () => openForm(null) }, t.cancel)));
}
