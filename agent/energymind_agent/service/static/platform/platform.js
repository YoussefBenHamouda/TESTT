// EnergyMind platform: live incidents, the agent's reasoning as it happens, case files, evidence, integrations.
"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pct = (x) => (x === null || x === undefined ? "–" : `${Math.round(100 * x)}%`);
const sp = (s) => String(s ?? "").replaceAll("_", " ");
const STEPS = ["validate", "context", "assess", "law_screen", "plan", "act", "retrieve", "propose", "policy", "dispatch", "await"];
const WORKING = new Set(["evidence_received", "investigating", "retrieving", "proposing", "policy_evaluated"]);
const REPAIR = new Set(["quarantine_channel", "advisory_estimate"]);
const FAMILY = { meter_bias: "measurement", meter_drift: "measurement", meter_frozen: "measurement",
  meter_dropout: "measurement", sustained_undervoltage: "grid", localized_grid_outage: "grid",
  transformer_overload: "grid", pv_partial_shading: "asset", battery_charge_failure: "asset",
  battery_discharge_failure: "asset" };
const S = { key: "", cursor: 0, events: [], incidents: [], feeder: null, thresholds: null, view: "live",
  incFilter: "all", sel: null, evData: null, evSel: null, tick: 0, lastIncidentsAt: 0, newEvents: false };

// ---------------------------------------------------------------- plumbing
async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { "X-API-Key": S.key, "Content-Type": "application/json", ...(opts.headers || {}) } });
  const text = await r.text();
  let body = null; try { body = text ? JSON.parse(text) : null; } catch (e) { body = { detail: text }; }
  if (!r.ok) { const err = new Error((body && (body.detail || body.reason)) || `HTTP ${r.status}`); err.status = r.status; err.body = body; throw err; }
  return body;
}
function show(view) {
  S.view = view;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `v-${view}`));
  if (view === "incidents") renderIncidentList();
  if (view === "evidence" && !S.evData) loadEvidence();
  if (view === "integrations") loadIntegrations();
}
const fmtTime = (ts) => (ts ? String(ts).slice(11, 19) : "");

// ---------------------------------------------------------------- what each step of the agent means
// who opened an incident: the detector's label and confidence, or the physics watch (no score to show)
function opener(i) {
  if (i.origin === "physics") return `physics: <b>a law broke</b> <span class="muted">(no detector score)</span>`;
  return `detector: <b>${esc(sp(i.label))}</b> ${i.confidence ?? ""}${i.origin === "both" ? " · a law broke too" : ""}`;
}

function sentence(e) {
  const list = (xs) => (xs || []).map((x) => `<code>${esc(x)}</code>`).join(", ");
  switch (e.type) {
    case "hypotheses_initial": return ["sup", e.source === "equipment"
      ? `The house's meter shows its own equipment: also considering ${list(e.causes)}`
      : e.source === "physics"
        ? `New investigation opened by a broken physical law (no detector score). Every rival cause is open (${(e.causes || []).length}).`
        : `New investigation: the detector says <b>${esc(sp(e.label))}</b> (${e.confidence}). Every rival cause is open (${(e.causes || []).length}).`];
    case "context": return ["", `Read the grid context of the house from <b>${esc(e.source)}</b>${(e.gaps || []).length ? ` <span class="muted">(gaps: ${esc(e.gaps.slice(0, 2).join("; "))})</span>` : ""}`];
    case "grid_context_unavailable": return ["cut", `Grid context unavailable (${esc(e.error)}): continuing with less`];
    case "inventory": return ["law", `Physical laws this context allows: ${list(e.applicable) || "<span class=muted>none</span>"}`];
    case "law_screen": {
      const laws = Object.entries(e).filter(([k]) => /^L\d+_/.test(k) && e[k] !== "not_applicable");
      return ["law", `Physical laws checked: ${laws.map(([k, v]) => `${esc(k.split("_")[0])} <span class="st-${esc(v)}">${esc(v)}</span>`).join(" · ") || "none evaluable"}`];
    }
    case "hypotheses_updated": {
      const cut = (e.eliminated || []).length, sup = (e.supported || []).length;
      return [cut ? "cut" : sup ? "sup" : "", `<b>${esc(sp(e.source))}</b>${e.outcome ? ` <span class="muted">(${esc(String(e.outcome).slice(0, 120))})</span>` : ""}: ${sup ? `supports ${list(e.supported)}` : ""}${sup && cut ? "; " : ""}${cut ? `<span class="bad">rules out</span> ${list(e.eliminated)}` : ""}${!sup && !cut ? `<span class="muted">changes nothing</span>` : ""} <span class="ev">${(e.still_open || []).length} open</span>`];
    }
    case "agent_turn": {
      const why = e.reasoning ? `<details><summary class="muted">its reasoning</summary><div class="reason">${esc(e.reasoning)}</div></details>` : "";
      if (!e.tool) return ["llm", `Agent turn ${e.n}: thinks aloud <span class="muted">${esc(String(e.said || "").slice(0, 160))}</span>${why}`];
      const args = e.args ? Object.entries(e.args).map(([k, v]) => `${esc(k)}=<code>${esc(typeof v === "string" ? v : JSON.stringify(v))}</code>`).join(" ") : "";
      return [e.ok ? "llm" : "cut", `Agent turn ${e.n}: calls <code>${esc(e.tool)}</code> ${args} → ${e.ok ? `<span class="good">ok</span>` : `<span class="warn">${esc(String(e.error || "error").slice(0, 120))}</span>`}${e.evidence_id ? ` <span class="ev">${esc(e.evidence_id)}</span>` : ""}${e.tokens ? ` <span class="ev">${e.tokens} tok</span>` : ""}${why}`];
    }
    case "agent_finished": return [e.submitted ? "sup" : "cut", e.submitted ? `The agent concluded after <b>${e.turns}</b> turns (${e.tokens} tokens)` : `Agent unavailable: ${esc(e.unavailable || "")}`];
    case "agent_unavailable": return ["cut", `The LLM could not answer: ${esc(e.reason || "")}`];
    case "agent_recommendation": return ["pol", `The agent recommends <code>${esc(e.proposed)}</code>: <b>${esc(e.outcome)}</b> <span class="muted">${esc(e.reason || "")}</span>`];
    case "claim_check": return [e.passed ? "sup" : "cut", e.passed ? `Explanation passed the claim checker` : `Claim checker rejected the agent's explanation${e.repair ? " (one repair turn)" : ""}: <span class="muted">${esc((e.failures || []).slice(0, 2).join("; "))}</span>`];
    case "operator_question": return ["pol", `An operator asked the agent: <b>${esc(e.question || "")}</b>`];
    case "plan": return ["", e.next === "run_check"
      ? `Chooses check <code>${esc(e.check)}</code>${e.chosen_by === "llm" ? ` <span class="tag llm">LLM</span>` : ""}: ${esc(e.reason || "")}`
      : e.next === "simulate" ? `Simulates a hypothesis: ${esc(e.reason || "")}` : `Stops investigating: ${esc(sp(e.reason || ""))}`];
    case "tool_call": return ["", `Tool <code>${esc(e.tool)}</code>${e.check_id ? ` (${esc(e.check_id)})` : ""} → ${esc(e.status)}${e.duration_ms ? ` <span class="ev">${e.duration_ms} ms</span>` : ""}`];
    case "llm_call": return ["llm", `LLM ${esc(e.purpose === "plan" ? "orders the checks" : "writes the explanation")} <span class="tag llm">${esc(e.model || "")}</span> → ${e.accepted ? `<span class="good">accepted</span>` : `<span class="warn">not used</span> <span class="muted">${esc(String(e.why || "").slice(0, 100))}</span>`}`];
    case "proposal": return ["sup", `Writes the proposal: <b>${esc(e.status)}</b>${e.escalation_reason && e.escalation_reason !== "none" ? ` (${esc(sp(e.escalation_reason))})` : ""}: ${list(e.actions)}`];
    case "policy_decision": return ["pol", `Policy on <code>${esc(e.action)}</code>: <b>${esc(e.outcome)}</b> <span class="muted">${esc(e.reason || "")}</span>`];
    case "execution_intent": return ["pol", `About to apply <code>${esc(e.action)}</code>`];
    case "execution_result": return ["sup", `Applied <code>${esc(e.action)}</code> → ${esc(e.state || e.status || "")}`];
    case "shadow_not_executed": return ["pol", `Shadow mode: <code>${esc(e.action)}</code> would run, nothing executed`];
    case "superseded": return ["", `A newer version of the incident supersedes this one (${esc(sp(e.reason || ""))})`];
    case "more_evidence_requested": return ["pol", `A person asked for more evidence`];
    case "action_rejected": return ["pol", `A person rejected <code>${esc((e.action_hash || "").slice(7, 15))}</code>: ${esc(e.reason || "")}`];
    case "action_expired": return ["", `An action expired before a decision`];
    case "watchdog_fallback": return ["cut", `Watchdog: an investigation stalled and got its fallback proposal`];
    case "input_rejected": return ["cut", `Verdict refused (${esc(e.reason)})`];
    case "input_salvaged": return ["", `Verdict parts dropped and named, never invented: ${esc((e.gaps || []).slice(0, 2).join("; "))}`];
    case "certificate_ignored": return ["", `Past cases not used (${esc(e.reason)})`];
    case "checkpoints_pruned": return ["", `Maintenance: ${e.count} finished checkpoints pruned`];
    case "investigation_timing": return ["", `Automatic part done in <b>${e.seconds} s</b> → ${esc(sp(e.state))}`];
    case "effect_reverted": return ["pol", `A person reverted an applied action`];
    case "outcome_reviewed": return ["sup", `A reviewed outcome was recorded (it can become a shared case)`];
    default: return ["", `<span class="muted">${esc(sp(e.type))}</span>`];
  }
}

// ---------------------------------------------------------------- live: feeder
function layoutFeeder(f) {
  if (!f.branches.length) {                             // no graph: houses in a row
    const W = 520, n = f.houses.length || 1;
    return { nodes: {}, edges: [], houses: f.houses.map((h, i) => ({ ...h, x: 30 + i * ((W - 60) / Math.max(1, n - 1)), y: 150 })) };
  }
  const adj = {};
  for (const b of f.branches) { (adj[b.from] ||= []).push(b.to); (adj[b.to] ||= []).push(b.from); }
  const root = (f.ext_grids && f.ext_grids[0]) || f.branches[0].from;
  const depth = { [root]: 0 }, kids = {}, order = [root];
  for (let i = 0; i < order.length; i++) {
    for (const nb of adj[order[i]] || []) if (!(nb in depth)) { depth[nb] = depth[order[i]] + 1; (kids[order[i]] ||= []).push(nb); order.push(nb); }
  }
  let leaf = 0; const y = {};
  const place = (n) => { const k = kids[n] || []; if (!k.length) { y[n] = leaf++; return y[n]; } const ys = k.map(place); y[n] = (Math.min(...ys) + Math.max(...ys)) / 2; return y[n]; };
  place(root);
  const maxD = Math.max(...Object.values(depth), 1), maxY = Math.max(leaf - 1, 1);
  const P = (n) => ({ x: 26 + (depth[n] / maxD) * 440, y: 18 + (y[n] / maxY) * 264 });
  const nodes = Object.fromEntries(Object.keys(depth).map((n) => [n, P(n)]));
  const edges = f.branches.filter((b) => nodes[b.from] && nodes[b.to]).map((b) => ({ a: nodes[b.from], b: nodes[b.to], type: b.type }));
  return { nodes, edges, root: nodes[root], houses: f.houses.map((h) => ({ ...h, ...(nodes[h.bus] || { x: 490, y: 150 }) })) };
}
function houseStates() {
  const st = {};
  const rank = { alarm: 4, work: 3, wait: 2, done: 1 };
  const now = Date.now();
  for (const inc of S.incidents) {
    let s = inc.pending ? "wait" : WORKING.has(inc.state) ? "work" : "done";
    if (now - Date.parse(inc.updated_at) < 8000 && s === "work") s = "alarm";
    for (const h of inc.nodes || [inc.node]) if (!st[h] || rank[s] > rank[st[h]]) st[h] = s;
  }
  return st;
}
function drawFeeder() {
  if (!S.feeder) return;
  const L = layoutFeeder(S.feeder), st = houseStates();
  let svg = L.edges.map((e) => `<line class="line" x1="${e.a.x}" y1="${e.a.y}" x2="${e.b.x}" y2="${e.b.y}"/>`).join("");
  if (L.root) svg += `<circle class="trafo" cx="${L.root.x}" cy="${L.root.y}" r="9"/><text x="${L.root.x}" y="${L.root.y - 14}" font-size="10" fill="currentColor" opacity=".6" text-anchor="middle">transformer</text>`;
  svg += L.houses.map((h) => `<g class="house ${st[h.house] || ""}" data-h="${esc(h.house)}"><rect x="${h.x - 15}" y="${h.y - 9}" width="30" height="18" rx="4"/><text x="${h.x}" y="${h.y}">${esc(h.house.replace(/^house_/, ""))}</text><title>${esc(h.house)}</title></g>`).join("");
  $("feeder").innerHTML = svg;
  $("feeder").querySelectorAll(".house").forEach((g) => g.onclick = () => {
    const inc = S.incidents.find((i) => (i.nodes || []).includes(g.dataset.h));
    if (inc) openIncident(inc.investigation_id);
  });
}

// ---------------------------------------------------------------- live: cards, counters, feed
function cardClass(inc) { return inc.pending ? "wait" : WORKING.has(inc.state) ? "work" : "done"; }
function renderCards() {
  // one card per incident: its highest version (the list stays ordered by the incident's latest activity)
  const top = new Map();
  for (const inc of S.incidents) if (!top.has(inc.incident_id) || inc.version > top.get(inc.incident_id).version) top.set(inc.incident_id, inc);
  const latest = [...top.values()];
  if (!latest.length) return;
  $("cards").innerHTML = latest.slice(0, 40).map((inc) => {
    const at = STEPS.indexOf(inc.step), done = !WORKING.has(inc.state);
    const steps = STEPS.map((s, i) => `<span class="${done || i < at ? "on" : i === at ? "now" : ""}" title="${s}"></span>`).join("");
    const c = inc.causes || {};
    const others = (inc.nodes || []).length - 1;
    return `<div class="card ${cardClass(inc)}" data-id="${esc(inc.investigation_id)}">
      <div class="t"><span class="who">${esc(inc.node)}${others > 0 ? ` <span class="muted">+${others}</span>` : ""}</span>
        <span class="meta">${esc(fmtTime(inc.updated_at))} · v${inc.version}</span></div>
      <div class="meta">${opener(inc)} · ${esc(sp(inc.state))}${inc.footprint ? ` · ${esc(sp(inc.footprint))}` : ""}</div>
      <div class="steps">${steps}</div>
      <div class="causes"><span class="st-supported">${(c.supported || []).length} supported</span>
        <span class="st-open">${(c.open || []).length} open</span><span class="muted">${(c.eliminated || []).length} ruled out</span>
        ${inc.generator ? `<span class="tag ${inc.generator === "llm" ? "llm" : "tpl"}">${inc.generator === "llm" ? "LLM explanation" : "template"}</span>` : ""}</div>
      ${inc.proposal_status ? `<div class="meta" style="margin-top:6px">proposal <b>${esc(inc.proposal_status)}</b>${inc.escalation && inc.escalation !== "none" ? ` · ${esc(sp(inc.escalation))}` : ""} · ${esc((inc.actions || []).map(sp).join(", "))}${inc.pending ? ` · <span style="color:var(--wait)">a person decides (${inc.pending})</span>` : ""}</div>` : ""}
    </div>`;
  }).join("");
  $("cards").querySelectorAll(".card").forEach((el) => el.onclick = () => openIncident(el.dataset.id));
}
function renderCounters() {
  const th = (S.thresholds || {}).advisory_min ?? 0.7;
  const starts = S.events.filter((e) => e.type === "hypotheses_initial" && e.source === "verdict");
  const ruleRepairs = starts.filter((e) => e.label === "measurement_problem" && e.confidence >= th).length;
  const applied = S.events.filter((e) => e.type === "execution_result" && REPAIR.has(e.action)).length;
  const llm = S.events.filter((e) => e.type === "llm_call");
  const items = [
    ["investigations", starts.length], ["incidents", new Set(S.incidents.map((i) => i.incident_id)).size],
    ["a person decides", S.incidents.filter((i) => i.pending).length],
    ["LLM calls", `${llm.filter((e) => e.accepted).length}/${llm.length}`],
    ["rule would repair", ruleRepairs], ["agent repaired", applied]];
  $("counters").innerHTML = items.map(([k, v]) => `<div class="counter"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("");
}
function pushFeed(events) {
  const html = events.filter((e) => e.type !== "lease").map((e) => {
    const [cls, txt] = sentence(e);
    return `<li class="${cls}"><span class="when">${esc(fmtTime(e.ts))}</span>${e.incident_id ? `<span class="ev">${esc(String(e.incident_id).slice(-9))}</span> ` : ""}${txt}</li>`;
  }).reverse().join("");
  $("feed").insertAdjacentHTML("afterbegin", html);
  while ($("feed").children.length > 300) $("feed").lastChild.remove();
}

// ---------------------------------------------------------------- polling
async function pollEvents(initial = false) {
  for (let guard = 0; guard < (initial ? 40 : 3); guard++) {
    const d = await api(`/v1/platform/events?after=${S.cursor}`);
    if (!d.events.length) break;
    S.cursor = d.next;
    S.events.push(...d.events);
    if (S.events.length > 20000) S.events = S.events.slice(-20000);
    if (!initial || d.next >= d.total - 300) pushFeed(d.events.slice(-300));
    S.newEvents = true;
    if (d.next >= d.total) break;
  }
}
async function pollIncidents() {
  S.incidents = await api("/v1/platform/incidents");
  S.lastIncidentsAt = Date.now();
  renderCards(); renderCounters(); drawFeeder();
  if (S.view === "incidents") renderIncidentList(false);
}
async function pollStatus() {
  try {
    const r = await (await fetch("/readyz")).json();
    $("st-agent").className = `chip ${r.ready ? "ok" : "bad"}`; $("st-agent").textContent = r.ready ? "agent ready" : "agent not ready";
    const llmDeg = (r.degraded || []).find((x) => x.startsWith("llm"));
    $("st-llm").className = `chip ${llmDeg ? "warn" : "ok"}`; $("st-llm").textContent = llmDeg ? (llmDeg.includes("not configured") ? "LLM off" : "LLM failing") : "LLM on";
    $("st-llm").title = llmDeg || "Groq: orders checks and writes explanations";
  } catch (e) { $("st-agent").className = "chip bad"; $("st-agent").textContent = "agent down"; }
}
async function pollReplay() {
  try {
    const s = await api("/v1/platform/replay");
    const run = ["starting", "running", "stopping"].includes(s.state);
    $("st-replay").className = `chip ${run ? "run" : s.state === "failed" ? "bad" : ""}`;
    $("st-replay").textContent = `replay ${s.state}`;
    const tot = s.events_total;
    $("rBar").style.width = tot ? `${Math.round(100 * s.events_done / tot)}%` : run ? "3%" : "0";
    $("rText").textContent = s.state === "starting" ? "Their model is scoring every house of the range…"
      : run ? `Event ${s.events_done} of ${tot ?? "?"} posted to the agent.`
      : s.state === "failed" ? `Failed: ${s.error}` : s.state === "idle" ? "Their model scores every house; each non-normal event is posted to the agent as their producer will."
      : `Replay ${s.state}: ${s.events_done} event(s) sent.`;
    $("rStart").disabled = run; $("rStop").disabled = !run;
  } catch (e) {
    $("st-replay").className = "chip"; $("st-replay").textContent = "replay not configured";
    $("rText").textContent = e.message; $("rStart").disabled = true; $("rStop").disabled = true;
  }
}
async function tick() {
  S.tick++;
  try {
    await pollEvents();
    if (S.newEvents || Date.now() - S.lastIncidentsAt > 5000) { S.newEvents = false; await pollIncidents(); }
    if (S.tick % 2 === 0) await pollReplay();
    if (S.tick % 4 === 0) await pollStatus();
    else drawFeeder();
  } catch (e) { if (e.status === 401) askKey(); }
}

// ---------------------------------------------------------------- incidents: case file and decisions
const GROUPS = { all: () => true, "a person decides": (i) => i.pending > 0, investigating: (i) => WORKING.has(i.state),
  closed: (i) => !WORKING.has(i.state) && !i.pending };
function renderIncidentList(full = true) {
  $("incFilters").innerHTML = Object.keys(GROUPS).map((g) => `<span class="${S.incFilter === g ? "on" : ""}" data-g="${g}">${g}</span>`).join("");
  $("incFilters").querySelectorAll("span").forEach((el) => el.onclick = () => { S.incFilter = el.dataset.g; renderIncidentList(); });
  const rows = S.incidents.filter(GROUPS[S.incFilter]);
  $("incCount").textContent = `${rows.length}`;
  $("incList").innerHTML = rows.map((i) => `<li data-id="${esc(i.investigation_id)}" class="${S.sel === i.investigation_id ? "sel" : ""}">
    <div><b>${esc(i.node)}</b>${(i.nodes || []).length > 1 ? ` <span class="muted">+${i.nodes.length - 1}</span>` : ""} · ${opener(i)}</div>
    <div class="m">${esc(fmtTime(i.updated_at))} · v${i.version} · ${esc(sp(i.state))}${i.pending ? " · a person decides" : ""}</div></li>`).join("") || `<li class="muted">none</li>`;
  $("incList").querySelectorAll("li[data-id]").forEach((el) => el.onclick = () => openIncident(el.dataset.id));
}
function phase1Actions(label, conf, th) {
  if (label === "measurement_problem") {
    if (conf >= th.auto_quarantine_min) return ["quarantine_channel"];
    if (conf >= th.advisory_min) return ["advisory_estimate", "flag_sample"];
    return ["flag_sample"];
  }
  return ["flag_sample", "request_inspection"];
}
function lawTable(rep) {
  if (!rep) return `<p class="muted">No law screen: nothing checkable with the context received.</p>`;
  const rows = rep.results.map((r) => {
    const c = r.check || {};
    const exp = c.expected_lo !== null && c.expected_lo !== undefined ? `${c.expected_lo} … ${c.expected_hi}` : "";
    return `<tr><td><code>${esc(r.law_id)}</code>${r.fallback ? ` <span class="muted">(${esc(r.fallback)})</span>` : ""}</td>
      <td><span class="tag st-${esc(r.status)}">${esc(sp(r.status))}</span></td><td class="num">${c.observed ?? ""}</td>
      <td>${esc(exp)} ${esc(c.unit || "")}</td><td class="muted">${esc(r.status === "not_applicable" ? (r.missing || []).join("; ") : (c.note || ""))}</td></tr>`;
  }).join("");
  const sym = (rep.symptoms || []).map((s) => `<span class="tag">${esc(s.finding)} on ${esc(s.channel)} ${esc(s.phase)}</span>`).join(" ");
  return `<table><thead><tr><th>Law</th><th>Result</th><th class="num">Observed</th><th>Expected</th><th>Why / note</th></tr></thead><tbody>${rows}</tbody></table>${sym ? `<p>Symptom screen: ${sym}</p>` : ""}`;
}
function board(p) {
  const hs = (p && p.hypotheses) || [];
  const nm = (h) => (h.channel ? `${h.kind}:${h.channel}` : h.kind);
  const col = (st, title) => `<div class="box"><div class="k">${title}</div><ul>${hs.filter((h) => h.status === st).map((h) =>
    `<li class="st-${st}">${esc(nm(h))} <span class="ev">${esc(((st === "eliminated" ? h.contradicting_evidence_ids : h.supporting_evidence_ids) || []).join(", "))}</span></li>`).join("") || `<li class="muted">none</li>`}</ul></div>`;
  return `<div class="board">${col("supported", "Supported by evidence")}${col("open", "Still open")}${col("eliminated", "Ruled out by evidence")}</div>`;
}
function caseFile(d, extra = {}) {
  const res = d.resource || {}, p = res.proposal || {};
  const th = S.thresholds || { auto_quarantine_min: 0.9, advisory_min: 0.7 };
  const verdicts = d.verdicts && d.verdicts.length ? d.verdicts : (extra.verdicts || []);
  const shap = ((d.attribution || {}).items || []).slice(0, 5).map(([f, v]) => `<li><code>${esc(f)}</code> <span class="ev">${typeof v === "number" ? v.toFixed(3) : esc(v)}</span></li>`).join("");
  const pending = new Set(res.pending_approval_action_hashes || []);
  const decisions = d.decisions || {};
  const acts = (p.proposed_actions || []).map((a) => {
    const dec = decisions[a.action_hash] || {};
    const applied = (d.executed || []).includes(a.action_hash) || (extra.applied || []).includes(a.action);
    const btns = pending.has(a.action_hash) && !extra.readOnly ? ` <button class="small ok" data-dec="approved" data-h="${a.action_hash}">approve</button> <button class="small no" data-dec="rejected" data-h="${a.action_hash}">reject</button>` : "";
    return `<li><code>${esc(a.action)}</code> <span class="ev">${esc((a.scope || {}).node_id || "")}</span> → ${esc(dec.outcome || "?")}${applied ? ` <span class="good">applied</span>` : ""}${btns}</li>`;
  }).join("");
  const steps = (d.trace || []).map((e) => { const [cls, txt] = sentence(e); return `<li class="${cls}">${txt}</li>`; }).join("");
  const ex = p.explanation || {};
  return `
    ${extra.header || ""}
    <div class="three">
      <div class="box"><div class="k">The detector said</div>
        ${verdicts.map((v) => `<div><code>${esc(v.node_id || v.node)}</code> <b>${esc(sp(v.label))}</b> ${v.confidence}</div>`).join("")
          || `<div class="muted">No detector verdict: a broken physical law opened this case${(d.leads || []).length ? ` (${(d.leads || []).flatMap((l) => l.violated_laws || []).map((x) => `<code>${esc(x)}</code>`).join(", ")})` : ""}.</div>`}
        ${shap ? `<div class="k" style="margin-top:8px">SHAP: model behaviour, not a cause</div><ul>${shap}</ul>` : ""}</div>
      <div class="box"><div class="k">The Phase 1 rule would</div>
        <ul>${verdicts.map((v) => `<li><code>${esc(v.node_id || v.node)}</code> ${phase1Actions(v.label, v.confidence, th).map((a) => `<code>${esc(a)}</code>`).join(" ")}${extra.truthOf ? ` <span class="ev">${esc(sp(extra.truthOf[v.node] || "no anomaly here"))}</span>` : ""}</li>`).join("")}</ul></div>
      <div class="box agent"><div class="k">The agent proposes</div>
        <div><b>${esc(p.status || res.state || "")}</b>${p.escalation_reason && p.escalation_reason !== "none" ? ` · ${esc(sp(p.escalation_reason))}` : ""}</div>
        <ul>${acts || `<li class="muted">no action yet</li>`}</ul><div id="decOut" class="hint"></div></div>
    </div>
    <h4>How the agent reasoned</h4><ol class="timeline">${steps || `<li class="muted">no trace yet</li>`}</ol>
    ${extra.readOnly ? "" : `<div class="ask"><input id="askIn" maxlength="500" placeholder="Ask the agent a question about this case (operator key)"> <button id="askBtn" class="small">ask</button> <span id="askOut" class="hint"></span></div>`}
    <h4>Physical laws on this house and window</h4>${lawTable(d.law_report)}
    <h4>Causes</h4>${board(p)}
    <h4>Explanation for the operator ${ex.generator ? `<span class="tag ${ex.generator === "llm" ? "llm" : "tpl"}">${ex.generator === "llm" ? `written by ${esc(ex.llm_model || "the LLM")}, claim-checked` : "template"}</span>` : ""}</h4>
    <div class="expl">${esc(ex.text || "")}</div>
    ${(p.missing || []).length ? `<p class="hint">What would let it decide: ${esc(p.missing.slice(0, 6).join("; "))}</p>` : ""}
    ${(d.data_gaps || []).length ? `<p class="hint">What it could not check: ${esc(d.data_gaps.slice(0, 6).join("; "))}</p>` : ""}`;
}
async function openIncident(id) {
  S.sel = id; show("incidents");
  $("caseFile").innerHTML = `<div class="empty">Loading…</div>`;
  try {
    const d = await api(`/v1/platform/incidents/${encodeURIComponent(id)}`);
    const res = d.resource;
    $("caseFile").innerHTML = caseFile(d, { header: `<h3>${esc(res.incident_id)} · version ${res.incident_version} · ${esc(sp(res.state))} <span class="muted">${esc(id)}</span></h3>` });
    $("caseFile").querySelectorAll("button[data-dec]").forEach((b) => b.onclick = () => decide(id, b.dataset.h, b.dataset.dec));
    const ab = $("askBtn"); if (ab) ab.onclick = () => askAgent(id);
  } catch (e) { $("caseFile").innerHTML = `<div class="empty bad">${esc(e.message)}</div>`; }
}
async function askAgent(id) {
  const q = ($("askIn").value || "").trim();
  if (!q) return;
  try {
    const r = await api(`/v1/investigations/${encodeURIComponent(id)}/questions`, { method: "POST", body: JSON.stringify({ question: q }) });
    $("askOut").innerHTML = `<span class="good">The agent is investigating again (version ${r.incident_version}).</span>`;
    setTimeout(() => openIncident(r.investigation_id), 1500);
  } catch (e) {
    $("askOut").innerHTML = `<span class="bad">${e.status === 403 ? "Asking needs the OPERATOR key." : esc(e.message)}</span>`;
  }
}
async function decide(id, hash, decision) {
  let reason = "";
  if (decision === "rejected") { reason = prompt("Why reject? (recorded in the audit trail)") || ""; if (!reason.trim()) return; }
  try {
    await api("/v1/operator/decisions", { method: "POST", body: JSON.stringify({ investigation_id: id, action_hash: hash, decision, reason }) });
    $("decOut").innerHTML = `<span class="good">Decision recorded by the approval service.</span>`;
    setTimeout(() => openIncident(id), 1200);
  } catch (e) {
    $("decOut").innerHTML = `<span class="bad">${e.status === 403 ? "Deciding needs the OPERATOR key (you signed in with another one)." : esc(e.message)}</span>`;
  }
}

// ---------------------------------------------------------------- evidence (the impact study)
const famTag = (truth) => `<span class="tag fam-${truth ? (FAMILY[truth] || "none") : "none"}">${esc(truth ? sp(truth) : "no anomaly")}</span>`;
async function loadEvidence() {
  try {
    const d = await api("/v1/platform/evidence");
    if (!d.available) { $("evTiles").innerHTML = `<div class="empty">${esc(d.why)}</div>`; return; }
    S.evData = d;
    const p1 = d.summary.phase1 || {}, ag = d.summary.agent || {};
    const t = (k, a, b, sub) => `<div class="tile"><div class="k">${k}</div><div class="vs">${a === null ? "" : `<div><span class="v">${a}</span><span class="who">Phase 1 rule</span></div>`}<div><span class="v">${b}</span><span class="who">agent</span></div></div><div class="sub">${sub}</div></div>`;
    $("evTiles").innerHTML = [
      t("Wrong data repairs", p1.wrong_repairs, ag.wrong_repairs, `rule on ${p1.events} house verdicts, agent on ${ag.events} investigated houses`),
      t("Correct automatic repairs", p1.correct_repairs, ag.correct_repairs, "a true meter fault repaired without a person"),
      t("True cause kept open", null, pct(ag.true_family_kept), "never ruled out"),
      t("True cause supported", null, pct(ag.true_cause_supported), "the exact cause backed by evidence"),
      t("A person decides", pct(p1.human_load_real), pct(ag.human_load_real), "real anomalies sent to a person"),
      t("Time to a proposal", null, `${ag.latency_p50_s ?? "–"} s`, `median, p95 ${ag.latency_p95_s ?? "–"} s`)].join("");
    $("evNote").textContent = `${d.note || ""} (${d.dataset}, ${String(d.from).slice(0, 10)} → ${String(d.to).slice(0, 10)})`;
    const by = ag.by_truth || {}, byp = p1.by_truth || {};
    $("evType").innerHTML = `<table><thead><tr><th>True anomaly</th><th class="num">Cases</th><th class="num">Rule wrong repairs</th><th class="num">Agent wrong repairs</th><th colspan="2">Agent: true cause supported</th><th class="num">A person decides</th></tr></thead><tbody>${Object.keys(by).sort().map((k) => `<tr><td>${famTag(k)}</td><td class="num">${by[k].n}</td><td class="num">${(byp[k] || {}).wrong_repairs ?? 0}</td><td class="num">${by[k].wrong_repairs}</td><td><div class="barc"><i style="width:${Math.round(100 * (by[k].cause_supported || 0))}%"></i></div></td><td class="num">${pct(by[k].cause_supported)}</td><td class="num">${by[k].human}/${by[k].n}</td></tr>`).join("")}</tbody></table>`;
    $("evCount").textContent = `${d.cases.length}`;
    $("evList").innerHTML = d.cases.map((c) => `<li data-e="${c.event}"><div>${famTag(c.truth)} <code>${esc(c.node || "")}</code>${c.nodes.length > 1 ? ` <span class="muted">+${c.nodes.length - 1}</span>` : ""}</div><div class="m">${esc(String(c.data_start || "").slice(0, 16))} · detector: ${esc(c.labels.join(", "))}${c.agent.cause_supported ? ` · <span class="good">cause supported</span>` : ""}</div></li>`).join("");
    $("evList").querySelectorAll("li").forEach((el) => el.onclick = () => openEvidence(+el.dataset.e));
  } catch (e) { $("evTiles").innerHTML = `<div class="empty bad">${esc(e.message)}</div>`; }
}
async function openEvidence(ev) {
  $("evList").querySelectorAll("li").forEach((el) => el.classList.toggle("sel", +el.dataset.e === ev));
  const c = await api(`/v1/platform/evidence/cases/${ev}`);
  const truthOf = Object.fromEntries((c.phase1 || []).map((r) => [r.node, r.truth]));
  $("evCase").innerHTML = caseFile({ ...(c.detail || {}), trace: c.trace }, {
    readOnly: true, applied: c.applied, truthOf, verdicts: c.verdicts.map((v) => ({ ...v, node_id: v.node })),
    header: `<h3>Case ${ev} · ${esc(String(c.data_start || "").slice(0, 16))} (data time)</h3><p>The agent investigated <code>${esc(c.agent.node || "")}</code>. Truth from the ML team's labels, revealed after the run: ${famTag(c.agent.truth)}</p>` });
}

// ---------------------------------------------------------------- integrations
async function loadIntegrations() {
  try {
    const d = await api("/v1/platform/integrations");
    $("intContract").textContent = `contract ${d.contract} · policy ${d.policy.version}`;
    $("ints").innerHTML = d.ports.map((p) => `<div class="int">
      <div class="t"><b><span class="dot ${esc(p.status)}"></span>${esc(p.title)}</b><span class="chip">${esc(p.status)}</span></div>
      <dl><dt>owner</dt><dd>${esc(p.owner)}</dd><dt>plugged in</dt><dd>${esc(p.plugged || "")}</dd>
        <dt>where</dt><dd><code>${esc(p.url || "–")}</code> <span class="muted">${esc(p.detail || "")}</span></dd>
        <dt>variable</dt><dd><code>${esc(p.env)}</code></dd><dt>contract</dt><dd>${esc(p.contract)}</dd>
        <dt>to plug in</dt><dd>${esc(p.plug_in || "")}</dd></dl></div>`).join("");
  } catch (e) { $("ints").innerHTML = `<div class="empty bad">${esc(e.message)}</div>`; }
}

// ---------------------------------------------------------------- source controls
async function startReplay() {
  const [from, to] = $("rRange").value.split("|");
  try { await api("/v1/platform/replay/start", { method: "POST", body: JSON.stringify({ from, to }) }); pollReplay(); }
  catch (e) { $("rText").textContent = e.message; }
}
async function stopReplay() { try { await api("/v1/platform/replay/stop", { method: "POST" }); pollReplay(); } catch (e) { $("rText").textContent = e.message; } }
async function sendVerdict() {
  const node = $("fHouse").value, label = $("fLabel").value, conf = +$("fConf").value, ago = +$("fAgo").value;
  const end = new Date(Date.now() - ago * 60000), start = new Date(end.getTime() - 15 * 60000);
  const rest = +((1 - conf) / 2).toFixed(4);
  const idx = { measurement_problem: 1, physical_event: 2, unresolved: 1 }[label];
  const probs = [rest, rest, rest]; probs[idx] = +(1 - 2 * rest).toFixed(4);
  const body = { verdict: { incident_id: "pending", node_id: node, start: start.toISOString(), end: end.toISOString(), probs,
    label, confidence: probs[idx], channels: [], hypotheses: [], model_version: "platform-form" }, source_tz: "UTC" };
  try {
    const r = await api("/v1/verdicts", { method: "POST", body: JSON.stringify(body) });
    $("fOut").innerHTML = r.investigation_id ? `<span class="good">Accepted: ${esc(r.incident_id)} v${r.incident_version}. Watch its card.</span>`
      : `${esc(r.reason || JSON.stringify(r))}`;
  } catch (e) {
    $("fOut").innerHTML = `<span class="bad">${e.status === 403 ? "Sending a verdict needs the OPS key (the operator key may only read and decide)." : esc(e.message)}</span>`;
  }
}

// ---------------------------------------------------------------- start
function askKey() { $("login").classList.remove("hidden"); $("keyIn").focus(); }
async function signIn(key) {
  S.key = key;
  try {
    await api("/v1/platform/incidents");
    try { sessionStorage.setItem("em-key", key); } catch (e) { /* storage may be blocked */ }
    $("login").classList.add("hidden"); $("keyErr").textContent = "";
    await boot();
  } catch (e) { $("keyErr").textContent = e.status === 403 ? "This key may not read the platform (use OPERATOR_KEY or OPS_KEY)." : e.message; askKey(); }
}
async function boot() {
  try { const i = await api("/v1/platform/integrations"); S.thresholds = i.policy.thresholds; } catch (e) { /* page still works */ }
  try { S.feeder = await api("/v1/platform/feeder"); $("feederSrc").textContent = `(${S.feeder.source}${S.feeder.snapshot ? `, ${S.feeder.snapshot}` : ""})`; } catch (e) { S.feeder = null; }
  $("fHouse").innerHTML = ((S.feeder || {}).houses || []).map((h) => `<option>${esc(h.house)}</option>`).join("");
  await pollEvents(true); await pollIncidents(); await pollStatus(); await pollReplay();
  if (!S.timer) S.timer = setInterval(tick, 1500);
}
document.querySelectorAll("#tabs button").forEach((b) => b.onclick = () => show(b.dataset.view));
$("keyBtn").onclick = askKey;
$("keyOk").onclick = () => signIn($("keyIn").value.trim());
$("keyIn").onkeydown = (e) => { if (e.key === "Enter") signIn($("keyIn").value.trim()); };
$("rStart").onclick = startReplay; $("rStop").onclick = stopReplay; $("fSend").onclick = sendVerdict;
$("fConf").oninput = () => { $("fConfV").textContent = (+$("fConf").value).toFixed(2); };
pollStatus();
let saved = ""; try { saved = sessionStorage.getItem("em-key") || ""; } catch (e) { /* none */ }
if (saved) signIn(saved); else askKey();
