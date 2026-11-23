// Results: the agent on the ML teammate's detector output, scored against their labels after the run.
// Every number comes from /v1/platform/results (results/agent/ml_impact_agent.json).

import { get } from "./api.js";
import { esc, pct } from "./words.js";

const n = (x) => (x == null ? "not measured" : esc(x));
const share = (x) => (x == null ? "not measured" : pct(x));
const day = (s) => { const d = new Date(String(s || "").slice(0, 10)); return isNaN(d) ? esc(s || "") : d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }); };

export async function render(node) {
  const r = await get("/v1/platform/results");
  if (!r.available) {
    node.innerHTML = `<h1>Results</h1><div class="sheet"><p>${esc(r.why)}</p></div>`;
    return;
  }
  const s = r.summary || {}, rule = s.phase1 || {}, all = s.agent || {}, done = s.agent_concluded_only || all;
  const fellBack = all.agent_unavailable ?? 0;
  const rows = [
    ["Wrong data repairs: a real event or a false alarm “repaired”", rule.wrong_repairs, all.wrong_repairs, done.wrong_repairs, "lower"],
    ["Correct automatic repairs of a true meter fault", rule.correct_repairs, all.correct_repairs, done.correct_repairs, ""],
    ["The true cause stays open", null, share(all.true_family_kept), share(done.true_family_kept), "share"],
    ["The true cause is backed by evidence", null, share(all.true_cause_supported), share(done.true_cause_supported), "share"],
    ["The true cause is wrongly ruled out", rule.true_cause_ruled_out, all.true_cause_ruled_out, done.true_cause_ruled_out, "lower"],
    ["A person decides on a real anomaly", share(rule.human_load_real), share(all.human_load_real), share(done.human_load_real), ""],
  ];
  const cell = (v, kind) => `<td class="num${kind === "lower" && v === 0 ? " good" : kind === "lower" && v > 0 ? " badn" : ""}">${v == null ? "not measured" : esc(v)}</td>`;
  const byType = Object.entries(all.by_truth || {}).sort((a, b) => b[1].n - a[1].n);
  node.innerHTML = `
    <h1>What the agent did on the detector's own data</h1>
    <p class="standfirst">The ML teammate's detector, run unchanged, scored ${day(r.from)} to ${day(r.to)} of the
      injected dataset. Each event went to the agent. The labels were opened only afterwards, to score it against
      the Phase 1 rule acting on the same verdicts.</p>

    <section class="sheet">
      <h2>The same events, two ways of acting</h2>
      <p>The agent concluded ${n(all.agent_concluded)} of ${n(all.events)} events by itself.
        ${fellBack ? `The other ${esc(fellBack)} fell back to flagging the readings and requesting an inspection,
        because the free model tier ran out of budget: they count in the middle column, never as the agent's conclusions.` : ""}
        The Phase 1 rule acted on every house verdict (${n(rule.events)}).</p>
      <table class="compare">
        <thead><tr><th scope="col">On real anomalies and false alarms</th><th scope="col">Phase 1 rule</th>
          <th scope="col">Agent, every event</th><th scope="col">Agent, where it concluded</th></tr></thead>
        <tbody>${rows.map(([label, a, b, c, kind]) => `<tr><th scope="row">${esc(label)}</th>
          ${cell(a, kind)}${cell(b, kind)}${cell(c, kind)}</tr>`).join("")}</tbody>
      </table>
    </section>

    <div class="two">
      <section class="sheet">
        <h2>By kind of anomaly</h2>
        <table class="compare"><thead><tr><th scope="col">Anomaly</th><th scope="col">Events</th>
          <th scope="col">Cause kept open</th><th scope="col">Backed by evidence</th></tr></thead>
          <tbody>${byType.map(([t, v]) => `<tr><th scope="row">${esc(t.replaceAll("_", " "))}</th><td class="num">${esc(v.n)}</td>
            <td class="num">${share(v.family_kept)}</td><td class="num">${share(v.cause_supported)}</td></tr>`).join("")}</tbody></table>
      </section>
      <section class="sheet">
        <h2>Time and cost</h2>
        <dl class="kv">
          <dt>Time to a proposal, median</dt><dd>${done.latency_p50_s != null ? `${esc(Math.round(done.latency_p50_s))} s` : "not measured"}</dd>
          <dt>Slowest 5%</dt><dd>${done.latency_p95_s != null ? `${esc(Math.round(done.latency_p95_s))} s` : "not measured"}</dd>
          <dt>Model calls per investigation</dt><dd>${n(all.llm_calls_p50)}</dd>
        </dl>
        <p class="note">On the free model tier, 8,000 tokens a minute pace the agent to about two turns a minute;
          a paid tier brings an investigation under the three minutes of the Phase 1 report.</p>
        <h2 style="margin-top:24px">What these numbers are not</h2>
        <p class="note">Faults injected into one simulated feeder, scored on a small sample. They show how the layer
          behaves on that data, not field performance.</p>
      </section>
    </div>`;
}
