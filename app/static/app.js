// TTS Box front end: four views (#preparer, #ecouter, #departager, #bilan) over the JSON API.
// Everything that comes from the server goes through esc() before it joins markup.

const $ = id => document.getElementById(id);
const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ENTITIES[c]);
const say = message => { $("say").textContent = message; };
const plural = (n, one, many = one + "s") => `${n} ${n > 1 ? many : one}`;

const store = {
  get(key, fallback) {
    try { return JSON.parse(localStorage.getItem("tts_box_" + key)) ?? fallback; } catch { return fallback; }
  },
  set(key, value) { try { localStorage.setItem("tts_box_" + key, JSON.stringify(value)); } catch { /* private mode */ } },
};

async function api(path, method = "GET", body) {
  const r = await fetch("/api/" + path, {
    method,
    headers: body && { "content-type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.status === 204 ? null : r.json();
}

/** Replace an element's content without losing keyboard focus (matched on data-k). */
function render(el, html) {
  const key = el.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  el.innerHTML = html;
  if (key) el.querySelector(`[data-k="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
}

/* ── Money ─────────────────────────────────────────────────────────────── */

const CHARS_PER_HOUR = 54000;      // about 15 characters per second of speech
const CONFIRM_ABOVE_USD = 0.5;     // a dearer generation asks for a second click
const usd = v => v == null ? "prix inconnu" : v === 0 ? "gratuit"
  : v < 0.01 ? "moins de 0,01 $" : v.toFixed(2).replace(".", ",") + " $";
const perHour = x => x.usd_per_1k == null ? null : x.usd_per_1k * CHARS_PER_HOUR / 1000;
const hourText = x => usd(perHour(x)) + (perHour(x) ? " par heure d'audio" : "");

/* ── State ─────────────────────────────────────────────────────────────── */

let catalog = { models: [], languages: [], providers: [], sample: "" };
let sessions = [];                 // newest first
let current = null;                // the comparison shown in Écouter / Départager / Bilan
let selected = new Set(store.get("selection", null) ?? store.get("favorites", []));
let view = "preparer";

const voiceName = name => name === "Default" ? "par défaut" : name;
const token = (m, v) => `${m.provider}|${m.model}|${v.id}`;
const clipToken = c => `${c.provider}|${c.model}|${c.voice}`;
const done = (s = current) => s ? s.clips.filter(c => c.status === "done") : [];
const clipOf = id => current.clips.find(c => c.id === id);

/* ── Préparer ──────────────────────────────────────────────────────────── */

const languageNames = new Intl.DisplayNames(["fr"], { type: "language" });
const languageName = code => {
  try { const n = languageNames.of(code); return n[0].toUpperCase() + n.slice(1); } catch { return code; }
};
const FRENCH_TEXTS = {
  "Chiffres et dates": "Le 3 mars 2027 à 14 h 05, la facture n° 2 418 s'élevait à 1 299,90 €, soit 12,5 % de plus qu'en 2026.",
  "Émotion": "Tu es venu ! Je n'y croyais plus... Attends, ne dis rien. Laisse-moi juste te regarder une seconde.",
  "Noms difficiles": "Mme Guilhem-Ducléon a quitté Ploudalmézeau pour Auxerre, avec son ami Krzysztof et un exemplaire du Wall Street Journal.",
};
let samples = {};
const opened = new Set();          // models whose voice list is unfolded
const SHOWN_VOICES = 60;

async function loadCatalog(refresh = false) {
  const lang = $("lang").value || store.get("language", null) || navigator.language.slice(0, 2);
  $("empty").textContent = "Lecture des modèles et des prix…";
  $("refresh").disabled = true;
  try {
    catalog = await api(`catalog?language=${encodeURIComponent(lang)}&refresh=${refresh}`);
  } catch {
    $("empty").textContent = "TTS Box ne répond pas. Vérifie que l'application est lancée, puis recharge la page.";
    return;
  } finally {
    $("refresh").disabled = false;
  }
  const byName = catalog.languages.map(c => [languageName(c), c]).sort((a, b) => a[0].localeCompare(b[0], "fr"));
  $("lang").innerHTML = byName.map(([n, c]) => `<option value="${esc(c)}">${esc(n)}</option>`).join("");
  $("lang").value = catalog.languages.includes(lang) ? lang : "en";

  const untouched = !$("text").value.trim() || Object.values(samples).includes($("text").value);
  samples = { "Phrase neutre": catalog.sample, ...(lang === "fr" ? FRENCH_TEXTS : {}) };
  if (untouched) $("text").value = catalog.sample;
  $("samples").innerHTML = Object.keys(samples).map(k => `<button class="b" data-sample="${k}">${k}</button>`).join("");
  drawProviders();
  drawCatalog();
  drawCost();
}

function explain(error) {
  const code = +(/HTTP (\d+)/.exec(error || "")?.[1] || 0);
  if (error === "interrupted") return "Génération interrompue : l'application s'est arrêtée avant la réponse.";
  if (code === 401 || code === 403) return "Clé refusée par le fournisseur.";
  if (code === 402) return "Crédit épuisé chez le fournisseur.";
  if (code === 404) return "Ce modèle ou cette voix n'existe plus chez le fournisseur.";
  if (code === 429) return "Trop de demandes en même temps, ou quota atteint. Réessaie dans une minute.";
  if (code >= 500) return "Panne chez le fournisseur. Réessaie plus tard.";
  if (code) return "Le fournisseur a refusé la demande.";
  if (/Timeout/i.test(error || "")) return "Le fournisseur n'a pas répondu à temps.";
  return "Connexion impossible au fournisseur.";
}

function drawProviders() {
  const broken = catalog.providers.filter(p => p.configured && p.error);
  const missing = catalog.providers.filter(p => !p.configured);
  $("providers").innerHTML =
    (broken.length ? `<div class="warn"><b>${plural(broken.length, "fournisseur absent", "fournisseurs absents")} de la liste</b><ul>${broken.map(p =>
      `<li><b>${esc(p.name)}</b> : ${explain(p.error)} Clé à vérifier dans .env : ${esc(p.key)}.</li>`).join("")}</ul></div>` : "") +
    (missing.length ? `<p class="soft" style="margin-top:8px">Sans clé dans .env : ${missing.map(p => esc(p.name)).join(", ")}.</p>` : "");
}

const genderOk = v => !$("gender").value || v.gender === $("gender").value;
const voicesOf = m => m.voices.filter(genderOk);
const defaultVoice = m => { const l = voicesOf(m); return l.find(v => v.native) || l[0]; };
const chosenOf = m => m.voices.filter(v => selected.has(token(m, v)));
const activeTokens = () => catalog.models.flatMap(m => chosenOf(m).map(v => token(m, v)));
const keyOf = m => `${m.provider}|${m.model}`;

const DAY = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeZone: "UTC" });
const dated = m => !m.date ? "date inconnue"
  : (m.date.kind === "released" ? "sorti le " : "ajouté sur OpenRouter le ") + DAY.format(new Date(m.date.day)).replace(/^1 /, "1er ");

function drawCatalog() {
  const q = $("search").value.trim().toLowerCase();
  const only = $("only").getAttribute("aria-pressed") === "true";
  const has = text => text.toLowerCase().includes(q);
  const rows = [];
  for (const m of catalog.models) {
    const modelHit = has(m.name + " " + m.editor + " " + m.model);
    let voices = voicesOf(m);
    if (q && !modelHit) voices = voices.filter(v => has(v.name));
    if (only) voices = voices.filter(v => selected.has(token(m, v)));
    if (voices.length) rows.push({ m, voices, open: opened.has(keyOf(m)) || (q && !modelHit) });
  }
  const by = {
    date: (a, b) => (b.date?.day || "").localeCompare(a.date?.day || ""),
    price: (a, b) => (a.usd_per_1k ?? 1e9) - (b.usd_per_1k ?? 1e9),
    editor: () => 0,
  }[$("order").value];
  rows.sort((a, b) => by(a.m, b.m)
    || a.m.editor.localeCompare(b.m.editor) || a.m.name.localeCompare(b.m.name));

  render($("catalog"), rows.map(({ m, voices, open }) => {
    const chosen = chosenOf(m), k = esc(keyOf(m)), first = chosen[0] || defaultVoice(m) || voices[0];
    const names = chosen.length > 1 ? plural(chosen.length, "voix choisie", "voix choisies") : "voix " + esc(voiceName(first.name));
    const via = m.provider === "openrouter" ? "" : ", accès direct";
    return `<li class="${chosen.length ? "on" : ""}"><div class="mod">
      <label><input type="checkbox" data-k="m${k}" data-model="${k}" ${chosen.length ? "checked" : ""}><span><b>${esc(m.name)}</b><small>${esc(m.editor)}${via}, ${names}</small><small>${dated(m)}</small></span></label>
      <span class="num">${usd(perHour(m))}${perHour(m) ? "<br><small> par heure</small>" : ""}</span>
      ${m.voices.length > 1 ? `<button class="b" data-k="o${k}" data-open="${k}" aria-expanded="${!!open}">${m.voices.length} voix</button>` : "<span></span>"}
    </div>${open ? `<div class="vs"><ul>${voices.slice(0, SHOWN_VOICES).map(v => {
      const t = esc(token(m, v)), g = { female: ", femme", male: ", homme" }[v.gender] || "";
      return `<li><label><input type="checkbox" data-k="v${t}" data-voice="${t}" ${selected.has(token(m, v)) ? "checked" : ""}><span>${esc(v.name)}<small>${g}</small></span></label></li>`;
    }).join("")}</ul>${voices.length > SHOWN_VOICES ? `<p class="soft">${voices.length - SHOWN_VOICES} autres voix : cherche un nom pour les trouver.</p>` : ""}</div>` : ""}</li>`;
  }).join(""));
  $("empty").textContent = rows.length ? "" : !catalog.models.length ? "Aucun modèle disponible. Ajoute au moins une clé dans le fichier .env, puis relance l'application."
    : only && !q ? "Aucune voix choisie." : "Aucune voix ne correspond à cette recherche.";
}

let confirming = false;
function drawCost() {
  const n = $("text").value.length;
  const picked = catalog.models.flatMap(m => chosenOf(m).map(() => m));
  const unknown = picked.filter(m => m.usd_per_1k == null).length;
  const total = picked.reduce((s, m) => s + (m.usd_per_1k || 0) * n / 1000, 0);
  $("chars").textContent = `${plural(n, "caractère")}, environ ${plural(Math.max(1, Math.round(n / 15)), "seconde")} de parole`;
  $("chosen").textContent = picked.length > 1 ? `${picked.length} voix choisies` : `${picked.length} voix choisie`;
  $("cost").textContent = !picked.length ? "Coche au moins une voix."
    : `Coût estimé ${usd(total)}` + (unknown ? `, plus ${unknown} au prix inconnu` : "");
  const blocked = !picked.length || !$("text").value.trim();
  $("generate").disabled = blocked;
  $("generate").textContent = blocked ? "Générer" : confirming ? `Confirmer pour ${usd(total)}` : `Générer ${picked.length} voix`;
  return total;
}
function selectionChanged() {
  confirming = false;
  store.set("selection", [...selected]);
  drawCatalog();
  drawCost();
}

function bestTokens(list) {
  const sums = {};
  for (const s of list) for (const c of done(s)) {
    if (s.ratings[c.id] && c.voice != null) (sums[clipToken(c)] ??= []).push(s.ratings[c.id]);
  }
  return Object.keys(sums).filter(t => sums[t].reduce((a, b) => a + b) / sums[t].length >= 4);
}
const PICKS = {
  "Une voix par modèle": () => catalog.models.filter(defaultVoice).map(m => token(m, defaultVoice(m))),
  "Les 8 moins chères": () => catalog.models.filter(m => m.usd_per_1k != null && defaultVoice(m))
    .sort((a, b) => a.usd_per_1k - b.usd_per_1k).slice(0, 8).map(m => token(m, defaultVoice(m))),
  "Mes mieux notées": () => bestTokens(sessions),
  "Tout décocher": () => [],
};
$("picks").innerHTML = Object.keys(PICKS).map(k => `<button class="b" data-pick="${k}">${k}</button>`).join("");
$("picks").addEventListener("click", e => {
  const name = e.target.dataset.pick;
  if (!name) return;
  const tokens = PICKS[name]();
  if (!tokens.length && name === "Mes mieux notées") {
    e.target.textContent = "Aucune note de 4 ou 5";
    say("Aucune voix notée 4 ou 5 pour l'instant.");
    setTimeout(() => { e.target.textContent = name; }, 2000);
    return;
  }
  selected = new Set(tokens);
  selectionChanged();
});
$("catalog").addEventListener("change", e => {
  const { model, voice } = e.target.dataset;
  if (model) {
    const m = catalog.models.find(x => keyOf(x) === model);
    if (e.target.checked) selected.add(token(m, defaultVoice(m) || m.voices[0]));
    else chosenOf(m).forEach(v => selected.delete(token(m, v)));
  } else if (voice !== undefined) {
    e.target.checked ? selected.add(voice) : selected.delete(voice);
  }
  selectionChanged();
});
$("catalog").addEventListener("click", e => {
  const k = e.target.dataset.open;
  if (!k) return;
  opened.has(k) ? opened.delete(k) : opened.add(k);
  drawCatalog();
});
$("samples").addEventListener("click", e => {
  const k = e.target.dataset.sample;
  if (k) { $("text").value = samples[k]; confirming = false; drawCost(); }
});
$("search").addEventListener("input", drawCatalog);
$("gender").addEventListener("change", drawCatalog);
$("order").value = store.get("order", "date");
if (!$("order").value) $("order").value = "date";
$("order").addEventListener("change", () => { store.set("order", $("order").value); drawCatalog(); });
$("only").addEventListener("click", () => { toggle($("only")); drawCatalog(); });
$("refresh").addEventListener("click", () => loadCatalog(true));
$("lang").addEventListener("change", () => { store.set("language", $("lang").value); loadCatalog(); });
$("text").addEventListener("input", () => { confirming = false; drawCost(); });
$("text").addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); $("generate").click(); }
});

$("generate").addEventListener("click", async () => {
  if (drawCost() > CONFIRM_ABOVE_USD && !confirming) { confirming = true; drawCost(); return; }
  confirming = false;
  $("generate").disabled = true;
  try {
    const s = await api("sessions", "POST", { text: $("text").value, language: $("lang").value, selected: activeTokens() });
    sessions.unshift(s);
    openSession(s);
    poll(s.id);
    location.hash = "ecouter";
  } catch (e) {
    $("cost").textContent = `La génération n'a pas pu démarrer (${e.message}).`;
  } finally {
    $("generate").disabled = false;
  }
});

function drawHistory(all = false) {
  const list = all ? sessions : sessions.slice(0, 4);
  $("history").innerHTML = !sessions.length ? "" : `<h2 style="margin:14px 0 10px">Mes comparaisons</h2><div class="hist">${list.map(s => {
    const when = new Date(s.date).toLocaleString("fr-FR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    const rated = done(s).filter(c => s.ratings[c.id]).length;
    return `<button class="b" data-session="${esc(s.id)}">${when}, ${done(s).length} voix${rated ? `, ${plural(rated, "notée")}` : ""}<span class="soft">${esc(s.text)}</span></button>`;
  }).join("")}${sessions.length > list.length ? `<button class="b" data-more>Voir les ${sessions.length} comparaisons</button>` : ""}</div>`;
}
$("history").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b) return;
  if ("more" in b.dataset) return drawHistory(true);
  openSession(sessions.find(s => s.id === b.dataset.session));
  location.hash = "ecouter";
});

/* ── Sound ─────────────────────────────────────────────────────────────── */

// Each clip is fetched once, then analysed here: waveform, duration and loudness, so voices
// can be compared at the same volume without touching the files.
const BARS = 72, TARGET_DB = -23;
const sounds = new Map();          // "session/clip" → Promise<{url, bars, gain}>
const ready = new Map();           // same key → resolved value

function analyse(buffer) {
  const data = buffer.getChannelData(0);
  const step = Math.max(1, Math.floor(data.length / BARS)), bars = [];
  for (let i = 0; i < BARS; i++) {
    let sum = 0;
    for (let j = i * step; j < (i + 1) * step && j < data.length; j++) sum += data[j] * data[j];
    bars.push(Math.sqrt(sum / step));
  }
  let peak = 0;
  for (const x of data) { const a = Math.abs(x); if (a > peak) peak = a; }
  // Loudness over the spoken parts only: 50 ms blocks within 25 dB of the loudest one.
  const size = Math.floor(buffer.sampleRate / 20), blocks = [];
  for (let i = 0; i + size <= data.length; i += size) {
    let sum = 0;
    for (let j = i; j < i + size; j++) sum += data[j] * data[j];
    blocks.push(sum / size);
  }
  const top = Math.max(1e-9, ...blocks), speech = blocks.filter(b => b > top / 316);
  const db = 10 * Math.log10(Math.max(1e-9, speech.reduce((a, b) => a + b, 0) / (speech.length || 1)));
  const max = Math.max(1e-9, ...bars);
  return {
    bars: bars.map(b => Math.round((b / max) ** 0.7 * 100)),
    gain: Math.min(10 ** ((TARGET_DB - db) / 20), 0.98 / Math.max(peak, 1e-3)),
  };
}
function sound(session, clip) {
  const key = `${session.id}/${clip.id}`;
  if (!sounds.has(key)) {
    sounds.set(key, (async () => {
      const r = await fetch(`/audio/${key}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const blob = await r.blob();
      let facts = { bars: Array(BARS).fill(30), gain: 1 };
      try { facts = analyse(await new OfflineAudioContext(1, 1, 24000).decodeAudioData(await blob.arrayBuffer())); } catch { /* playable but not decodable */ }
      const value = { url: URL.createObjectURL(blob), ...facts };
      ready.set(key, value);
      return value;
    })());
    sounds.get(key).catch(() => sounds.delete(key));
  }
  return sounds.get(key);
}
const soundOf = clip => ready.get(`${current.id}/${clip.id}`);
async function analyseAll(session) {
  const todo = done(session).filter(c => !ready.has(`${session.id}/${c.id}`));
  await Promise.all([0, 1, 2, 3].map(async () => {
    for (let c; (c = todo.shift()) && current === session;) {
      await sound(session, c).catch(() => {});
      if (current === session && view === "ecouter") drawClips();
    }
  }));
}

const player = new Audio();
let context, gain, playing = null, wanted = 0;
const options = { level: true, same: false, chain: true, ...store.get("options", {}) };

function applyGain() {
  const s = playing && current && ready.get(`${current.id}/${playing}`);
  if (gain) gain.gain.value = options.level && s ? s.gain : 1;
}
async function play(id, from = 0) {
  if (!context) {
    context = new AudioContext();
    gain = context.createGain();
    context.createMediaElementSource(player).connect(gain).connect(context.destination);
  }
  context.resume();
  const request = ++wanted;        // a later click wins over a slow download
  if (playing !== id) {
    player.pause();
    let s;
    try { s = await sound(current, clipOf(id)); } catch { say("Cet audio est introuvable."); return; }
    if (request !== wanted) return;
    playing = id;
    player.src = s.url;
    if (from) player.addEventListener("loadedmetadata", () => { player.currentTime = from * player.duration; }, { once: true });
  } else if (from) {
    player.currentTime = from * player.duration;
  }
  applyGain();
  player.play().catch(() => {});
}
const progress = () => playing && player.duration ? player.currentTime / player.duration : 0;
const playPause = id => playing === id && !player.paused ? player.pause() : play(id);
function stop() { wanted++; player.pause(); playing = null; drawPlayState(); }
player.addEventListener("play", drawPlayState);
player.addEventListener("pause", drawPlayState);
player.addEventListener("ended", () => { if (view === "ecouter" && options.chain) step(1, true); });

function drawPlayState() {
  const on = !player.paused;
  $("play").textContent = on && playing === shown ? "Pause" : "Écouter";
  document.querySelectorAll("[data-duel]").forEach(b => {
    const mine = on && playing === b.dataset.duel;
    b.textContent = mine ? "Pause" : `Écouter ${b.dataset.letter}`;
    b.closest(".side2").classList.toggle("on", mine);
  });
}
const bars = heights => `<svg viewBox="0 0 ${heights.length * 4} 100" preserveAspectRatio="none" aria-hidden="true">${heights.map((h, i) =>
  `<rect x="${i * 4}" y="${50 - Math.max(h, 4) / 2}" width="2.6" height="${Math.max(h, 4)}"/>`).join("")}</svg>`;
async function drawWave(el, id, label) {
  el.dataset.clip = id;
  const put = heights => {
    render(el, bars(heights) + bars(heights) + `<input type="range" min="0" max="100" value="0" data-k="seek" aria-label="Position dans ${esc(label)}">`);
    el.lastChild.addEventListener("input", e => play(id, Math.max(0.001, e.target.value / 100)));
  };
  const known = soundOf(clipOf(id));
  put(known ? known.bars : Array(BARS).fill(12));
  if (!known) {
    const s = await sound(current, clipOf(id)).catch(() => null);
    if (s && el.dataset.clip === id) put(s.bars);
  }
}
(function paint() {
  document.querySelectorAll(".wave").forEach(w => {
    const range = w.querySelector("input");
    if (!range) return;
    const p = w.dataset.clip === playing ? progress() : 0;
    w.children[1].style.clipPath = `inset(0 ${100 - p * 100}% 0 0)`;
    if (document.activeElement !== range || !player.paused) range.value = p * 100;
  });
  requestAnimationFrame(paint);
})();

/* ── Écouter ───────────────────────────────────────────────────────────── */

let shown = null;                  // clip in the player
let order = [];                    // clips as listed
let blind = false, shuffled = [];

function openSession(s) {
  stop();
  current = s;
  shown = null;
  store.set("session", s.id);
  setBlind(false);
  analyseAll(s);
}
function setBlind(on) {
  blind = on;
  $("blind").setAttribute("aria-pressed", on);
  if (on) {
    shuffled = done().map(c => c.id);
    for (let i = shuffled.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
    }
  }
}
const title = c => blind ? `Voix ${shuffled.indexOf(c.id) + 1}` : c.name;
const who = c => `${c.editor}, voix ${voiceName(c.label)}`;

async function poll(id) {
  while (true) {
    await new Promise(r => setTimeout(r, 700));
    let fresh;
    try { fresh = await api("sessions/" + id); } catch { continue; }
    const known = sessions.find(s => s.id === id);
    known.clips = fresh.clips;     // ratings stay local: they may be newer here
    const waiting = known.clips.some(c => c.status === "pending");
    if (current === known) {
      if (blind) done().forEach(c => { if (!shuffled.includes(c.id)) shuffled.push(c.id); });
      analyseAll(known);
      if (view === "ecouter") drawListen();
    }
    if (!waiting) {
      const failed = known.clips.filter(c => c.status === "error").length;
      say(`${done(known).length} voix prêtes` + (failed ? `, ${failed} en échec` : ""));
      return;
    }
  }
}

function drawListen() {
  $("no-session").hidden = !!current;
  $("listen").hidden = !current;
  if (!current) return;
  if (!shown || clipOf(shown)?.status !== "done") shown = (blind ? shuffled[0] : done()[0]?.id) ?? null;
  drawClips();
  drawDeck();
}
function drawClips() {
  const r = id => current.ratings[id] || 0, sort = $("sort").value;
  let list = done();
  if (blind) list.sort((a, b) => shuffled.indexOf(a.id) - shuffled.indexOf(b.id));
  if (sort === "rate") list.sort((a, b) => r(b.id) - r(a.id));
  if (sort === "todo") list.sort((a, b) => !!r(a.id) - !!r(b.id));
  if (!blind && sort === "price") list.sort((a, b) => (a.usd_per_1k ?? 1e9) - (b.usd_per_1k ?? 1e9));
  if (!blind && sort === "speed") list.sort((a, b) => (a.latency_ms ?? 1e9) - (b.latency_ms ?? 1e9));
  order = list.map(c => c.id);

  const waiting = current.clips.filter(c => c.status === "pending"), failed = current.clips.filter(c => c.status === "error");
  $("about").textContent = `« ${current.text.length > 160 ? current.text.slice(0, 160) + "…" : current.text} »`;
  const rated = list.filter(c => r(c.id)).length;
  $("tally").textContent = `${rated} notée${rated > 1 ? "s" : ""} sur ${list.length}` + (waiting.length ? `, ${waiting.length} en cours` : "");
  render($("clips"), list.map(c => `<li><button class="li" data-k="${c.id}" data-clip="${c.id}" ${c.id === shown ? 'aria-current="true"' : ""}>
      <span><b>${esc(title(c))}</b><small>${blind ? "Identité cachée" : esc(who(c))}</small></span>
      ${bars((soundOf(c)?.bars || Array(BARS).fill(12)).filter((_, i) => i % 3 === 0))}
      <span class="g">${r(c.id) ? `${r(c.id)}/5` : '<span class="sr">pas encore notée</span>'}</span></button></li>`).join("")
    + waiting.map(c => `<li class="li wait" style="cursor:default"><span><b>${blind ? "Voix en préparation" : esc(c.name)}</b><small>Génération en cours</small></span></li>`).join(""));
  render($("failed"), failed.length ? `<h2>${plural(failed.length, "voix en échec", "voix en échec")}</h2><ul class="list">${failed.map(c => `<li><b>${esc(c.name)}</b> <span class="soft">${esc(who(c))}</span><br>${explain(c.error)}
      ${c.error && c.error !== "interrupted" ? `<details data-k="d${c.id}"><summary>Message d'origine</summary>${esc(c.error)}</details>` : ""}
      <div class="row"><button class="b" data-k="r${c.id}" data-retry="${c.id}">Réessayer</button></div></li>`).join("")}</ul>` : "");
}
const NOTES = ["Mauvaise", "Faible", "Correcte", "Bonne", "Parfaite"];
function drawDeck() {
  const c = shown && clipOf(shown);
  for (const b of ["prev", "next", "play"]) $(b).disabled = !c;
  $("download").hidden = !c || blind;
  $("rate").hidden = !c;
  if (!c) {
    const waiting = current.clips.some(x => x.status === "pending");
    $("name").textContent = waiting ? "Les premières voix arrivent" : "Aucune voix n'a pu être générée";
    $("meta").textContent = waiting ? "" : "La raison de chaque échec est dans la liste.";
    $("position").textContent = "";
    $("wave").innerHTML = "";
    delete $("wave").dataset.clip;
    return;
  }
  $("name").textContent = title(c);
  $("meta").textContent = blind ? "Le nom, l'éditeur et le prix restent cachés."
    : [who(c), hourText(c), c.latency_ms && `prête en ${(c.latency_ms / 1000).toFixed(1).replace(".", ",")} s`].filter(Boolean).join(", ");
  $("position").textContent = `${order.indexOf(c.id) + 1} sur ${order.length}`;
  $("download").href = `/audio/${current.id}/${c.id}`;
  $("download").download = c.file || "";
  if ($("wave").dataset.clip !== c.id || !$("wave").children.length) drawWave($("wave"), c.id, title(c));
  render($("rate"), NOTES.map((t, i) => `<button class="b" data-k="n${i + 1}" data-rate="${i + 1}" aria-pressed="${current.ratings[c.id] === i + 1}">${i + 1}<small>${t}</small></button>`).join(""));
  drawPlayState();
}
function pick(id, start) {
  const from = options.same && !player.paused ? progress() : 0;
  shown = id;
  start ? play(id, from) : stop();
  drawClips();
  drawDeck();
  document.querySelector(`[data-clip="${id}"].li`)?.scrollIntoView({ block: "nearest" });
}
function step(delta, start) {
  const next = order[order.indexOf(shown) + delta];
  if (next) pick(next, start);
}

// Ratings and duels are saved with the comparison, on disk.
let saving = Promise.resolve();
function saveOpinion(s = current) {
  const body = { ratings: s.ratings, duels: s.duels };
  const snapshot = JSON.parse(JSON.stringify(body));
  saving = saving.then(() => api(`sessions/${s.id}/opinion`, "PUT", snapshot))
    .catch(() => say("Attention : ta note n'a pas pu être enregistrée."));
}
function rate(n) {
  if (!shown) return;
  const same = current.ratings[shown] === n;
  if (same) delete current.ratings[shown]; else current.ratings[shown] = n;
  saveOpinion();
  say(same ? "Note retirée" : `${title(clipOf(shown))} : ${n} sur 5`);
  drawClips();
  drawDeck();
}

function toggle(button) {
  const on = button.getAttribute("aria-pressed") !== "true";
  button.setAttribute("aria-pressed", on);
  return on;
}
for (const name of ["level", "same", "chain"]) {
  $(name).setAttribute("aria-pressed", options[name]);
  $(name).addEventListener("click", () => { options[name] = toggle($(name)); store.set("options", options); applyGain(); });
}
$("blind").addEventListener("click", () => { stop(); setBlind(!blind); shown = null; $("wave").innerHTML = ""; drawListen(); });
$("play").addEventListener("click", () => shown && playPause(shown));
$("prev").addEventListener("click", () => step(-1, true));
$("next").addEventListener("click", () => step(1, true));
$("sort").addEventListener("change", drawListen);
$("rate").addEventListener("click", e => { const b = e.target.closest("[data-rate]"); if (b) rate(+b.dataset.rate); });
$("clips").addEventListener("click", e => { const b = e.target.closest("[data-clip]"); if (b) pick(b.dataset.clip, true); });
$("failed").addEventListener("click", async e => {
  const id = e.target.dataset.retry, s = current;
  if (!id) return;
  e.target.disabled = true;
  try {
    const wasPolling = s.clips.some(c => c.status === "pending");
    s.clips = (await api(`sessions/${s.id}/retry/${id}`, "POST")).clips;
    if (current === s) drawListen();
    if (!wasPolling) poll(s.id);
  } catch {
    e.target.textContent = "Impossible : ce fournisseur n'a pas de clé";
  }
});
function again(tokens) {
  selected = new Set(tokens);
  selectionChanged();
  location.hash = "preparer";
}
$("again-best").addEventListener("click", () => {
  const best = bestTokens([current]);
  if (best.length) return again(best);
  $("again-best").textContent = "Note d'abord des voix 4 ou 5";
  setTimeout(() => { $("again-best").textContent = "Nouvel essai avec les mieux notées"; }, 2000);
});
$("again-all").addEventListener("click", () => again(current.clips.filter(c => c.voice != null).map(clipToken)));

/* ── Départager ────────────────────────────────────────────────────────── */

let pair = null;

/** Elo-style score: starts from the ratings, then moves with each duel. */
function scores(ids, ratings, duels) {
  const s = Object.fromEntries(ids.map(i => [i, 1000 + ((ratings[i] || 3) - 3) * 60]));
  for (const [a, b, result] of duels) {
    if (!(a in s && b in s)) continue;
    const expected = 1 / (1 + 10 ** ((s[b] - s[a]) / 400));
    s[a] += 48 * (result - expected);
    s[b] -= 48 * (result - expected);
  }
  return s;
}
function nextPair() {
  const ids = done().map(c => c.id), s = scores(ids, current.ratings, current.duels);
  const good = ids.filter(i => current.ratings[i] >= 4);
  const pool = (good.length > 1 ? good : ids).sort((a, b) => s[b] - s[a]);
  const met = new Set(current.duels.map(([a, b]) => [a, b].sort().join()));
  const count = i => current.duels.filter(d => d[0] === i || d[1] === i).length;
  let best = null;
  for (let i = 0; i < pool.length; i++) for (let j = i + 1; j < pool.length; j++) {
    const [a, b] = [pool[i], pool[j]];
    if (met.has([a, b].sort().join())) continue;
    const cost = count(a) + count(b) + Math.abs(s[a] - s[b]) / 80 + i / 40;   // close, little-tested, well-placed
    if (!best || cost < best.cost) best = { cost, pair: Math.random() < 0.5 ? [a, b] : [b, a] };
  }
  return { pool, onlyGood: good.length > 1, pair: best?.pair ?? null };
}
function drawDuel() {
  $("undo").disabled = !current?.duels.length;
  $("tie").disabled = true;
  pair = null;
  if (done().length < 2) {
    $("duel-info").textContent = "Il faut au moins deux voix générées.";
    $("duel").innerHTML = '<a class="b" href="#preparer">Choisir des voix</a>';
    return;
  }
  const next = nextPair();
  pair = next.pair;
  $("duel-info").textContent = pair ? `${next.pool.length} voix en lice${next.onlyGood ? ", celles que tu as notées 4 ou 5" : ""}. Les noms apparaissent après ton choix.`
    : "Toutes les voix en lice se sont affrontées.";
  if (!pair) { $("duel").innerHTML = '<a class="b hot" href="#bilan">Voir le bilan</a>'; return; }
  $("tie").disabled = false;
  render($("duel"), pair.map((id, i) => {
    const l = "AB"[i];
    return `<div class="side2"><div class="L" aria-hidden="true">${l}</div><div class="wave"></div>
      <button class="b lst" data-k="l${l}" data-duel="${id}" data-letter="${l}">Écouter ${l}</button><button class="b hot" data-k="w${l}" data-win="${i}">Je préfère ${l}</button></div>`;
  }).join(""));
  document.querySelectorAll("#duel .wave").forEach((w, i) => drawWave(w, pair[i], `la voix ${"AB"[i]}`));
}
function vote(result) {
  if (!pair) return;
  const [a, b] = pair.map(clipOf);
  current.duels.push([a.id, b.id, result]);
  saveOpinion();
  stop();
  const full = c => `${c.name} (${c.label})`;
  $("duel-last").textContent = result === 0.5 ? `Égalité entre ${full(a)} et ${full(b)}.` : `Tu as préféré ${full(result ? a : b)} à ${full(result ? b : a)}.`;
  drawDuel();
}
$("duel").addEventListener("click", e => {
  const { duel, win } = e.target.dataset;
  if (duel) playPause(duel);
  if (win) vote(win === "0" ? 1 : 0);
});
$("tie").addEventListener("click", () => vote(0.5));
$("undo").addEventListener("click", () => {
  current.duels.pop();
  saveOpinion();
  $("duel-last").textContent = "Dernier choix annulé.";
  drawDuel();
});

/* ── Bilan ─────────────────────────────────────────────────────────────── */

let scope = "one", chart = null;

function gather() {
  const from = scope === "all" ? sessions : current ? [current] : [];
  const clips = {}, notes = {}, duels = [];
  for (const s of from) {
    for (const c of done(s)) {
      clips[c.id] ??= c;           // a clip id names one voice, so it is the same in every session
      if (s.ratings[c.id]) (notes[c.id] ??= []).push(s.ratings[c.id]);
    }
    duels.push(...s.duels);
  }
  const ratings = Object.fromEntries(Object.entries(notes).map(([id, n]) => [id, n.reduce((a, b) => a + b) / n.length]));
  const dueled = new Set(duels.flatMap(d => [d[0], d[1]]));
  const judged = Object.keys(clips).filter(id => ratings[id] || dueled.has(id));
  return { clips, ratings, judged, s: scores(judged, ratings, duels) };
}
function drawReport() {
  document.querySelectorAll("[data-scope]").forEach(b => b.setAttribute("aria-pressed", b.dataset.scope === scope));
  resize.disconnect();
  const { clips, ratings, judged, s } = gather();
  if (judged.length < 3) {
    $("report").innerHTML = `<h1>Le bilan se remplit quand tu notes</h1><p style="margin:14px 0 20px">Note au moins trois voix pour voir ta préférée, la meilleure pour son prix et le classement complet.</p><p class="row"><a class="b hot" href="#ecouter">Noter des voix</a></p>`;
    return;
  }
  const rank = judged.sort((a, b) => s[b] - s[a]), top = s[rank[0]], low = s[rank.at(-1)];
  const priced = rank.filter(id => clips[id].usd_per_1k != null);
  const byPrice = (a, b) => clips[a].usd_per_1k - clips[b].usd_per_1k;
  const ties = rank.filter(id => Math.abs(s[id] - top) < 1).length;
  const value = priced.filter(id => s[id] >= top - 90).sort(byPrice)[0] ?? rank[0];
  const cheapest = [...priced].sort(byPrice)[0] ?? rank[0];
  const card = (label, id) => `<div><span>${label}</span><strong>${esc(clips[id].name)}</strong><span>${esc(who(clips[id]))}</span><span>${hourText(clips[id])}</span></div>`;
  $("report").innerHTML = `<h1>${ties > 1 ? `${ties} voix à égalité en tête` : `${esc(clips[rank[0]].name)} arrive en tête`}</h1>
    ${ties > 1 ? '<p style="margin-top:10px"><a class="lk" href="#departager">Départage-les en duel</a> pour obtenir une gagnante.</p>' : ""}
    <div class="pod">${card(ties > 1 ? "En tête, à égalité" : "Ta préférée", rank[0])}${card("Presque aussi bien, au meilleur prix", value)}${card("La moins chère que tu as jugée", cheapest)}</div>
    ${priced.length > 1 ? `<h2>Ce que tu paies pour ce que tu aimes</h2><p class="soft">En haut à gauche : tu aimes et c'est bon marché.</p>
    <svg id="plot" role="img" aria-label="Préférence selon le prix par heure d'audio. Le classement chiffré suit."></svg>` : ""}
    <h2 style="margin-top:26px">Classement</h2>${rank.map((id, i) => `<div class="rank"><b>${i + 1}</b><span><b>${esc(clips[id].name)}</b> <span class="soft">${esc(who(clips[id]))}</span></span>
      <span class="num">${ratings[id] ? `${ratings[id].toFixed(1).replace(".0", "").replace(".", ",")}/5, ` : ""}${usd(perHour(clips[id]))}</span><i style="--v:${top === low ? 100 : 6 + 94 * (s[id] - low) / (top - low)}%"></i></div>`).join("")}`;
  chart = { clips, s, ids: priced, marked: [rank[0], value, cheapest] };
  if ($("plot")) resize.observe($("plot"));
}
const resize = new ResizeObserver(drawPlot);
function drawPlot() {
  const svg = $("plot");
  if (!svg) return;
  const { clips, s, ids, marked } = chart, W = svg.clientWidth, H = 420;
  const price = id => perHour(clips[id]), maxPrice = Math.max(0.01, ...ids.map(price)) * 1.08;
  const lo = Math.min(...ids.map(i => s[i])) - 25, hi = Math.max(...ids.map(i => s[i])) + 35;
  const x = p => 16 + p / maxPrice * (W - 40), y = v => H - 44 - (v - lo) / (hi - lo) * (H - 70);
  const step = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 25].find(t => maxPrice / t <= 5) ?? 50;
  const ticks = [];
  for (let t = 0; t <= maxPrice; t += step) ticks.push(t);
  const used = [];
  svg.innerHTML = ticks.map((t, i) => `<line x1="${x(t)}" x2="${x(t)}" y1="10" y2="${H - 38}"/><text class="ax" x="${x(t)}" y="${H - 16}" text-anchor="${i ? "middle" : "start"}">${String(+t.toFixed(2)).replace(".", ",")} $${i === 1 ? " / h" : ""}</text>`).join("")
    + [...ids].sort((a, b) => marked.includes(b) - marked.includes(a)).map(id => {
      const a = x(price(id)), b = y(s[id]), big = marked.includes(id), w = clips[id].name.length * 7.8;
      const left = Math.min(Math.max(a - w / 2, 2), Math.max(2, W - w - 2)), top = b - 14;
      const free = !used.some(u => Math.abs(u[2] - top) < 18 && left < u[1] + 6 && left + w > u[0] - 6);
      if (free) used.push([left, left + w, top]);
      return `<circle cx="${a}" cy="${b}" r="${big ? 9 : 6}" fill="var(${big ? "--hot" : "--key"})"/>${free ? `<text x="${left + w / 2}" y="${top}" text-anchor="middle" ${big ? 'font-weight="800"' : ""}>${esc(clips[id].name)}</text>` : ""}`;
    }).join("");
}
document.querySelectorAll("[data-scope]").forEach(b => b.addEventListener("click", () => { scope = b.dataset.scope; drawReport(); }));

/* ── Shell: navigation, keyboard, theme, text size ─────────────────────── */

const DRAW = { preparer: drawHistory, ecouter: drawListen, departager: drawDuel, bilan: drawReport };
function show() {
  const next = location.hash.slice(1) in DRAW ? location.hash.slice(1) : "preparer";
  if (next !== view) { stop(); scrollTo(0, 0); }
  view = next;
  document.querySelectorAll("main > section").forEach(s => { s.hidden = s.id !== view; });
  document.querySelectorAll("nav a").forEach(a => a.hash === "#" + view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  $("go").hidden = view !== "preparer";
  DRAW[view]();
}
addEventListener("hashchange", show);

addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  const k = e.key.toLowerCase();
  if (view === "ecouter" && current) {
    if (k === " " && shown && !(e.target.closest("button, a, summary") && !e.target.closest(".li"))) { e.preventDefault(); playPause(shown); }
    else if (k === "arrowdown" || k === "arrowup") { e.preventDefault(); step(k === "arrowdown" ? 1 : -1, true); }
    else if (k >= "1" && k <= "5") rate(+k);
  } else if (view === "departager" && pair) {
    if (k === "a" || k === "b") playPause(pair[k === "a" ? 0 : 1]);
    else if (k === "1") vote(1);
    else if (k === "2") vote(0);
    else if (k === "0") vote(0.5);
  }
});

const THEMES = { system: "Thème auto", light: "Thème clair", dark: "Thème sombre" };
function drawTheme() {
  const t = document.documentElement.dataset.theme || "system";
  $("theme").textContent = { system: "Auto", light: "Clair", dark: "Sombre" }[t];
  $("theme").setAttribute("aria-label", `${THEMES[t]}, changer`);
}
$("theme").addEventListener("click", () => {
  const names = Object.keys(THEMES), t = document.documentElement.dataset.theme || "system";
  const next = names[(names.indexOf(t) + 1) % 3];
  if (next === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next;
  try { localStorage.setItem("tts_box_theme", next); } catch { /* private mode */ }
  drawTheme();
});
let size = store.get("size", 100);
function resizeText(delta) {
  size = Math.min(160, Math.max(90, size + delta));
  document.documentElement.style.fontSize = size + "%";
  store.set("size", size);
}
$("smaller").addEventListener("click", () => resizeText(-10));
$("larger").addEventListener("click", () => resizeText(10));

drawTheme();
show();
await loadCatalog();
try { sessions = await api("sessions"); } catch { /* the catalogue message already says it */ }
if (sessions.length && !current) {
  openSession(sessions.find(s => s.id === store.get("session", null)) ?? sessions[0]);
}
sessions.filter(s => s.clips.some(c => c.status === "pending")).forEach(s => poll(s.id));
show();
