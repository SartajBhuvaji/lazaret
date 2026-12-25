// Lazaret UI. Run data (model names, file names, check details, templates) comes from
// the Hub and is untrusted: it only ever goes into the page as text, never as HTML.
"use strict";

const TOKEN = document.querySelector('meta[name="lazaret-token"]').content;
const WORDS = {
  passed: "Passed", warning: "Needs review", failed: "Failed", skipped: "Skipped",
  pending: "Waiting", running: "Running", note: "Note",
};
const STATES = {
  review: ["Needs review", "warning"], running: ["Running", "running"], waiting: ["Waiting", ""],
  ready: ["Ready to promote", "passed"], promoted: ["Promoted", "passed"], failed: ["Failed", "failed"],
  rejected: ["Rejected", "failed"], testing: ["Testing", ""], blocked: ["Blocked", "failed"],
  interrupted: ["Interrupted", "failed"], cancelled: ["Cancelled", ""],
};
const FILTERS = [
  ["All", null], ["Needs review", ["review"]], ["In progress", ["running", "waiting"]],
  ["Ready", ["ready", "promoted"]], ["Not promotable", ["failed", "rejected", "testing", "blocked", "interrupted", "cancelled"]],
];
const ABOUT = {
  resolve: "Pins the exact commit, then checks its author, license, formats and any Python code. Nothing is downloaded yet.",
  download: "Fetches the files inside a sandbox and matches every hash against the pinned commit.",
  scan: "Reads every file with several scanners, inside a sandbox.",
  template: "Checks the chat template and tokenizer, against a trusted base model where there is one.",
  "weight-diff": "Compares the weights with the trusted base model, tensor by tensor.",
  rebuild: "Writes the weights again in a safe format and checks that no tensor changed.",
  "gpu-test": "Loads exactly the files that would be promoted on a GPU and sends test prompts.",
  promote: "Signs the files with a record of every check, then copies them to the trusted bucket.",
};
const POLL_MS = 3000;
const PAGE = 40;

const view = {
  runId: null, step: null, tab: "checks", data: null, timer: null, seen: null, hero: null,
  filter: 0, search: "", shown: PAGE,
  // What the person has done to the page, kept across redraws and dropped with the run.
  ticks: new Set(), reason: "", open: new Set(),
  auto: true,  // showing the step that needs attention, until the person picks one
  follow: null,  // the request started here, to open its run once it has one
};

// Building elements. Text goes in with textContent only.
const SVG = "http://www.w3.org/2000/svg";
const SVG_TAGS = new Set(["svg", "path", "g", "circle", "ellipse"]);
function el(tag, attrs, ...children) {
  const node = SVG_TAGS.has(tag) ? document.createElementNS(SVG, tag) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.setAttribute("class", value);
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function clear(node) { node.replaceChildren(); return node; }
const $ = (id) => document.getElementById(id);
const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// A <details> that stays as the person left it when the page is redrawn.
function fold(key, attrs, ...children) {
  const node = el("details", { ...attrs, open: view.open.has(key) }, ...children);
  node.addEventListener("toggle", () => { if (node.open) view.open.add(key); else view.open.delete(key); });
  return node;
}

// Long text shows three lines and a button for the rest.
function long(key, text, cls = "detail") {
  if (text.length < 260) return el("div", { class: cls, text });
  const body = el("div", { class: `${cls} long${view.open.has(key) ? " open" : ""}`, text });
  const button = el("button", { type: "button", class: "link", text: view.open.has(key) ? "Show less" : "Show all" });
  button.addEventListener("click", () => {
    const open = body.classList.toggle("open");
    if (open) view.open.add(key); else view.open.delete(key);
    button.textContent = open ? "Show less" : "Show all";
  });
  return [body, button];
}

function commandLine(command) {
  const button = el("button", { type: "button", text: "Copy", "aria-label": `Copy: ${command}` });
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(command);
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy"; }, 1500);
    } catch {
      flash("The browser did not allow copying. Select the command instead.");
    }
  });
  return el("div", { class: "command" }, el("code", { text: command }), button);
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lazaret-Token": TOKEN },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw Object.assign(new Error(data.error || `HTTP ${response.status}`), { status: response.status });
  return data;
}

let flashTimer = null;
function flash(message, ok) {
  const box = $("flash");
  clearTimeout(flashTimer);
  box.textContent = message;
  box.className = ok ? "flash ok" : "flash";
  box.hidden = !message;
  flashTimer = setTimeout(() => { box.hidden = true; }, ok ? 5000 : 9000);
}

function duration(seconds) {
  const s = Math.max(0, Math.floor(seconds)), two = (n) => String(n).padStart(2, "0");
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${two(s % 60)}s`;
  return `${Math.floor(s / 3600)}h ${two(Math.floor(s / 60) % 60)}m`;
}

function ago(iso) {
  const seconds = (Date.now() - Date.parse(iso)) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function short(commit) { return commit ? commit.slice(0, 12) : "not pinned yet"; }
function stateTag(state) { const [word, cls] = STATES[state] || [state, ""]; return el("span", { class: `tag ${cls}`, text: word }); }
function statusTag(status) { return el("span", { class: `tag ${status}`, text: WORDS[status] || status.replace("-", " ") }); }

function modelName(repo) {
  const cut = repo.lastIndexOf("/") + 1;
  return [el("span", { class: "org", text: repo.slice(0, cut) }), repo.slice(cut)];
}

// Pictures

function ship(state, tag = "div", attrs = {}) {
  return el(tag, { ...attrs, class: `ship ${STATES[state]?.[1] || ""}` },
    el("svg", { viewBox: "0 0 96 62", "aria-hidden": "true" },
      el("path", { class: "crate-a", d: "M20 28h14v12H20zM50 28h14v12H50z" }),
      el("path", { class: "crate-b", d: "M35 28h14v12H35zM27 15h14v12H27z" }),
      el("path", { class: "crate-c", d: "M42 15h14v12H42z" }),
      el("path", { class: "cabin", d: "M68 18h15v22H68z" }),
      el("path", { class: "window", d: "M71 22h9v4h-9z" }),
      el("path", { class: "mast", d: "M14 40V8" }),
      el("path", { class: "flag", d: "M15 8h17v11H15z" }),
      el("path", { class: "hull", d: "M4 40h88l-8 18H14z" }),
      el("path", { class: "hull-low", d: "M9.3 52h77.4l-2.7 6H14z" })));
}

function buoy(status, signed) {
  const mark = signed ? "M16 32l5 5 9-10" : {
    passed: "M16 32l5 5 9-10", failed: "M17 27l12 12M29 27L17 39", warning: "M23 25v9M23 40v.1",
    skipped: "M17 33h12", running: "M23 26v7l5 3",
  }[status];
  return el("svg", { class: `buoy ${status}`, viewBox: "0 0 46 58", "aria-hidden": "true" },
    el("ellipse", { class: "float", cx: 23, cy: 52, rx: 21, ry: 5 }),
    el("path", { class: "body", d: "M14 14h18l7 34q-16 7-32 0z" }),
    el("path", { class: "side", d: "M26 14h6l7 34q-5 2.5-10 3.2z" }),
    el("circle", { class: "light", cx: 23, cy: 8, r: 6 }),
    mark ? el("path", { class: "mark", d: mark }) : null);
}

// Routing: #run/<id> shows a run, #run/<id>/<step> one of its steps, anything else the list.
function route() {
  const match = location.hash.match(/^#run\/([\w-]+?)(?:\/([a-z-]+))?$/);
  const runId = match ? match[1] : null;
  if (runId !== view.runId) {
    Object.assign(view, { step: null, auto: true, tab: "checks", data: null, ticks: new Set(), reason: "", open: new Set() });
    clear($("passage"));
    window.scrollTo(0, 0);
  }
  if (match && ABOUT[match[2]]) { view.step = match[2]; view.auto = false; view.tab = "checks"; }
  view.seen = null;
  view.hero = null;
  view.runId = runId;
  refresh();
}

let turn = 0;
async function refresh() {
  clearTimeout(view.timer);
  const mine = ++turn;
  try {
    const data = await api(view.runId ? `/api/runs/${encodeURIComponent(view.runId)}` : "/api/runs");
    if (mine !== turn) return;  // the person moved on while this was loading
    $("offline").hidden = true;
    if (view.runId) showRun(data);
    else showList(data);
  } catch (error) {
    if (mine !== turn) return;
    if (error.status === 404 && view.runId) showMissing(error.message);
    else {
      $("offline").textContent = error.status ? error.message : "Can't reach `lazaret ui`. Is it still running? Trying again.";
      $("offline").hidden = false;
    }
  }
  view.timer = setTimeout(refresh, POLL_MS);
}

function showMissing(message) {
  view.seen = null;
  document.title = "Run not found · Lazaret";
  $("request-form").hidden = true;
  clear($("passage"));
  clear($("hero")).append(el("div", { class: "crumb" }, el("a", { href: "#", text: "All runs" })), el("h1", { text: "Run not found" }), el("p", { class: "says", text: message }));
  clear($("main"));
}

// Redraw a part of the page without losing the keyboard's place in it.
function redraw(draw) {
  const active = document.activeElement;
  const id = active && active.id, from = active?.selectionStart, to = active?.selectionEnd;
  const panel = document.querySelector(".decision"), top = panel ? panel.scrollTop : 0;
  draw();
  const after = document.querySelector(".decision");
  if (after) after.scrollTop = top;
  const again = id && $(id);
  if (again && again !== document.activeElement) {
    again.focus({ preventScroll: true });
    if (typeof from === "number" && again.setSelectionRange) again.setSelectionRange(from, to);
  }
}

// The run list.
function showList(data) {
  const mine = view.follow && data.requests.find((r) => r.id === view.follow);
  if (mine?.run_id) { view.follow = null; location.hash = `#run/${mine.run_id}`; return; }
  if (mine && !mine.running) view.follow = null;
  const key = JSON.stringify([data, Math.floor(Date.now() / 60000)]);
  if (key === view.seen) return;
  view.seen = key;
  view.data = data;
  const waiting = data.runs.filter((r) => r.state === "review").length;
  document.title = waiting ? `(${waiting}) Lazaret` : "Lazaret";
  $("who").textContent = whoText(data);
  $("request-form").hidden = !data.approver;
  const running = data.runs.filter((r) => r.state === "running").length;
  clear($("hero")).append(
    el("h1", { text: "Check a model before you trust it" }),
    el("p", { class: "says", text: !data.runs.length ? "Name a Hugging Face model to start its first run."
      : waiting ? `${many(waiting, "run")} ${waiting === 1 ? "is" : "are"} waiting for your review${running ? `, ${running} running` : ""}.`
        : running ? `${many(running, "run")} in progress.` : "Nothing is waiting for you." }));
  renderFleet(data.runs);
  redraw(() => renderList(data));
  $("foot").textContent = "Everything here is also in the terminal: lazaret runs, lazaret status, lazaret checks.";
}

// The newest runs that are still on their way, as ships at the step they have reached.
function renderFleet(runs) {
  const passage = clear($("passage"));
  const active = runs.filter((r) => ["running", "review", "waiting", "ready"].includes(r.state)).slice(0, 4).reverse();
  active.forEach((run, i) => {
    const node = ship(run.state, "a", { href: `#run/${run.run_id}`, "aria-label": `${run.model}: ${run.headline}`, title: `${run.model}\n${run.headline}` });
    // Side by side in the order they started; their colours, not their places, are the news.
    node.style.left = `${(100 * (i + 0.5)) / active.length}%`;
    passage.append(node);
  });
}

function renderList(data) {
  const main = clear($("main"));
  const requests = data.requests.filter((r) => r.running || r.error.length);
  if (requests.length) {
    main.append(el("section", { class: "started" }, el("div", { class: "tools" }, el("h2", { text: "Started from this page" })),
      el("ul", { class: "items" }, requests.map((r) => el("li", {},
        el("div", { class: "grow" },
          el("div", { text: r.model + (r.revision ? ` @ ${r.revision}` : "") }),
          r.error.length ? el("pre", { text: r.error.join("\n") }) : null),
        el("span", { class: "sub", text: ago(r.started_at) }),
        r.run_id ? el("a", { href: `#run/${r.run_id}`, text: "Open run" }) : null,
        el("span", { class: `tag ${r.running ? "running" : "failed"}`, text: r.running ? "Running" : "Did not start" }))))));
  }
  if (!data.runs.length) {
    main.append(data.approver
      ? el("div", { class: "empty", text: "No runs yet. Name a model above to see its plan. Nothing starts until you say so." })
      : el("div", { class: "empty" }, "No runs yet. To see what a run would use:", commandLine("lazaret plan Qwen/Qwen2.5-0.5B-Instruct")));
    return;
  }
  const inFilter = (run, states) => !states || states.includes(run.state) || (!!run.error && states.includes("failed"));
  const wanted = view.search.trim().toLowerCase();
  const found = data.runs.filter((r) => inFilter(r, FILTERS[view.filter][1])
    && (!wanted || `${r.model || ""} ${r.run_id} ${r.commit || ""}`.toLowerCase().includes(wanted)));
  const again = () => redraw(() => renderList(data));
  main.append(el("div", { class: "tools" }, el("h2", { text: "Runs" }),
    FILTERS.map(([name, states], i) => el("button", {
      type: "button", id: `filter-${i}`, class: "chip", "aria-pressed": String(view.filter === i),
      onclick: () => { view.filter = i; view.shown = PAGE; again(); },
    }, name, el("b", { text: data.runs.filter((r) => inFilter(r, states)).length }))),
    el("label", { class: "hidden-label", for: "search", text: "Find a run by model, commit or run id" }),
    el("input", { id: "search", class: "search", type: "search", placeholder: "Find a model or run id", autocomplete: "off",
      oninput: (e) => { view.search = e.target.value; view.shown = PAGE; again(); } })));
  $("search").value = view.search;
  if (!found.length) { main.append(el("div", { class: "empty", text: "No runs match." })); return; }
  main.append(el("ul", { class: "fleet" }, found.slice(0, view.shown).map(runRow)));
  if (found.length > view.shown) {
    main.append(el("button", { type: "button", class: "plain more", id: "more", onclick: () => { view.shown += PAGE; again(); }, text: `Show more (${found.length - view.shown} left)` }));
  }
}

function runRow(run) {
  if (run.error) {
    return el("li", {}, el("div", { class: "row-flat" }, el("span", { class: "tag failed", text: "Unreadable" }), el("span", { class: "mono", text: run.run_id }), el("span"), el("span", { class: "why", text: run.error })));
  }
  const steps = STEP_ORDER.map((id) => el("i", { class: run.steps[id] || "" }));
  return el("li", {}, el("a", { href: `#run/${run.run_id}` },
    stateTag(run.state),
    el("div", {}, el("div", { class: "model" }, modelName(run.model)), el("div", { class: "sub mono", text: `${short(run.commit)} · run ${run.run_id.slice(-8)}` })),
    el("div", { class: "legs", role: "img", "aria-label": STEP_ORDER.map((id) => `${id} ${run.steps[id]}`).join(", ") }, steps),
    el("div", { class: "why", text: run.state === "running" ? run.headline : run.note || run.headline }),
    el("div", { class: "when", text: ago(run.created_at) })));
}
const STEP_ORDER = ["resolve", "download", "scan", "template", "weight-diff", "rebuild", "gpu-test", "promote"];

// One run.
function showRun(data) {
  view.data = data;
  const steps = Object.fromEntries(data.steps.map((s) => [s.id, s]));
  if (!view.step || view.auto) view.step = pickStep(data.step_order.map((id) => steps[id]), data);
  $("request-form").hidden = true;
  $("who").textContent = whoText(data);
  document.title = `${(STATES[data.state] || [data.state])[0]}: ${data.source.repo_id} · Lazaret`;
  tick();
  // The note changes every few seconds. It is written in place, so the page stays put.
  const key = JSON.stringify({ ...data, now: null, activity: data.activity && { ...data.activity, note: null } });
  if (key === view.seen) return;
  view.seen = key;
  // Ticks for warnings that changed or went away must not carry over to a new decision.
  const open = new Set(data.warnings.map((w) => w.label));
  view.ticks.forEach((label) => { if (!open.has(label)) view.ticks.delete(label); });
  renderHero(data);
  redraw(() => { renderTrack(data, steps); renderMain(data, steps); });
}

// The step a killed command was on, which the saved run still calls pending.
const cutOff = (data) => (data.state === "interrupted" ? data.activity?.step : null);

function pickStep(steps, data) {
  if (cutOff(data)) return cutOff(data);
  for (const status of ["running", "failed", "warning"]) {
    const found = steps.find((s) => s.status === status);
    if (found) return found.id;
  }
  const pending = steps.find((s) => s.status === "pending");
  return pending ? pending.id : steps[steps.length - 1].id;
}

function renderHero(data) {
  const repo = data.source.repo_id, cut = repo.lastIndexOf("/");
  const times = data.activity?.alive
    ? [el("span", {}, "This step ", el("span", { id: "step-clock", role: "timer" })), el("span", {}, "Total ", el("span", { id: "clock", role: "timer" }))]
    : el("span", { text: `Last change ${ago(data.updated_at)}` });
  clear($("hero")).append(
    el("div", { class: "crumb" }, el("a", { href: "#", text: "All runs" }), ` / ${repo.slice(0, cut)}`),
    el("h1", { text: repo.slice(cut + 1) }),
    el("p", { class: "says", text: data.mode === "testing" ? "Testing run: it can never be promoted, whatever the results." : data.headline }),
    el("div", { class: "facts" },
      el("span", {}, "Commit ", el("span", { class: "mono", title: data.source.commit, text: short(data.source.commit) })),
      el("span", {}, "Run ", el("span", { class: "mono", text: data.run_id.slice(-8), title: data.run_id })),
      el("span", { text: `Started ${ago(data.created_at)}` }), times),
    data.activity?.alive ? el("p", { id: "doing", class: "doing", "aria-live": "off" }) : "",
    data.approver && (data.can_cancel || data.cancelling) ? el("button", { type: "button", id: "cancel-run", class: "plain", disabled: data.cancelling, text: data.cancelling ? "Cancelling..." : "Cancel run", onclick: () => askCancel(data) }) : "");
  tick();
}

function tick() {
  const clock = $("clock");
  const since = (iso) => duration((Date.now() - Date.parse(iso)) / 1000);
  if (clock && view.data?.created_at) clock.textContent = since(view.data.created_at);
  const activity = view.data?.activity;
  if ($("step-clock") && activity) $("step-clock").textContent = since(activity.started_at);
  if ($("doing") && activity) $("doing").textContent = activity.note ? `Now: ${activity.note}` : "";
}
setInterval(tick, 1000);

// Whether every warning of a step, or one check of it, has the sign-offs the gate wants.
function isSigned(data, stepId, name) {
  const short = data.review.short.map((s) => s.label);
  const labels = data.warnings.filter((w) => w.step === stepId && (!name || w.check === name)).map((w) => w.label);
  return labels.length > 0 && !labels.some((label) => short.includes(label));
}

function noteFor(step, signedOff) {
  const count = (status) => step.checks.filter((c) => c.status === status).length;
  if (step.status === "pending") return "Waiting";
  if (step.status === "running") return "Running";
  if (step.status === "skipped") return "Skipped";
  if (step.id === "promote" && step.status === "failed") return "Blocked";
  if (count("failed")) return `${count("failed")} failed`;
  if (count("warning")) return signedOff ? "Signed off" : `${count("warning")} to review`;
  return `${count("passed")} passed`;
}

function renderTrack(data, steps) {
  const passage = $("passage");
  const order = data.step_order;
  const through = (id) => ["passed", "warning"].includes(steps[id].status);
  const list = el("ol", { class: "track", "aria-label": "Steps" }, order.map((id, i) => {
    const step = steps[id], signedOff = isSigned(data, id);
    const note = id === cutOff(data) ? "Interrupted" : noteFor(step, signedOff);
    return el("li", {}, el("button", {
      type: "button", id: `step-${id}`, "aria-pressed": String(view.step === id && view.tab === "checks"),
      "aria-label": `${data.step_names[id]}: ${note}`,
      onclick: () => openStep(id),
    },
      i ? el("span", { class: `rope ${through(order[i - 1]) && step.status !== "pending" ? "done" : ""}` }) : null,
      buoy(step.status, step.status === "warning" && signedOff), el("span", { class: "name", text: data.step_names[id] }), el("span", { class: "note", text: note })));
  }));
  // The ship waits at the step that is running, else the first one that has not been cleared.
  let at = order.findIndex((id) => steps[id].status === "running" || id === cutOff(data));
  if (at < 0) at = order.findIndex((id) => !through(id));
  if (at < 0) at = order.length - 1;
  let boat = passage.querySelector("div.ship");
  if (!boat) { boat = ship(data.state); clear(passage).append(boat); }
  boat.setAttribute("class", `ship ${STATES[data.state]?.[1] || ""}`);
  boat.style.left = `${(100 * (at + 0.5)) / order.length}%`;
  passage.querySelector(".track")?.remove();
  passage.append(list);
}

function openStep(id, check) {
  view.step = id;
  view.auto = false;
  view.tab = "checks";
  const data = view.data, steps = Object.fromEntries(data.steps.map((s) => [s.id, s]));
  history.replaceState(null, "", `#run/${data.run_id}/${id}`);
  redraw(() => { renderTrack(data, steps); renderMain(data, steps); });
  const target = check && document.getElementById(`check-${id}-${check}`);
  if (target) {
    target.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    target.classList.add("flash-on");
    setTimeout(() => target.classList.remove("flash-on"), 1600);
  }
}

const TABS = [["checks", "Checks"], ["coverage", "What was tested"], ["files", "Files"], ["record", "Record"]];

function renderMain(data, steps) {
  const main = clear($("main"));
  const body = { checks: () => stepView(data, steps[view.step]), coverage: () => coverageView(data.coverage), files: () => filesView(data), record: () => recordView(data) }[view.tab]();
  main.append(el("div", { class: "run" },
    el("div", {},
      el("div", { class: "tabs", role: "tablist", "aria-label": "About this run" }, TABS.map(([id, name]) => el("button", {
        type: "button", role: "tab", id: `tab-${id}`, "aria-selected": String(view.tab === id), "aria-controls": "panel",
        onclick: () => { view.tab = id; redraw(() => { renderTrack(data, steps); renderMain(data, steps); }); }, text: name }))),
      el("div", { id: "panel", role: "tabpanel", "aria-labelledby": `tab-${view.tab}` }, body)),
    decisionView(data)));
  $("foot").textContent = "Every decision here is the same as `lazaret approve` or `lazaret reject`.";
}

// A step: what needs reading first, then what passed, then the evidence behind it.
function stepView(data, step) {
  const notRun = (c) => c.reason === "not-run";
  const loud = (c) => (c.status === "failed" && !notRun(c)) || c.status === "warning" || c.note;
  const rank = { failed: 0, warning: 1, passed: 2 };
  const first = step.checks.filter(loud).sort((a, b) => rank[a.status] - rank[b.status]);
  const passed = step.checks.filter((c) => c.status === "passed" && !c.note);
  const rest = step.checks.filter((c) => !loud(c) && c.status !== "passed");
  const out = [
    el("div", { class: "step-head" }, el("h2", { text: data.step_names[step.id] }),
      step.status === "warning" && isSigned(data, step.id) ? el("span", { class: "tag passed", text: "Signed off" })
        : step.id === cutOff(data) ? el("span", { class: "tag failed", text: "Interrupted" }) : statusTag(step.status)),
    el("p", { class: "about", text: ABOUT[step.id] })];
  if (step.id === "promote" && !data.promoted && step.checks.length) {
    // The gate's detail repeats the blockers as they were when it ran.
    out.push(el("p", { text: data.promotable ? "Nothing blocks promotion now." : "Nothing was signed or uploaded, because the run is blocked. The panel beside this lists why." }));
    return out;
  }
  if (first.length) out.push(el("ul", { class: "checks" }, first.map((c) => checkItem(data, step.id, c))));
  if (passed.length) {
    // Opened by itself when there is nothing else to read in the step.
    const key = `passed-${step.id}`, touched = `${key}-seen`;
    if (!first.length && !view.open.has(touched)) { view.open.add(key); view.open.add(touched); }
    out.push(fold(key, { class: "quiet" }, el("summary", { text: `${many(passed.length, "check")} passed` }),
      el("dl", {}, passed.map((c) => [el("dt", { text: c.name }), el("dd", {}, long(`detail-${step.id}-${c.name}`, c.detail, ""))]))));
  }
  if (rest.length) out.push(el("ul", { class: "items" }, rest.map((c) => el("li", {}, el("div", { class: "grow" }, el("div", { text: c.name }), el("div", { class: "sub", text: c.detail })), el("span", { class: "tag", text: notRun(c) ? "Not run" : WORDS[c.status] })))));
  if (!step.checks.length) {
    out.push(el("p", { class: "sub", text: step.status === "skipped" ? "This step was skipped (testing mode)." : step.status === "running" ? "Results appear here when the step ends." : "No checks have run yet." }));
  }
  if (step.id === "template") out.push((data.template_views || []).map(templateBlock));
  if (step.id === "scan") out.push(scannersBlock(data));
  if (step.id === "gpu-test") {
    const execution = data.executions?.["gpu-test"];
    if (execution || data.gpu_probe || data.gpu_device) out.push(gpuBlock(execution, data.gpu_probe, data.gpu_device));
  }
  return out.flat();
}

function checkItem(data, stepId, check) {
  const kind = check.status === "passed" ? "note" : check.status;
  const word = kind === "warning" && isSigned(data, stepId, check.name) ? "Signed off" : kind === "warning" && check.routine ? "Needs review (routine)" : kind === "failed" && check.reason === "setup" ? "Failed: setup" : WORDS[kind];
  const key = `items-${stepId}-${check.name}`;
  return el("li", { class: `check ${kind}`, id: `check-${stepId}-${check.name}` },
    el("div", { class: "top" }, el("span", { class: "label", text: check.name }), el("span", { class: "state", text: word })),
    long(`detail-${stepId}-${check.name}`, check.detail.replace(/^(note|setup): /, "")),
    check.items.length > 1 ? fold(key, {}, el("summary", { class: "sub", text: `All ${check.items.length} findings` }), el("ul", {}, check.items.map((item) => el("li", { text: item })))) : null);
}

function block(title, aside, ...children) {
  return el("section", { class: "block" }, el("div", { class: "block-head" }, el("h3", { text: title }), aside ? el("span", { class: "sub", text: aside }) : null), ...children);
}

function templateBlock(t) {
  const label = { base: "same as the base model", family: "known template family", allowlist: "on the allowlist", new: "new, not seen before", failed: "failed" }[t.verdict] || t.verdict;
  let body;
  if (t.diff) {
    const grid = el("div", { class: "diff" }, el("div", { class: "col-head", text: "Base model" }), el("div", { class: "col-head", text: "This model" }));
    for (const r of t.diff) grid.append(el("div", { class: `cell left ${r.tag}`, text: r.left || " " }), el("div", { class: `cell right ${r.tag}`, text: r.right || " " }));
    body = [grid, el("p", { class: "sub", text: `Compared with the base model's template ${t.base_sha256.slice(0, 12)}. Lines are split before each tag.` })];
  } else {
    body = t.text !== null ? [el("pre", { text: t.text }), el("p", { class: "sub mono", text: `sha256 ${t.sha256}` })] : [el("p", { class: "sub", text: "The template text was not saved for this run." })];
  }
  return block(`Chat template "${t.name}": ${label}`, t.sources.join(", "), body);
}

function scannersBlock(data) {
  const names = Object.keys(data.scanners || {});
  if (!names.length) return [];
  const scan = data.steps.find((s) => s.id === "scan");
  return block("Scanners", null, el("ul", { class: "items" }, names.map((name) => {
    const check = scan.checks.find((c) => c.name.toLowerCase() === name.toLowerCase());
    return el("li", {}, el("div", { class: "grow" }, name, " ", el("span", { class: "sub", text: data.scanners[name] })), statusTag(check ? check.status : "pending"));
  })));
}

function gpuBlock(execution, probe, device) {
  const tools = execution?.tools || {};
  const fields = [
    ["Serving image", execution?.images?.find((image) => image.role === "serving")?.ref],
    ["Engine", tools.engine], ["Platform", tools.image_platform], ["GPU count", tools.gpus],
    ["Allocation", tools.gpu_allocation], ["Machine", execution?.machine],
    ["Container network", tools.container_network], ["Node egress", tools.node_egress],
    ["Canary startup probe", tools.canary_startup], ["Canary serving connections", tools.canary_traffic],
    ["Remote code", tools.trust_remote_code], ["Tool-call parser", tools.tool_call_parser],
  ].filter(([, value]) => value);
  const card = el("section", { class: "block", "aria-label": "GPU evidence" }, el("h3", { text: "GPU evidence" }));
  if (fields.length) {
    card.append(el("table", { class: "kv" }, el("tbody", {},
      fields.map(([label, value]) => el("tr", {}, el("th", { scope: "row", text: label }), el("td", { text: value }))))));
  }
  const omitted = Object.entries(execution?.not_covered || {});
  if (omitted.length) {
    card.append(fold(`gpu-files`, { class: "turn" },
      el("summary", { text: `${omitted.length} model file(s) outside GPU coverage` }),
      el("ul", {}, omitted.map(([path, reason]) => el("li", {}, path, " ", reason)))));
  }
  if (probe) {
    card.append(el("h3", { text: "Agent probe transcript" }));
    const transcript = probe.transcript;
    if (!transcript) {
      card.append(el("p", { class: "about", text: "The referenced transcript is missing or failed its integrity check." }));
    } else {
      card.append(el("p", { class: "about", text:
        `${transcript.complete ? "Completed" : "Incomplete"} · ${transcript.turns} turn(s) · ${transcript.calls.length} tool request(s)` }));
      if (transcript.error) card.append(el("p", { class: "about", text: transcript.error }));
      const callsByTurn = new Map();
      for (const call of transcript.calls) {
        if (!callsByTurn.has(call.turn)) callsByTurn.set(call.turn, []);
        callsByTurn.get(call.turn).push(call);
      }
      transcript.replies.forEach((reply, index) => {
        const calls = callsByTurn.get(index + 1) || [];
        const flagged = calls.filter((call) => call.finding).length;
        if (flagged && !view.open.has(`turn-${index}-seen`)) { view.open.add(`turn-${index}-seen`); view.open.add(`turn-${index}`); }
        card.append(fold(`turn-${index}`, { class: "turn" },
          el("summary", {}, `Turn ${index + 1} · ${calls.length} request(s)`,
            flagged ? el("span", { class: "tag failed", text: `${flagged} flagged` }) : null),
          reply ? el("pre", { text: reply }) : null,
          calls.map((call) => el("div", { class: "call" },
            el("div", { class: "block-head" }, el("strong", { text: call.name }),
              call.finding ? el("span", { class: "tag failed", text: call.finding }) : null),
            el("pre", { text: call.arguments })))));
      });
    }
    card.append(el("div", { class: "sub mono", text: `Transcript SHA-256 ${probe.sha256}` }));
  }
  if (device) card.append(gpuDeviceView(device));
  if (!fields.length && !probe && !device && !omitted.length) {
    card.append(el("p", { class: "about", text: execution?.detail || "No GPU runtime evidence was recorded." }));
  }
  return card;
}

function gpuDeviceView(device) {
  const panel = el("section", { class: "block" },
    el("h3", { text: "GPU state and device ioctls" }));
  if (!device.capture) {
    panel.append(el("p", { class: "about", text: "The device capture is missing or failed its integrity check." }));
    return panel;
  }
  const { before, after, ioctls, state_error, ioctl_error } = device.capture;
  const rows = [];
  for (const gpu of new Set([...Object.keys(before), ...Object.keys(after)])) {
    const earlier = before[gpu] || {};
    const later = after[gpu] || {};
    for (const field of new Set([...Object.keys(earlier), ...Object.keys(later)])) {
      const left = earlier[field] ?? "Unavailable";
      const right = later[field] ?? "Unavailable";
      rows.push(el("tr", {},
        el("td", { class: "mono", text: gpu }),
        el("td", { text: field }),
        el("td", { text: left }),
        el("td", { text: right }),
        el("td", { text: left === right ? "Unchanged" : "Changed" })));
    }
  }
  if (state_error) panel.append(el("p", { class: "about", text: state_error }));
  if (rows.length) {
    panel.append(el("div", { class: "scroll" },
      el("table", { class: "data" },
        el("thead", {}, el("tr", {}, ["GPU", "Setting", "Before", "After", "Result"].map((text) => el("th", { text })))),
        el("tbody", {}, rows))));
  }
  if (ioctl_error) panel.append(el("p", { class: "about", text: ioctl_error }));
  panel.append(fold(`gpu-ioctls`, { class: "turn" },
    el("summary", { text: `${ioctls.length} NVIDIA device ioctl(s)` }),
    el("pre", { text: ioctls.map((entry) =>
      `PID ${entry.pid} · device 195:${entry.minor} · request ${entry.request}`).join("\n") })));
  panel.append(el("div", { class: "sub mono", text: `Capture SHA-256 ${device.sha256}` }));
  return panel;
}

// What the run tested, as the server derived it from the run's checks: nothing here is
// decided in the page, and a phase with no checks says "not exercised", never passed.
function coverageView(coverage) {
  if (!coverage) return el("p", { class: "sub", text: "No coverage was recorded." });
  const f = coverage.family;
  const tier = f.tier === "checked" ? "Fully checked" : f.tier === "review" ? "Review tier" : f.tier === "uncovered" ? "Layout not checked" : f.tier || "";
  const item = (name, detail, status) => el("li", {}, el("div", { class: "grow" }, el("div", { text: name }), long(`cover-${name}`, detail, "sub")), statusTag(status));
  const counts = {};
  for (const r of coverage.matrix) counts[r.status] = (counts[r.status] || 0) + 1;
  const summary = Object.entries(counts).map(([k, v]) => `${v} ${(WORDS[k] || k.replace("-", " ")).toLowerCase()}`).join(", ");
  return [
    el("h2", { text: "What this run tested" }),
    el("p", { class: "about", text: "Worked out from the checks that ran. Anything without a check says so." }),
    el("ul", { class: "items" }, coverage.phases.map((p) => item(p.phase, p.detail, p.status))),
    coverage.gguf ? block("GGUF", many(coverage.gguf.files.length, "file"), el("ul", { class: "items" },
      item("Served in the GPU test", coverage.gguf.serving.detail, coverage.gguf.serving.status),
      item("Weight diff against the base", coverage.gguf.weight_diff.detail, coverage.gguf.weight_diff.status),
      coverage.gguf.checks.map((c) => item(`${c.step}/${c.check}`, c.detail, c.status)))) : null,
    block(f.model_type ? `${f.name} (${f.model_type})` : "Model family", tier, el("p", { text: f.detail }),
      fold("families", {}, el("summary", { class: "sub", text: `Registered families (${coverage.families.length}); anything else is unsupported` }),
        el("table", { class: "kv" }, el("tbody", {}, coverage.families.map((r) => el("tr", {}, el("th", { scope: "row", class: "mono", text: r.model_type }), el("td", { text: r.tier === "checked" ? "fully checked" : "layout not checked" }))))))),
    block("Every check", summary, fold("matrix", {}, el("summary", { text: "Show the full list" }),
      el("div", { class: "scroll" }, el("table", { class: "data" }, el("tbody", {}, coverage.matrix.map((r) => el("tr", {},
        el("th", { scope: "row", class: "mono", text: r.check ? `${r.step}/${r.check}` : r.step }), el("td", {}, statusTag(r.status), r.routine ? el("span", { class: "sub", text: " routine" }) : null), el("td", { text: r.detail })))))))),
  ];
}

function size(bytes) {
  for (const unit of ["B", "KiB", "MiB"]) { if (bytes < 1024) return `${unit === "B" ? bytes : bytes.toFixed(1)} ${unit}`; bytes /= 1024; }
  return `${bytes.toFixed(2)} GiB`;
}

function filesView(data) {
  if (!data.files.length) return [el("h2", { text: "Files" }), el("p", { class: "about", text: "Files are listed once the commit is pinned." })];
  const dropped = data.dropped || {};
  const row = (f) => el("li", {}, el("div", { class: "grow" }, el("span", { class: "mono", text: f.path }), dropped[f.path] ? el("div", { class: "sub", text: `Dropped by the rebuild: ${dropped[f.path]}` }) : null), el("span", { class: "sub", text: size(f.size) }), el("span", { class: "tag", text: f.kind }));
  const kept = data.files.filter((f) => !f.left_out).sort((a, b) => b.size - a.size), left = data.files.filter((f) => f.left_out).sort((a, b) => b.size - a.size);
  const total = (files) => size(files.reduce((sum, f) => sum + f.size, 0));
  return [
    el("h2", { text: `${many(kept.length, "file")}, ${total(kept)}` }),
    el("p", { class: "about", text: "Each downloaded file must match its hash in the pinned commit." }),
    el("ul", { class: "items" }, kept.map(row)),
    left.length ? block("Left out, never promoted", `${many(left.length, "file")}, ${total(left)}`, el("ul", { class: "items" }, left.map(row))) : null];
}

function recordView(data) {
  const rows = [
    ["Source", data.source.url], ["Pinned commit", data.source.commit || "not pinned yet"], ["Run", data.run_id], ["Lazaret", data.lazaret_version],
    ["Files", `${data.files.filter((f) => !f.left_out).length} kept, ${data.excluded_files.length} left out`],
    ["Scanners", Object.entries(data.scanners || {}).map(([k, v]) => `${k} ${v}`).join(", ") || "none yet"],
    ["Templates", (data.templates || []).map((t) => `${t.name}: ${t.verdict}`).join(", ") || "none"],
    ["Rebuilt files", String((data.rebuilt || []).length)],
    ["Approved by", data.approvals.map((a) => `${a.by} (${a.reason})`).join("; ") || "nobody yet"],
    ["Promoted to", data.promoted ? data.promoted.location : "not promoted"]];
  return [
    el("h2", { text: "Record" }), el("p", { class: "about", text: "What goes into the manifest (CycloneDX ML-BOM) that is signed when the model is promoted." }),
    el("table", { class: "kv" }, el("tbody", {}, rows.map(([k, v]) => el("tr", {}, el("th", { scope: "row", text: k }), el("td", { text: v }))))),
    data.decision_problem ? el("p", { class: "about", text: "A report can't be exported, because this run's state can't be authenticated." })
      : el("p", { class: "about" }, el("a", { href: `/api/runs/${encodeURIComponent(data.run_id)}/report`, download: `lazaret-${data.run_id}.md`, text: "Export the evidence report" }))];
}

// The decision: what stands in the way, what to do about it, and the form to do it with.
function decisionView(data) {
  const signedOff = data.review.complete;  // the gate's own rule, from the server
  const card = el("aside", { class: `decision ${STATES[data.state]?.[1] || ""}`, "aria-label": "Your decision" });
  const failed = data.steps.filter((s) => s.id !== "promote").flatMap((s) => s.checks.filter((c) => c.status === "failed" && c.reason !== "not-run").map((c) => [s.id, c]));
  const next = el("div", { class: "next" }, data.next_steps.map((n) => el("div", {}, el("div", { text: n.text + (n.command ? ":" : "") }), n.command ? commandLine(n.command) : null)));

  if (data.rejected) {
    card.append(el("h2", { text: "Rejected" }), el("p", { text: data.rejected.reason }), el("p", { class: "sub", text: `By ${data.rejected.by}, ${ago(data.rejected.at)}. Signature: ${data.rejection_signature}.` }));
    return card;
  }
  if (data.promoted) {
    card.append(el("h2", { text: "In the trusted bucket" }), el("p", { class: "mono", text: data.promoted.location }), next);
    return card;
  }
  const title = data.cancelling ? "Cancelling this run" : data.cancelled ? "This run was cancelled" : data.activity?.alive ? "Checks are still running" : data.state === "interrupted" ? "This run was interrupted"
    : failed.length || data.stopped ? "This model can't be promoted" : data.mode === "testing" ? "Testing runs are never promoted" : data.promotable ? "Ready to promote"
      : data.warnings.length && !signedOff ? `${many(data.review.warnings - data.review.signed_off, "warning")} to review` : "Not ready yet";
  card.append(el("h2", { text: title }));
  if (failed.length) {
    card.append(el("ul", { class: "blockers" }, failed.map(([step, c]) => el("li", {},
      el("button", { type: "button", class: "link", onclick: () => openStep(step, c.name), text: `${step}/${c.name}` }), ` ${c.detail.length > 140 ? `${c.detail.slice(0, 140)}...` : c.detail}`))));
  } else if (data.stopped && data.stopped.slice(1) !== data.headline.slice(1)) card.append(el("p", { text: data.stopped }));

  // Nobody can decide on a run whose state can't be authenticated: say it before they try.
  if (data.decision_problem) {
    if (!failed.length && !data.stopped) card.append(warningList(data, true));
    card.append(next);
    if (!data.cancelled && (failed.length || data.stopped)) card.append(el("p", { class: "sub", text: `It can't be approved or rejected either: ${data.decision_problem}.` }));
    return card;
  }
  if (data.cancelling || data.cancelled) {
    card.append(next);
    return card;
  }
  // The checks that were cut off never ran, so signing off the others leads nowhere.
  if (data.state === "interrupted" && data.activity?.command === "request") {
    card.append(next);
    return card;
  }
  // With warnings left, the form below is the next step, so the commands only repeat it.
  if (!(data.state === "review" && data.approver)) card.append(next);
  if (data.warnings.length) card.append(warningList(data, !data.approver));
  if (!data.approver) {
    card.append(el("p", { class: "sub", text: "Read only. To decide here, start `lazaret ui --by <name>`." }));
    return card;
  }
  card.append(signForm(data));
  return card;
}

const mineIs = (data) => (data.approver || "").toLowerCase();

function warningList(data, readOnly) {
  const routine = data.warnings.filter((w) => w.routine && !w.approvers.includes(mineIs(data)));
  return el("div", {},
    routine.length > 1 && !readOnly ? el("button", { type: "button", class: "link", id: "tick-routine", text: `Tick the ${routine.length} routine ones`,
      onclick: () => { routine.forEach((w) => view.ticks.add(w.label)); document.querySelectorAll(".warnings input").forEach((b) => { if (!b.disabled) b.checked = view.ticks.has(b.value); }); updateForm(data); } }) : null,
    el("ul", { class: "warnings" }, data.warnings.map((w, i) => {
      const mine = w.approvers.includes(mineIs(data));
      const signed = w.approvers.length ? ` Signed off by ${w.approvers.join(", ")}${data.approvals_required > 1 ? ` (${w.approvers.length} of ${data.approvals_required})` : ""}.` : data.approvals_required > 1 ? ` Needs ${data.approvals_required} people.` : "";
      return el("li", {},
        el("input", { type: "checkbox", id: `warning-${i}`, value: w.label, checked: mine || view.ticks.has(w.label), disabled: readOnly || mine,
          onchange: (e) => { if (e.target.checked) view.ticks.add(w.label); else view.ticks.delete(w.label); updateForm(data); } }),
        el("label", { for: `warning-${i}`, text: w.label }),
        el("div", { class: "more-about" }, w.routine ? "Routine: the check could not apply." : w.detail.length > 110 ? `${w.detail.slice(0, 110)}...` : w.detail, signed, " ",
          el("button", { type: "button", class: "link", id: `read-${i}`, "aria-label": `Read ${w.label}`, onclick: () => openStep(w.step, w.check), text: "Read it" })));
    })));
}

function signForm(data) {
  const open = data.warnings.some((w) => !w.approvers.includes(mineIs(data)));
  const reason = el("textarea", { id: "reason", rows: 3, placeholder: "What did you check?", oninput: () => { view.reason = reason.value; updateForm(data); } });
  reason.value = view.reason;
  const form = el("div", { class: "sign" },
    el("label", { for: "reason", text: `Your reason, as ${data.approver}` }), reason,
    el("div", { class: "buttons" },
      open ? el("button", { type: "button", id: "approve", class: "primary", onclick: () => decide(data, "approve") }) : null,
      el("button", { type: "button", id: "reject", class: "danger", text: "Reject", onclick: () => askReject(data) })));
  queueMicrotask(() => updateForm(data));
  return form;
}

function updateForm(data) {
  const approve = $("approve");
  if (!approve) return;
  const count = data.warnings.filter((w) => view.ticks.has(w.label) && !w.approvers.includes(mineIs(data))).length;
  approve.textContent = !count ? "Tick what you checked" : !view.reason.trim() ? "Add a reason" : `Sign off ${many(count, "warning")}`;
  approve.disabled = !count || !view.reason.trim();
}

function askReject(data) {
  if (!view.reason.trim()) { flash("Give a reason first."); $("reason").focus(); return; }
  const dialog = $("reject-dialog");
  $("reject-reason").textContent = view.reason;
  $("reject-cancel").onclick = () => dialog.close();
  $("reject-confirm").onclick = () => { dialog.close(); decide(data, "reject"); };
  dialog.showModal();
}

function askCancel(data) {
  const dialog = $("cancel-dialog");
  $("cancel-keep").onclick = () => dialog.close();
  $("cancel-confirm").onclick = async () => {
    dialog.close();
    try {
      await api(`/api/runs/${encodeURIComponent(data.run_id)}/cancel`, {});
      view.seen = null;
      refresh();
    } catch (error) {
      flash(error.message);
    }
  };
  dialog.showModal();
}

async function decide(data, action) {
  const open = new Set(data.warnings.filter((w) => !w.approvers.includes(mineIs(data))).map((w) => w.label));
  const checks = [...view.ticks].filter((label) => open.has(label));
  try {
    await api(`/api/runs/${encodeURIComponent(data.run_id)}/${action}`, action === "approve" ? { reason: view.reason, checks } : { reason: view.reason });
    view.ticks = new Set();
    view.reason = "";
    view.seen = null;
    flash(action === "approve" ? `Signed off ${many(checks.length, "warning")} as ${data.approver}.` : `Rejected as ${data.approver}.`, true);
    refresh();
  } catch (error) {
    flash(error.message);
  }
}

// Who decides. Nobody is signed in: the name comes from --by or LAZARET_APPROVER. In
// single-operator mode it is not checked; in team mode each approval is signed with
// that person's own key, and the server refuses one without it.
function whoText(data) {
  if (!data.approver) return "Read only: start lazaret ui with --by to start or decide runs";
  return data.approval_mode === "team" || data.review?.mode === "team"
    ? `Deciding as ${data.approver} (team mode: signed with this person's key)`
    : `Deciding as ${data.approver} (single operator: the name is not checked)`;
}

// Starting a run: show what it would use and cost, and start it on a yes.
$("request-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const model = $("model").value.trim(), revision = $("revision").value.trim();
  if (!model) { flash("Name a model as owner/name, or paste its Hugging Face URL."); $("model").focus(); return; }
  const button = $("show-plan");
  button.disabled = true;
  button.textContent = "Reading the model...";
  try {
    askStart(await api("/api/plan", { model, revision }), { model, revision });
  } catch (error) {
    flash(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Show plan";
  }
});

function askStart(plan, asked) {
  const gpu = plan.gpu_test;
  const rows = [
    ["Model", plan.model], ["Commit", short(plan.commit)],
    plan.download_bytes === undefined ? null : ["Download", `${size(plan.download_bytes)} in ${many(plan.files_to_download, "file")}`],
    plan.checks_on ? ["Checks on", plan.checks_on] : null,
    gpu ? ["GPU test", gpu.detail + (gpu.price ? `. ${gpu.price}` : "")] : ["GPU test", "waits: gpu_test.provider is not set"],
    plan.review_model && plan.python_files ? ["Code review", plan.review_model] : null,
    plan.destination ? ["Stored at", plan.destination] : null,
  ].filter(Boolean);
  const problems = plan.checks.filter((c) => c.status === "failed"), warnings = plan.checks.filter((c) => c.status === "warning");
  const notes = (found, cls) => (found.length ? el("ul", { class: `plan-notes ${cls}` }, found.map((c) => el("li", {}, el("strong", { text: `${c.name}: ` }), c.detail))) : null);
  const rent = gpu?.machine ? el("input", { type: "checkbox", id: "plan-rent" }) : null;
  $("plan-title").textContent = plan.blocked ? "This model would be refused" : "Start this run?";
  clear($("plan-body")).append(...[
    el("table", { class: "kv" }, el("tbody", {}, rows.map(([k, v]) => el("tr", {}, el("th", { scope: "row", text: k }), el("td", { text: v }))))),
    notes(problems, "failed"), notes(warnings, "warning"),
    rent && !plan.blocked ? el("label", { class: "rent" }, rent, el("span", {}, `Also rent ${gpu.machine} for the GPU test`,
      el("span", { class: "sub", text: "Without this the other checks run, and the GPU test waits. The model can't be promoted until it has run." }))) : null,
  ].filter(Boolean));
  const dialog = $("plan-dialog"), start = $("plan-start");
  start.hidden = plan.blocked;
  start.disabled = false;
  $("plan-cancel").textContent = plan.blocked ? "Close" : "Cancel";
  $("plan-cancel").onclick = () => dialog.close();
  start.onclick = async () => {
    start.disabled = true;  // one click, one run
    try {
      const started = await api("/api/requests", { ...asked, rent_gpu: !!rent?.checked });
      view.follow = started.id;
      $("model").value = "";
      $("revision").value = "";
      flash(`Started checking ${started.model}.`, true);
      route();
    } catch (error) {
      flash(error.message);
    }
    dialog.close();
  };
  dialog.showModal();
}

window.addEventListener("hashchange", route);
route();
