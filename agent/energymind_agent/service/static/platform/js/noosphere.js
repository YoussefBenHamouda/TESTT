// The Noosphere: challenge goal 4. What this site shares with others, what never leaves it, and why; the case library
// working live on this site; peer sites drawn as the documented design (dashed, never animated as if live).

import { get } from "./api.js";
import { esc, causeName } from "./words.js";
import { marker } from "./goals.js";

const KIND_TITLE = { case_card: "Case cards", calibration: "Calibration insights", detector_bundle: "Detector updates" };

function drawing(d) {
  const peers = d.peers || [];
  const W = 760, H = 300, me = { x: 150, y: H / 2 };
  const at = peers.map((p, i) => ({ ...p, x: 600, y: 60 + i * ((H - 120) / Math.max(1, peers.length - 1)) }));
  const label = ["case cards", "calibration", "detector updates"];
  return `<svg class="noo" viewBox="0 0 ${W} ${H}" role="img" aria-label="This site and its peer sites, and what travels between them">
    ${at.map((p, i) => `<path class="link" d="M${me.x + 90} ${me.y} C ${me.x + 230} ${me.y}, ${p.x - 240} ${p.y}, ${p.x - 100} ${p.y}"/>
      <text class="link-label" x="${(me.x + p.x) / 2 + 10}" y="${(me.y + p.y) / 2 - 8 + (i - 1) * 6}" text-anchor="middle">${esc(label[i % 3])}</text>`).join("")}
    <g class="site live"><rect x="${me.x - 90}" y="${me.y - 44}" width="180" height="88" rx="2"/>
      <text x="${me.x}" y="${me.y - 14}" text-anchor="middle" class="name">This site</text>
      <text x="${me.x}" y="${me.y + 6}" text-anchor="middle">Feeder ${esc(d.site?.feeder || "")}, ${esc(d.site?.houses || "")} houses</text>
      <text x="${me.x}" y="${me.y + 26}" text-anchor="middle" class="state">live</text></g>
    ${at.map((p) => `<g class="site design"><rect x="${p.x - 100}" y="${p.y - 30}" width="200" height="60" rx="2"/>
      <text x="${p.x}" y="${p.y - 6}" text-anchor="middle" class="name">${esc(p.name)}</text>
      <text x="${p.x}" y="${p.y + 12}" text-anchor="middle">${esc(p.kind)}</text>
      <text x="${p.x + 96}" y="${p.y - 36}" text-anchor="end" class="state">design</text></g>`).join("")}
  </svg>`;
}

export async function render(node) {
  let d;
  try {
    d = await get("/v1/platform/noosphere");
  } catch (e) {
    node.innerHTML = `<h1>The Noosphere</h1><div class="sheet"><p>${esc(e.message)}</p></div>`;
    return;
  }
  const cards = d.cards || [], tries = (d.retrievals || []).slice().reverse();
  node.innerHTML = `
    <h1>The Noosphere ${marker(4)}</h1>
    <p class="standfirst">Sites learn from each other without sharing anyone's readings. This site runs live; the peer
      sites show how the same layer would connect a factory line, a microgrid and another neighbourhood.</p>

    <section class="sheet">${drawing(d)}</section>

    <div class="two">
      <section class="sheet">
        <h2>What travels between sites</h2>
        <dl class="kv noo-kv">${(d.shared || []).map((s) => `<dt>${esc(KIND_TITLE[s.kind] || s.kind)}</dt>
          <dd>${esc(s.what)}<span class="note">For example: ${esc(s.example)}.</span></dd>`).join("")}</dl>
      </section>
      <section class="sheet">
        <h2>What never leaves a site, and why</h2>
        <dl class="kv noo-kv">${(d.local || []).map((x) => `<dt>${esc(x.what)}</dt><dd>${esc(x.why)}</dd>`).join("")}</dl>
      </section>
    </div>

    <section class="sheet">
      <h2>How a lesson travels</h2>
      <ol class="protocol">${(d.protocol || []).map((p) => `<li><span class="proto-state" data-s="${esc(p.status)}">${esc(p.status)}</span>
        ${esc(p.text)}</li>`).join("")}</ol>
    </section>

    <div class="two">
      <section class="sheet">
        <h2>This site's case library, live</h2>
        ${d.library?.available === false ? `<p class="note">${esc(d.library.why || "")}</p>` : ""}
        <ul class="list">${cards.map((c) => `<li><b>${esc(causeName(c.verified_cause))}</b>, ${esc(c.status)}, scope ${esc(c.scope)}</li>`).join("")
          || "<li>No reviewed case yet. A case an operator reviews becomes a card here.</li>"}</ul>
      </section>
      <section class="sheet">
        <h2>The agent's recent searches of the library</h2>
        <ul class="list">${tries.map((x) => `<li>${esc(x.incident_id)}: ${esc(x.status)}</li>`).join("") || "<li>None yet.</li>"}</ul>
      </section>
    </div>`;
}
