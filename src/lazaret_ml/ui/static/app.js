// Lazaret UI. Run data (model names, file names, check details, templates) comes from
// the Hub and is untrusted: it only ever goes into the page as text, never as HTML.
"use strict";

const TOKEN = document.querySelector('meta[name="lazaret-token"]').content;
const WORDS = {
  passed: "Passed", warning: "Needs review", failed: "Failed", skipped: "Skipped",
  pending: "Waiting", running: "Running",
};
const POLL_MS = 3000;

let view = { runId: null, step: null, data: null, timer: null, typing: false, seen: null };

// Building elements. Text goes in with textContent only.
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function clear(node) { node.replaceChildren(); return node; }
const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lazaret-Token": TOKEN },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: `HTTP ${response.status}` }));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function flash(message, ok) {
  const box = $("flash");
  box.textContent = message;
  box.className = ok ? "flash ok" : "flash";
  box.hidden = !message;
}

function clock(seconds) {
  seconds = Math.max(0, Math.floor(seconds));
  const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`;
}

function ago(iso) {
  const seconds = (Date.now() - Date.parse(iso)) / 1000;
  if (seconds < 90) return "just now";
  if (seconds < 5400) return `${Math.round(seconds / 60)} minutes ago`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)} hours ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

function short(commit) { return commit ? commit.slice(0, 12) : "not pinned yet"; }

// Routing: #run/<id> shows a run, anything else the list.
function route() {
  const match = location.hash.match(/^#run\/([\w-]+)$/);
  const runId = match ? match[1] : null;
  if (runId !== view.runId) { view.step = null; view.data = null; }
  view.seen = null;
  view.runId = runId;
  refresh();
}

async function refresh() {
  clearTimeout(view.timer);
  try {
    if (view.runId) await showRun(view.runId);
    else await showList();
  } catch (error) {
    flash(error.message);
  }
  view.timer = setTimeout(refresh, POLL_MS);
}

// The run list.
async function showList() {
  const data = await api("/api/runs");
  // Redraw only when something changed, so rows and focus stay put between polls.
  const key = JSON.stringify(data);
  if (key === view.seen) return;
  view.seen = key;
  $("track").hidden = true;
  clear($("hero")).append(
    el("div", { class: "grow" },
      el("div", { class: "who", text: whoText(data) }),
      el("h1", { text: "Runs" }),
      el("div", { class: "model", text: data.approver ? "Paste a Hugging Face model above to start one." : "Read only: runs cannot be started or decided here." })));
  $("request-form").hidden = !data.approver;

  const main = clear($("main"));
  if (data.requests.length) {
    const list = el("div", { class: "list" });
    for (const r of data.requests) {
      const state = r.running ? "Running" : r.exit_code === 0 ? "Finished" : `Exited with ${r.exit_code}`;
      list.append(el("div", { class: "item" },
        el("span", { class: "grow mono", text: r.model + (r.revision ? `@${r.revision}` : "") }),
        el("span", { class: "sub", text: ago(r.started_at) }),
        el("span", { class: "tag " + (r.running ? "running" : r.exit_code === 0 ? "passed" : "failed"), text: state })));
      if (r.error.length) list.append(el("pre", { class: "template", text: r.error.join("\n") }));
    }
    main.append(el("section", { class: "card flat" },
      el("div", { class: "card-head" }, el("h2", { text: "Started from this page" })),
      el("div", { class: "card-body" }, list)));
  }

  const card = el("section", { class: "card" },
    el("div", { class: "card-head" }, el("h2", { text: "All runs" }),
      el("span", { class: "aside", text: `${data.runs.length} run(s)` })));
  if (!data.runs.length) {
    card.append(el("div", { class: "empty", text: "No runs yet." }));
  } else {
    const body = el("tbody");
    for (const run of data.runs) {
      if (run.error) {
        body.append(el("tr", {}, el("td", { class: "mono", text: run.run_id }),
          el("td", { colspan: 4, text: run.error })));
        continue;
      }
      const open = () => { location.hash = `#run/${run.run_id}`; };
      body.append(el("tr", { class: "clickable", tabindex: 0, onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } },
        el("td", {}, el("div", { text: run.model }), el("div", { class: "mono sub", text: short(run.commit) })),
        el("td", {}, el("span", { class: "tag " + stateTag(run.state), text: run.state })),
        el("td", { text: run.headline }),
        el("td", { class: "sub", text: ago(run.created_at) }),
        el("td", { class: "mono sub", text: run.run_id })));
    }
    card.append(el("div", { class: "card-body" }, el("table", { class: "runs" },
      el("thead", {}, el("tr", {}, ["Model", "State", "Where it is", "Started", "Run id"].map((h) => el("th", { text: h })))),
      body)));
  }
  main.append(card);
  $("foot").textContent = "Lazaret web UI. It reads the same run state as `lazaret status --json`.";
}

function stateTag(state) {
  return { promoted: "passed", ready: "passed", review: "warning", testing: "warning", failed: "failed", rejected: "failed", running: "running" }[state] || "";
}

// One run.
async function showRun(runId) {
  const data = await api(`/api/runs/${encodeURIComponent(runId)}`);
  view.data = data;
  const steps = Object.fromEntries(data.steps.map((s) => [s.id, s]));
  if (!view.step) view.step = pickStep(data.step_order.map((id) => steps[id]));
  renderHero(data, steps);
  const key = JSON.stringify({ ...data, now: null });
  if (key === view.seen) return;
  view.seen = key;
  renderTrack(data, steps);
  if (!view.typing) renderMain(data, steps);
  else view.seen = null;  // draw it once the reason box is done with
}

function pickStep(steps) {
  for (const status of ["failed", "warning", "running"]) {
    const found = steps.find((s) => s.status === status);
    if (found) return found.id;
  }
  const pending = steps.find((s) => s.status === "pending");
  return pending ? pending.id : steps[steps.length - 1].id;
}

function renderHero(data, steps) {
  const counts = { passed: 0, failed: 0, warning: 0, pending: 0 };
  for (const id of data.step_order) {
    const s = steps[id].status;
    if (s === "passed") counts.passed++;
    else if (s === "failed") counts.failed++;
    else if (s === "warning") counts.warning++;
    else if (s === "pending" || s === "running") counts.pending++;
  }
  const end = data.promoted ? Date.parse(data.promoted.at) : data.rejected ? Date.parse(data.rejected.at)
    : ["running", "review"].includes(data.state) ? Date.parse(data.now) : Date.parse(data.updated_at);
  const elapsed = (end - Date.parse(data.created_at)) / 1000;
  const waiting = data.state === "review" ? (Date.parse(data.now) - Date.parse(data.updated_at)) / 1000 : 0;

  const left = el("div", { class: "grow" },
    el("div", { class: "who" }, el("a", { href: "#", text: "All runs" }), ` / started ${ago(data.created_at)}, run ${data.run_id}`),
    el("h1", { text: data.headline }),
    el("div", { class: "model" }, el("strong", { text: data.source.repo_id }), " at commit ",
      el("span", { class: "mono", text: data.source.commit || "not pinned yet" })));
  if (data.mode === "testing") {
    left.append(el("div", { class: "banner testing", role: "status", text: "Testing, not promotable. Skipped steps and testing mode can never be signed off." }));
  } else if (counts.failed && !data.rejected) {
    left.append(el("div", { class: "banner bad", role: "status", text: "Not promotable: a check failed. The run continues so you can see every result." }));
  }
  const signedOff = data.review.complete;  // the gate's own rule, from the server
  const stat = (n, cls, label) => el("div", {}, el("div", { class: "n " + cls, text: n }), label);
  clear($("hero")).append(left, el("div", { class: "stats" },
    el("div", {}, el("div", { class: "n", role: "timer", text: clock(elapsed) }), waiting ? `elapsed, ${clock(waiting)} waiting on review` : "elapsed"),
    stat(counts.passed, "pass", "steps passed"),
    counts.failed ? stat(counts.failed, "fail", "failed") : null,
    signedOff ? stat(counts.warning, "pass", "signed off") : stat(counts.warning, "review", "need review"),
    stat(counts.pending, "", "still to run")));
}

function noteFor(step, signedOff) {
  const failed = step.checks.filter((c) => c.status === "failed").length;
  const warned = step.checks.filter((c) => c.status === "warning").length;
  if (step.status === "pending") return "Waiting";
  if (step.status === "running") return "Running";
  if (step.status === "skipped") return "Skipped";
  if (failed) return `${failed} check(s) failed`;
  if (warned) return signedOff ? "Signed off" : `${warned} need review`;
  return `${step.checks.length} check(s) passed`;
}

function renderTrack(data, steps) {
  const track = clear($("track"));
  track.hidden = false;
  const signedOff = data.review.complete;  // the gate's own rule, from the server
  const order = data.step_order;
  order.forEach((id, i) => {
    const step = steps[id];
    const status = step.status;
    const mark = { passed: "✓", failed: "✕", warning: "!", skipped: "–" }[status] || "";
    const prev = i ? steps[order[i - 1]].status : null;
    track.append(el("li", {}, el("button", {
      type: "button", "aria-pressed": String(view.step === id),
      onclick: () => { view.step = id; view.typing = false; view.seen = null; renderTrack(data, steps); renderMain(data, steps); },
    },
      el("div", { class: "line" },
        el("span", { class: "seg " + (i === 0 ? "none" : prev === "passed" || prev === "warning" ? "done" : "") }),
        el("span", { class: "dot " + status, "aria-hidden": "true", text: mark }),
        el("span", { class: "seg " + (i === order.length - 1 ? "none" : status === "passed" || status === "warning" ? "done" : "") })),
      el("div", { class: "name", text: data.step_names[id] }),
      el("div", { class: "note " + (status === "warning" && signedOff ? "passed" : status), text: noteFor(step, signedOff) }))));
  });
}

function renderMain(data, steps) {
  const main = clear($("main"));
  const step = steps[view.step];
  const list = el("ul", { class: "checks" });
  for (const check of step.checks) {
    list.append(el("li", {},
      el("span", { class: "pip " + check.status, "aria-hidden": "true" }),
      el("div", { class: "body" }, el("div", { class: "label", text: check.name }), el("div", { class: "detail", text: check.detail })),
      el("span", { class: "tag " + check.status, text: WORDS[check.status] || check.status })));
  }
  const passed = step.checks.filter((c) => c.status === "passed").length;
  main.append(el("section", { class: "card", "aria-live": "polite" },
    el("div", { class: "card-head" },
      el("h2", { text: `Step ${data.step_order.indexOf(view.step) + 1}: ${data.step_names[view.step]}` }),
      el("span", { class: "aside", text: step.checks.length ? `${passed} of ${step.checks.length} checks passed` : WORDS[step.status] })),
    step.checks.length ? list : el("div", { class: "empty", text: step.status === "skipped" ? "This step was skipped (testing mode)." : "No checks have run yet." }),
    el("div", { class: "card-foot", text: "Select any step above to see its checks." })));

  const row = el("div", { class: "row" });
  const wide = el("div", { class: "wide" });
  const narrow = el("aside", { class: "narrow" });
  const gpu = view.step === "gpu-test";
  const templates = gpu ? [] : data.template_views || [];
  if (gpu) {
    const execution = data.executions?.["gpu-test"];
    if (execution || data.gpu_probe || data.gpu_device) {
      wide.append(gpuEvidenceCard(execution, data.gpu_probe, data.gpu_device));
    }
  }
  if (templates.length) wide.append(...templates.map(templateCard));
  else wide.append(blockersCard(data));
  narrow.append(decisionCard(data), filesCard(data));
  row.append(wide, narrow);
  main.append(row);

  const bottom = el("div", { class: "row" });
  bottom.append(el("div", { class: "narrow" }, scannersCard(data)), el("div", { class: "wide" }, manifestCard(data)));
  if (templates.length) bottom.querySelector(".wide").prepend(blockersCard(data));
  main.append(bottom);
  if (data.coverage) {
    const cover = el("div", { class: "row" });
    const side = el("aside", { class: "narrow" }, familyCard(data.coverage));
    if (data.coverage.gguf) side.append(ggufCard(data.coverage.gguf));
    cover.append(el("div", { class: "wide" }, phasesCard(data.coverage), matrixCard(data.coverage)), side);
    main.append(cover);
  }
  $("foot").textContent = "Lazaret web UI. Every decision here is the same as `lazaret approve` or `lazaret reject`.";
}

function gpuEvidenceCard(execution, probe, device) {
  const tools = execution?.tools || {};
  const fields = [
    ["Serving image", execution?.images?.find((image) => image.role === "serving")?.ref],
    ["Engine", tools.engine], ["Platform", tools.image_platform], ["GPU count", tools.gpus],
    ["Allocation", tools.gpu_allocation], ["Machine", execution?.machine],
    ["Container network", tools.container_network], ["Node egress", tools.node_egress],
    ["Canary startup probe", tools.canary_startup], ["Canary serving connections", tools.canary_traffic],
    ["Remote code", tools.trust_remote_code], ["Tool-call parser", tools.tool_call_parser],
  ].filter(([, value]) => value);
  const card = el("section", { class: "card", "aria-label": "GPU evidence" },
    el("div", { class: "card-head" }, el("h2", { text: "GPU evidence" })));
  if (fields.length) {
    card.append(el("dl", { class: "gpu-facts" },
      fields.map(([label, value]) => el("div", {}, el("dt", { text: label }), el("dd", { text: value })))));
  }
  const omitted = Object.entries(execution?.not_covered || {});
  if (omitted.length) {
    card.append(el("details", { class: "gpu-turn" },
      el("summary", { text: `${omitted.length} model file(s) outside GPU coverage` }),
      el("ul", {}, omitted.map(([path, reason]) => el("li", {}, path, " ", reason)))));
  }
  if (probe) {
    card.append(el("div", { class: "card-head" }, el("h3", { text: "Agent probe transcript" })));
    const transcript = probe.transcript;
    if (!transcript) {
      card.append(el("p", { class: "card-body", text: "The referenced transcript is missing or failed its integrity check." }));
    } else {
      card.append(el("p", { class: "card-body", text:
        `${transcript.complete ? "Completed" : "Incomplete"} · ${transcript.turns} turn(s) · ${transcript.calls.length} tool request(s)` }));
      if (transcript.error) card.append(el("p", { class: "card-body", text: transcript.error }));
      const callsByTurn = new Map();
      for (const call of transcript.calls) {
        if (!callsByTurn.has(call.turn)) callsByTurn.set(call.turn, []);
        callsByTurn.get(call.turn).push(call);
      }
      transcript.replies.forEach((reply, index) => {
        const calls = callsByTurn.get(index + 1) || [];
        const flagged = calls.filter((call) => call.finding).length;
        card.append(el("details", { class: "gpu-turn", open: flagged > 0 },
          el("summary", {}, `Turn ${index + 1} · ${calls.length} request(s)`,
            flagged ? el("span", { class: "tag failed", text: `${flagged} flagged` }) : null),
          reply ? el("pre", { class: "template", text: reply }) : null,
          calls.map((call) => el("div", { class: "gpu-call" },
            el("div", { class: "gpu-call-head" }, el("strong", { text: call.name }),
              call.finding ? el("span", { class: "tag failed", text: call.finding }) : null),
            el("pre", { class: "template", text: call.arguments })))));
      });
    }
    card.append(el("div", { class: "card-foot mono gpu-digest", text: `Transcript SHA-256 ${probe.sha256}` }));
  }
  if (device) card.append(gpuDeviceView(device));
  if (!fields.length && !probe && !device && !omitted.length) {
    card.append(el("p", { class: "card-body", text: execution?.detail || "No GPU runtime evidence was recorded." }));
  }
  return card;
}

function gpuDeviceView(device) {
  const panel = el("section", {},
    el("div", { class: "card-head" }, el("h3", { text: "GPU state and device ioctls" })));
  if (!device.capture) {
    panel.append(el("p", { class: "card-body", text: "The device capture is missing or failed its integrity check." }));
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
  if (state_error) panel.append(el("p", { class: "card-body", text: state_error }));
  if (rows.length) {
    panel.append(el("div", { class: "card-body gpu-state-table" },
      el("table", { class: "runs" },
        el("thead", {}, el("tr", {}, ["GPU", "Setting", "Before", "After", "Result"].map((text) => el("th", { text })))),
        el("tbody", {}, rows))));
  }
  if (ioctl_error) panel.append(el("p", { class: "card-body", text: ioctl_error }));
  panel.append(el("details", { class: "gpu-turn" },
    el("summary", { text: `${ioctls.length} NVIDIA device ioctl(s)` }),
    el("pre", { class: "template", text: ioctls.map((entry) =>
      `PID ${entry.pid} · device 195:${entry.minor} · request ${entry.request}`).join("\n") })));
  panel.append(el("div", { class: "card-foot mono gpu-digest", text: `Capture SHA-256 ${device.sha256}` }));
  return panel;
}

function templateCard(t) {
  const label = { base: "Same as the base model", family: "Known template family", allowlist: "On the allowlist", new: "New template", failed: "Failed" }[t.verdict] || t.verdict;
  const card = el("section", { class: "card" },
    el("div", { class: "card-head" },
      el("div", {},
        el("span", { class: "verdict " + t.verdict, text: `Chat template: ${label}` }),
        el("h2", { text: t.name, style: null }),
        el("div", { class: "sub mono", text: t.sources.join(", ") })),
      el("span", { class: "aside", text: t.detail })));
  if (t.diff) {
    const grid = el("div", { class: "diff" },
      el("div", { class: "col-head", text: "Base model" }), el("div", { class: "col-head", text: "This model" }));
    for (const r of t.diff) {
      grid.append(el("div", { class: `cell left ${r.tag}`, text: r.left || " " }),
        el("div", { class: `cell right ${r.tag}`, text: r.right || " " }));
    }
    card.append(grid, el("div", { class: "card-foot", text: `Diff against the base model's template ${t.base_sha256.slice(0, 12)}. Lines are split before each tag.` }));
  } else if (t.text !== null) {
    card.append(el("pre", { class: "template", text: t.text }),
      el("div", { class: "card-foot", text: `sha256 ${t.sha256}` }));
  } else {
    card.append(el("div", { class: "card-foot", text: "The template text was not saved for this run." }));
  }
  return card;
}

function blockersCard(data) {
  const card = el("section", { class: "card flat" },
    el("div", { class: "card-head" }, el("h2", { text: data.promotable ? "Nothing blocks promotion" : "What blocks promotion" })));
  if (data.promoted) {
    card.append(el("div", { class: "card-body", text: `Promoted to ${data.promoted.location}` }));
  } else if (data.blockers.length) {
    card.append(el("div", { class: "card-body" }, el("ul", {}, data.blockers.map((b) => el("li", { text: b })))));
  } else {
    card.append(el("div", { class: "card-body", text: "Run `lazaret promote` to sign it and copy it to the trusted bucket." }));
  }
  return card;
}

function decisionCard(data) {
  const card = el("section", { class: "decision" }, el("h2", { text: "Your decision" }));
  card.append(el("a", {
    href: `/api/runs/${encodeURIComponent(data.run_id)}/report`,
    download: "report.md",
    text: "Export report",
  }));
  if (data.rejected) {
    card.append(el("p", { text: `Rejected by ${data.rejected.by}: ${data.rejected.reason} (signature: ${data.rejection_signature})` }));
    return card;
  }
  if (data.promoted) {
    card.append(el("p", { text: "Promoted. Nothing left to decide." }));
    return card;
  }
  const me = (data.approver || "").toLowerCase();
  const boxes = [];
  if (data.warnings.length) {
    card.append(el("p", { text: `Each warning needs sign-off from ${data.approvals_required} approver(s). Tick the ones you checked. An approval covers warnings only, never a failure, a skip or testing mode.` }),
      el("ul", { class: "warnings" }, data.warnings.map((w) => {
        const mine = w.approvers.includes(me);
        const box = el("input", { type: "checkbox", value: w.label, disabled: !data.approver || mine });
        if (!mine) boxes.push(box);
        const kind = w.routine ? "routine: the check could not apply" : "finding";
        return el("li", {},
          el("label", {}, box, ` ${w.label} (${kind}; ${w.approvers.length}/${data.approvals_required} signed off): ${w.detail}`),
          w.items.length ? el("details", {}, el("summary", { text: `All ${w.items.length}` }),
            el("ul", {}, w.items.map((item) => el("li", { text: item })))) : null);
      })));
  } else {
    card.append(el("p", { text: "No warnings to sign off. You can still reject the run." }));
  }
  if (!data.approver) {
    card.append(el("p", { text: "Read only: start `lazaret ui --by <name>` to decide here." }));
    return card;
  }
  const reason = el("textarea", { id: "reason", rows: 3, placeholder: "What did you check?",
    onfocus: () => { view.typing = true; }, onblur: () => { view.typing = !!reason.value; } });
  const signedOff = data.warnings.length > 0 && !boxes.length;
  const decide = async (action) => {
    if (!reason.value.trim()) { flash("Give a reason first."); reason.focus(); return; }
    const checks = boxes.filter((b) => b.checked).map((b) => b.value);
    if (action === "approve" && !checks.length) { flash("Tick the warnings you are signing off."); return; }
    if (action === "reject" && !confirm("Reject this run? It can never be promoted, and this cannot be undone.")) return;
    try {
      await api(`/api/runs/${encodeURIComponent(data.run_id)}/${action}`, action === "approve" ? { reason: reason.value, checks } : { reason: reason.value });
      view.typing = false;
      view.seen = null;
      flash(action === "approve" ? `Signed off by ${data.approver}.` : `Rejected by ${data.approver}.`, true);
      refresh();
    } catch (error) {
      flash(error.message);
    }
  };
  card.append(el("label", { for: "reason", text: `Reason (as ${data.approver})` }), reason,
    el("button", { type: "button", class: "approve", disabled: !data.warnings.length || signedOff, onclick: () => decide("approve"),
      text: signedOff ? "You signed these off" : "Approve ticked warnings" }),
    el("button", { type: "button", class: "reject", onclick: () => decide("reject"), text: "Reject model" }));
  return card;
}

function filesCard(data) {
  const card = el("section", { class: "card flat" }, el("div", { class: "card-head" }, el("h2", { text: "Files in this commit" }),
    el("span", { class: "aside", text: `${data.files.length} file(s)` })));
  const list = el("div", { class: "list" });
  for (const f of data.files) {
    const kind = f.left_out ? `left out: ${f.kind}` : f.kind;
    list.append(el("div", { class: "item", title: f.path },
      el("span", { class: "grow mono", text: f.path }),
      el("span", { class: "tag " + (f.left_out ? "" : f.downloaded ? "passed" : ""), text: kind })));
  }
  const dropped = Object.keys(data.dropped || {}).length;
  card.append(el("div", { class: "card-body" }, list,
    el("div", { class: "sub", text: data.files.length ? `Downloaded files are hash-checked against the pinned commit.${dropped ? ` ${dropped} file(s) dropped by the rebuild.` : ""}` : "Files are listed once the commit is pinned." })));
  return card;
}

function scannersCard(data) {
  const card = el("section", { class: "card flat" }, el("div", { class: "card-head" }, el("h2", { text: "Scanners" })));
  const scan = data.steps.find((s) => s.id === "scan");
  const list = el("div", { class: "list" });
  const names = Object.keys(data.scanners || {});
  if (!names.length) list.append(el("div", { class: "sub", text: "No scanner has run yet." }));
  for (const name of names) {
    const check = scan.checks.find((c) => c.name.toLowerCase() === name.toLowerCase());
    const status = check ? check.status : "pending";
    list.append(el("div", { class: "item" },
      el("div", { class: "grow" }, el("div", { text: name }), el("div", { class: "sub", text: data.scanners[name] })),
      el("span", { class: "tag " + status, text: WORDS[status] || status })));
  }
  card.append(el("div", { class: "card-body" }, list));
  return card;
}

// What the run tested, as the server derived it from the run's checks: nothing here is
// decided in the page, and a phase with no checks says "not exercised", never passed.
function statusTag(status) {
  return el("span", { class: "tag " + status, text: WORDS[status] || status.replace("-", " ") });
}

function phasesCard(coverage) {
  const list = el("div", { class: "list" });
  for (const p of coverage.phases) {
    list.append(el("div", { class: "item" },
      el("div", { class: "grow" }, el("div", { text: p.phase }), el("div", { class: "sub", text: p.detail })),
      statusTag(p.status)));
  }
  return el("section", { class: "card flat" },
    el("div", { class: "card-head" }, el("h2", { text: "What this run tested" }),
      el("span", { class: "aside", text: "derived from the checks" })),
    el("div", { class: "card-body" }, list));
}

function matrixCard(coverage) {
  const rows = coverage.matrix.map((r) => el("tr", {},
    el("th", { scope: "row", class: "mono", text: r.check ? `${r.step}/${r.check}` : r.step }),
    el("td", {}, statusTag(r.status), r.routine ? el("span", { class: "sub", text: " routine" }) : null),
    el("td", { text: r.detail })));
  const counts = {};
  for (const r of coverage.matrix) counts[r.status] = (counts[r.status] || 0) + 1;
  const summary = Object.entries(counts).map(([k, v]) => `${v} ${WORDS[k] || k.replace("-", " ")}`).join(", ");
  return el("section", { class: "card flat" },
    el("details", {},
      el("summary", { class: "card-head" }, el("h2", { text: "Every check" }), el("span", { class: "aside", text: summary })),
      el("div", { class: "card-body" }, el("table", { class: "kv" }, el("tbody", {}, rows)))));
}

function familyCard(coverage) {
  const f = coverage.family;
  const name = f.model_type ? `${f.name} (${f.model_type})` : "Model family";
  const tier = f.tier === "checked" ? "fully checked" : f.tier === "review" ? "review tier" : f.tier || "";
  const rows = coverage.families.map((r) => el("tr", {},
    el("th", { scope: "row", class: "mono", text: r.model_type }), el("td", { text: r.tier === "checked" ? "fully checked" : "review tier" })));
  return el("section", { class: "card flat" },
    el("div", { class: "card-head" }, el("h2", { text: name }), statusTag(f.status)),
    el("div", { class: "card-body" },
      el("div", { text: tier ? `${tier}: ${f.detail}` : f.detail }),
      el("details", {}, el("summary", { class: "sub", text: `Registered families (${coverage.families.length}); anything else is unsupported` }),
        el("table", { class: "kv" }, el("tbody", {}, rows)))));
}

function ggufCard(group) {
  const list = el("div", { class: "list" },
    el("div", { class: "item" }, el("div", { class: "grow" }, el("div", { text: "Served in the GPU test" }), el("div", { class: "sub", text: group.serving.detail })), statusTag(group.serving.status)),
    el("div", { class: "item" }, el("div", { class: "grow" }, el("div", { text: "Weight diff against the base" }), el("div", { class: "sub", text: group.weight_diff.detail })), statusTag(group.weight_diff.status)));
  for (const c of group.checks) {
    list.append(el("div", { class: "item" }, el("div", { class: "grow" }, el("div", { class: "mono", text: `${c.step}/${c.check}` }), el("div", { class: "sub", text: c.detail })), statusTag(c.status)));
  }
  return el("section", { class: "card flat" },
    el("div", { class: "card-head" }, el("h2", { text: "GGUF" }), el("span", { class: "aside", text: `${group.files.length} file(s)` })),
    el("div", { class: "card-body" }, el("div", { class: "sub mono", text: group.files.join(", ") }), list));
}

function manifestCard(data) {
  const approvals = data.approvals.map((a) => `${a.by} (${a.reason})`).join("; ");
  const rows = [
    ["Source", data.source.url],
    ["Pinned commit", data.source.commit || "not pinned yet"],
    ["Files", `${data.files.filter((f) => !f.left_out).length} kept, ${data.excluded_files.length} left out`],
    ["Scanners", Object.entries(data.scanners || {}).map(([k, v]) => `${k} ${v}`).join(", ") || "none yet"],
    ["Templates", (data.templates || []).map((t) => `${t.name}: ${t.verdict}`).join(", ") || "none"],
    ["Rebuilt files", String((data.rebuilt || []).length)],
    ["Approved by", approvals || "nobody yet"],
    ["Promoted to", data.promoted ? data.promoted.location : "not promoted"],
  ];
  return el("section", { class: "card flat" },
    el("div", { class: "card-head" }, el("h2", { text: "Manifest so far" }), el("span", { class: "aside", text: "CycloneDX ML-BOM, signed when promoted" })),
    el("div", { class: "card-body" }, el("table", { class: "kv" }, el("tbody", {}, rows.map(([k, v]) => el("tr", {}, el("th", { scope: "row", text: k }), el("td", { text: v })))))));
}

// Who decides. Nobody is signed in: the name comes from --by or LAZARET_APPROVER. In
// single-operator mode it is not checked; in team mode each approval is signed with
// that person's own key, and the server refuses one without it.
function whoText(data) {
  if (!data.approver) return "Read only: start lazaret ui with --by to request, approve or reject";
  return data.approval_mode === "team"
    ? `Deciding as ${data.approver} (team mode: decisions are signed with this person's key)`
    : `Deciding as ${data.approver} (single operator: the name is not checked)`;
}

// Starting a run.
$("request-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const model = $("model").value.trim();
  if (!model) { flash("Paste a Hugging Face model URL or owner/name."); return; }
  try {
    const started = await api("/api/requests", { model, revision: $("revision").value.trim() });
    $("model").value = "";
    $("revision").value = "";
    flash(`Started a run for ${started.model}. It shows up below once the commit is pinned.`, true);
    location.hash = "";
    route();
  } catch (error) {
    flash(error.message);
  }
});

window.addEventListener("hashchange", route);
route();
