"use strict";
const view = document.getElementById("view");
const banner = document.getElementById("banner");
let deck = null;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const html = (strings, ...vals) => strings.reduce((a, s, i) => a + s + (i < vals.length ? vals[i] : ""), "");

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
function fail(e) { view.insertAdjacentHTML("afterbegin", `<div class="card bad" role="alert">${esc(e.message)}</div>`); }

document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.tab)));
document.getElementById("theme").addEventListener("click", () => {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
});

async function show(tab) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  deck = await api("/api/deck");
  banner.hidden = deck.grounded;
  banner.textContent = deck.grounded ? "" : deck.label;
  ({ overview: showOverview, study: showStudy, quiz: showQuiz, stats: showStats })[tab]().catch(fail);
}

async function showOverview() {
  const o = deck.overview;
  const rows = o.core_ideas.map((i) => `<li><strong>${esc(i.name)}</strong>: ${esc(i.one_line)}</li>`).join("");
  const rel = o.relationships.map((r) => `<li>${esc(r.from)} <em>${esc(r.label)}</em> ${esc(r.to)}</li>`).join("");
  const units = deck.units.map((u) => `<div class="card unit ${u.unlocked ? "" : "locked"}"><strong>Unit ${u.unit}</strong>
    ${u.unlocked ? "" : "(locked)"} <span class="muted">mastery ${Math.round(u.mastery * 100)}%</span><br>${u.concepts.map(esc).join(" &rarr; ")}</div>`).join("");
  view.innerHTML = html`<div class="card"><h2>${esc(o.title)}: the big picture</h2>
    <p><strong>What it is.</strong> ${esc(o.what_it_is)}</p><p><strong>Why it matters.</strong> ${esc(o.why_it_matters)}</p>
    <h3>Core ideas</h3><ul>${rows}</ul>${rel ? `<h3>How they relate</h3><ul>${rel}</ul>` : ""}</div>
    <h3>Learning path (prerequisites first)</h3><div class="units">${units}</div>
    <details class="card"><summary>Concept diagram (Mermaid source)</summary><pre>${esc(deck.mermaid)}</pre>
    <p class="muted">Paste into any Mermaid renderer; this page loads no remote scripts.</p></details>
    <p><button class="primary" id="go">Start learning</button></p>`;
  document.getElementById("go").onclick = () => show("study");
}

async function showStudy() {
  if (deck.pending_intro) return showIntro(deck.pending_intro);
  try { const s = await api("/api/session/start", { mode: "study" }); if (!s.total) return emptyState(); } catch (e) { return fail(e); }
  nextCard("study");
}
function emptyState() {
  view.innerHTML = `<div class="card"><h2>Nothing to study right now</h2><p>Due tomorrow: ${deck.due.due_tomorrow}. New cards are capped daily and later units unlock when the earlier unit is mastered.</p></div>`;
}

async function showIntro(unit) {
  const data = await api(`/api/intro?unit=${unit}`);
  let i = 0;
  const step = async () => {
    if (i < data.pretests.length) {
      const p = data.pretests[i];
      view.innerHTML = html`<div class="card"><span class="tag hard">Pretest: expected to be hard</span>
        <p class="muted">You haven't learned this yet. A guess now primes you for the lesson.</p>
        <div class="prompt">${esc(p.text)}</div><textarea id="a" aria-label="Your guess"></textarea>
        <div class="row">${confidenceButtons()}</div></div>`;
      bindConfidence(async (conf) => {
        const r = await api("/api/pretest", { card_id: p.id, answer: document.getElementById("a").value, confidence: conf });
        view.innerHTML = html`<div class="card"><div class="answer"><strong>Answer:</strong> ${esc(r.answer)}<br><span class="muted">${esc(r.explanation)}</span></div>
          <button class="primary" id="n">Continue</button></div>`;
        document.getElementById("n").onclick = () => { i++; step(); };
      });
    } else lessons();
  };
  const lessons = () => {
    view.innerHTML = data.lessons.map((l) => {
      const w = l.worked_example && l.worked_example.problem
        ? `<h4>Worked example</h4><p>${esc(l.worked_example.problem)}</p><ol>${l.worked_example.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol><p><strong>Answer:</strong> ${esc(l.worked_example.answer)}</p>` : "";
      return html`<div class="card"><h2>${esc(l.name)}</h2><p>${esc(l.lesson)}</p>
        <p><strong>Example.</strong> ${esc(l.example)}</p><p><strong>Not this.</strong> ${esc(l.non_example)}</p>
        ${l.sketch ? `<p><strong>Sketch it.</strong> ${esc(l.sketch)}</p>` : ""}${w}</div>`;
    }).join("") + `<button class="primary" id="s">Start the cards</button>`;
    document.getElementById("s").onclick = async () => { await api("/api/intro/done", { unit }); show("study"); };
  };
  step();
}

function confidenceButtons() {
  return `<span class="muted">Confidence:</span>` + [["1", "Guessing"], ["2", "Unsure"], ["3", "Sure"]]
    .map(([v, t]) => `<button data-conf="${v}">${v} &middot; ${t}</button>`).join("");
}
function bindConfidence(fn) {
  view.querySelectorAll("[data-conf]").forEach((b) => b.addEventListener("click", () => fn(Number(b.dataset.conf)).catch(fail)));
}

async function nextCard(mode) {
  const r = await api("/api/session/next");
  if (r.done) return summary(r.summary);
  const c = r.card, started = Date.now();
  const opts = c.options.length ? `<ul class="opts">${c.options.map((o) => `<li>${esc(o)}</li>`).join("")}</ul>` : "";
  view.innerHTML = html`<div class="progress"><div style="width:${Math.min(100, 100 / (r.remaining + 1))}%"></div></div>
    <div class="card"><span class="tag">${esc(c.label)}</span><div class="prompt">${esc(c.text)}</div>${opts}
    <textarea id="a" aria-label="Your answer" placeholder="Type your answer, or a best guess. The answer stays hidden until you commit."></textarea>
    <div class="row">${confidenceButtons()}</div><p class="muted" id="hint">Answer, then rate your confidence to reveal.</p></div>`;
  bindConfidence(async (conf) => {
    const answer = document.getElementById("a").value.trim();
    if (!answer) { document.getElementById("hint").textContent = "Commit to a guess first; type something."; return; }
    reveal(c, answer, conf, started, mode);
  });
}

async function reveal(c, answer, conf, started, mode) {
  const r = await api("/api/session/reveal", { card_id: c.id, answer, confidence: conf });
  const kp = r.key_points.length ? `<p><strong>Check yourself:</strong></p><ul>${r.key_points.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>` : "";
  view.innerHTML = html`<div class="card"><span class="tag">${esc(c.label)}</span><div class="prompt">${esc(c.text)}</div>
    <p class="muted">Your answer: ${esc(answer)}</p>
    <div class="answer"><strong>Answer:</strong> ${esc(r.answer)}${r.explanation ? `<br>${esc(r.explanation)}` : ""}
    ${r.excerpt ? `<br><span class="muted">Source: &ldquo;${esc(r.excerpt)}&rdquo;</span>` : ""}</div>${kp}
    <p>How did you do?</p><div class="row">${r.grades.map((g) => `<button data-g="${g.grade}">${esc(g.name)} ${esc(g.interval)}</button>`).join("")}</div></div>`;
  view.querySelectorAll("[data-g]").forEach((b) => b.addEventListener("click", async () => {
    const out = await api("/api/session/answer", { card_id: c.id, grade: Number(b.dataset.g), duration_ms: Date.now() - started });
    const notes = [];
    if (out.misconception) notes.push(`Likely misconception: ${esc(out.misconception)}`);
    if (out.high_confidence_error) notes.push("You were sure but wrong. These are the most valuable errors to fix; this card will return soon.");
    if (out.new_leech) return leechPrompt(c, notes, mode);
    if (!notes.length) return nextCard(mode);
    view.innerHTML = `<div class="card">${notes.map((n) => `<p>${n}</p>`).join("")}<button class="primary" id="n">Next</button></div>`;
    document.getElementById("n").onclick = () => nextCard(mode);
  }));
}

function leechPrompt(c, notes, mode) {
  view.innerHTML = html`<div class="card"><p>${notes.join("</p><p>")}</p><h3>This card is a leech</h3>
    <p>You keep missing it. Ask the model to simplify it?</p>
    <div class="row"><button id="split">Split into simpler cards</button><button id="mnem">Add a mnemonic</button><button id="keep">Keep as is</button></div><p id="msg" class="muted"></p></div>`;
  const go = (m) => async () => {
    document.getElementById("msg").textContent = "Working...";
    try { const r = await api("/api/leech", { card_id: c.id, mode: m }); document.getElementById("msg").textContent = `Replaced with ${r.replacements} new card(s).`; setTimeout(() => nextCard(mode), 900); }
    catch (e) { document.getElementById("msg").textContent = e.message; }
  };
  document.getElementById("split").onclick = go("split");
  document.getElementById("mnem").onclick = go("mnemonic");
  document.getElementById("keep").onclick = () => nextCard(mode);
}

function summary(s) {
  const weak = s.weak_concepts.map(([n, r]) => `<li>${esc(n)} (${Math.round(r * 100)}% missed)</li>`).join("");
  view.innerHTML = html`<div class="card"><h2>${s.mode === "quiz" ? "Quiz" : "Session"} summary</h2>
    ${s.answered ? `<p>Answered ${s.answered}. Score ${Math.round(s.score * 100)}%. High-confidence errors: ${s.high_confidence_errors}.</p>` : "<p>No cards answered.</p>"}
    ${weak ? `<h3>Weak concepts</h3><ul>${weak}</ul>` : ""}
    <p class="muted">Due now: ${s.due.due_now} &middot; later today: ${Math.max(s.due.due_today - s.due.due_now, 0)} &middot; tomorrow: ${s.due.due_tomorrow}</p>
    <button class="primary" id="d">Done</button></div>`;
  document.getElementById("d").onclick = () => show("overview");
}

async function showQuiz() {
  view.innerHTML = `<div class="card"><h2>Quiz</h2><p>An interleaved quiz over cards you have already met. Quiz answers are logged but do not change your review schedule.</p>
    <div class="row"><label>Questions <input id="n" type="number" min="3" max="50" value="15"></label><button class="primary" id="go">Start quiz</button></div></div>`;
  document.getElementById("go").onclick = async () => {
    try { await api("/api/session/start", { mode: "quiz", cumulative: true, count: Number(document.getElementById("n").value) }); nextCard("quiz"); } catch (e) { fail(e); }
  };
}

async function showStats() {
  const s = await api("/api/stats");
  const pct = (x) => (x == null ? "n/a" : `${Math.round(x * 100)}%`);
  const rows = s.concepts.map((c) => `<tr><td>${esc(c.name)}</td><td>${c.mastered}/${c.cards}</td><td>${pct(c.retention)}</td><td>${c.lapses}</td></tr>`).join("");
  view.innerHTML = html`<div class="card"><h2>Stats</h2>
    <p>Estimated retention now: <strong>${pct(s.estimated_retention)}</strong> (target ${pct(s.target_retention)}). Reviews: ${s.reviews}. Accuracy: ${pct(s.accuracy)}.</p>
    <p>Due now ${s.due.due_now} &middot; today ${s.due.due_today} &middot; tomorrow ${s.due.due_tomorrow} &middot; new ${s.due.new} &middot; leeches ${s.leeches}</p>
    <table><thead><tr><th>Concept</th><th>Mastered</th><th>Retention</th><th>Lapses</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

show("overview").catch(fail);
