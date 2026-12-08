"use strict";

const OPEN = new Set(["RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION"]);
const LEVELS = {
  1: { name: "Catalunya", cls: "cat", color: "var(--cat)", r: 52 },
  2: { name: "Resta d'Espanya", cls: "esp", color: "var(--esp)", r: 98 },
  3: { name: "Europa", cls: "eur", color: "var(--eur)", r: 144 },
};
const SOURCES = { ctgov: "ClinicalTrials.gov", ctis: "CTIS (EMA)", reec: "REEC (AEMPS)" };
const state = { maxLevel: 3, q: "", rel: "", sort: "prioritat", onlyNew: false, hideNT: true, showANR: false };
let trials = [];
let meta = {};

const $ = (sel) => document.querySelector(sel);
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
  return node;
}
const svg = (tag, attrs = {}) => {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
};
const fmtDate = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : new Intl.DateTimeFormat("ca", { day: "numeric", month: "long", year: "numeric" }).format(d);
};
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const isNT = (t) => t.etiquetes.some((e) => e.text.startsWith("No terapèutic"));
const fold = (s) => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

function baseVisible(t) {
  if (!state.showANR && !OPEN.has(t.estat)) return false;
  if (state.hideNT && isNT(t)) return false;
  return true;
}

function visible(t) {
  if (!baseVisible(t)) return false;
  if (t.nivell > state.maxLevel) return false;
  if (state.rel && t.rellevancia !== state.rel) return false;
  if (state.onlyNew && !t.es_nou && !t.canvi_estat) return false;
  if (state.q) {
    const hay = fold([t.titol, t.titol_es, t.resum_ca, t.promotor, t.ids.nct, t.ids.euct, t.ids.eudract,
      t.intervencions.join(" "), t.centres_catalunya.map((c) => c.nom + " " + c.ciutat).join(" "),
      t.ciutats_espanya.join(" "), t.paisos_europa.join(" ")].join(" "));
    if (!fold(state.q).split(/\s+/).every((w) => hay.includes(w))) return false;
  }
  return true;
}

function sorted(list) {
  const by = {
    prioritat: (a, b) => b.puntuacio - a.puntuacio || a.nivell - b.nivell,
    proximitat: (a, b) => a.nivell - b.nivell || b.puntuacio - a.puntuacio,
    novetat: (a, b) => (b.primer_cop || "").localeCompare(a.primer_cop || "") || b.puntuacio - a.puntuacio,
  }[state.sort];
  return [...list].sort(by);
}

/* --- Radar ---------------------------------------------------------------------------------- */
function drawRadar() {
  const root = $("#radar");
  root.replaceChildren();
  const defs = svg("defs");
  const grad = svg("linearGradient", { id: "sweepGrad", x1: "0", y1: "0", x2: "1", y2: "0" });
  grad.append(svg("stop", { offset: "0", "stop-color": "#1d2a2b", "stop-opacity": "0" }),
              svg("stop", { offset: "1", "stop-color": "#1d2a2b", "stop-opacity": "0.22" }));
  defs.append(grad);
  root.append(defs);

  for (const lv of [3, 2, 1]) {
    const L = LEVELS[lv];
    const ring = svg("circle", { r: L.r, class: `ring ring-${L.cls}${state.maxLevel === lv ? " active" : ""}`,
      tabindex: "0", role: "button", "aria-label": `Mostra fins a ${L.name}` });
    ring.addEventListener("click", () => setLevel(lv));
    ring.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setLevel(lv); } });
    root.append(ring, svg("circle", { r: L.r + 17, class: "ring-line" }));
  }
  root.append(svg("path", { class: "sweep", d: "M0,0 L161,0 A161,161 0 0,0 123.3,-103.5 Z" }));
  root.append(svg("circle", { r: 5, class: "centre" }));

  for (const lv of [1, 2, 3]) {
    const items = trials.filter((t) => t.nivell === lv && baseVisible(t));
    const L = LEVELS[lv];
    const offset = lv * 0.9;
    items.forEach((t, i) => {
      const a = offset + (i / Math.max(items.length, 1)) * Math.PI * 2;
      const jitter = ((i % 3) - 1) * 7;
      const r = L.r + jitter;
      const dot = svg("circle", {
        cx: (Math.cos(a) * r).toFixed(1), cy: (Math.sin(a) * r).toFixed(1),
        r: (3 + (t.puntuacio / 100) * 5).toFixed(1), fill: L.color,
        class: `dot${t.es_nou ? " new" : ""}${visible(t) ? "" : " dim"}`, tabindex: "0", role: "link",
        "aria-label": `${t.titol} (${L.name}, prioritat ${t.puntuacio})`,
      });
      dot.append(svg("title"));
      dot.firstChild.textContent = `${t.titol.slice(0, 90)} · prioritat ${t.puntuacio}`;
      const go = () => focusTrial(t.id);
      dot.addEventListener("click", go);
      dot.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
      root.append(dot);
    });
  }
}

function heroText() {
  const base = trials.filter(baseVisible);
  const n = (lv) => base.filter((t) => t.nivell === lv).length;
  const nous = trials.filter((t) => t.es_nou).length;
  const canvis = trials.filter((t) => t.canvi_estat).length;
  const parts = [];
  if (meta.primera_setmana) parts.push(`Primera revisió: ${plural(trials.length, "assaig trobat", "assaigs trobats")}`);
  else parts.push(nous ? `${plural(nous, "assaig nou", "assaigs nous")}` : "Cap assaig nou");
  if (canvis) parts.push(`${plural(canvis, "canvi d'estat", "canvis d'estat")}`);
  $("#hero-summary").textContent =
    `${parts.join(" i ")}. ${plural(n(1), "assaig té", "assaigs tenen")} centres a Catalunya i ` +
    `${plural(base.length, "està obert", "estan oberts")} en total.`;
  const legend = $("#rings-legend");
  legend.replaceChildren(...[1, 2, 3].map((lv) => {
    const b = el("button", { type: "button", "aria-pressed": String(state.maxLevel === lv) },
      el("span", { class: "sw", style: `background:${LEVELS[lv].color}` }),
      el("strong", { text: String(n(lv)) }), el("span", { text: LEVELS[lv].name }));
    b.addEventListener("click", () => setLevel(lv));
    return el("li", {}, b);
  }));
}

/* --- Llista ------------------------------------------------------------------------------------ */
function trialNode(t) {
  const L = LEVELS[t.nivell];
  const meta = el("div", { class: "meta" },
    el("span", { class: "lv", text: L.name }),
    el("span", { text: t.estat_text }),
    t.fase ? el("span", { text: t.fase.replaceAll("PHASE", "Fase ").replaceAll("_", " ") }) : null,
    t.ids.nct || t.ids.euct ? el("span", { text: t.ids.nct || t.ids.euct }) : null,
    t.es_nou ? el("span", { class: "badge-new", text: "Nou" }) : null,
    t.canvi_estat ? el("span", { class: "badge-new", text: "Canvi d'estat" }) : null);

  const summary = t.resum_ca
    ? el("p", { class: "summary", text: t.resum_ca })
    : el("p", { class: "summary pending", text: "Resum pendent: aquest assaig encara no s'ha llegit amb la IA local." });

  const tags = el("ul", { class: "tags" },
    t.etiquetes.map((e) => el("li", { class: `t-${e.tipus}`, text: e.text })));

  let sites = null;
  if (t.centres_catalunya.length) {
    sites = el("p", { class: "sites" }, el("strong", { text: "A Catalunya: " }),
      ...t.centres_catalunya.flatMap((c, i) => [
        i ? ", " : "",
        el("span", { class: c.obert ? "" : "closed", text: `${c.nom} (${c.ciutat})${c.obert ? "" : " · tancat"}` }),
      ]));
  } else if (t.ciutats_espanya.length) {
    sites = el("p", { class: "sites" }, el("strong", { text: "A Espanya: " }), t.ciutats_espanya.join(", "));
  } else if (t.paisos_europa.length) {
    sites = el("p", { class: "sites" }, el("strong", { text: "Països: " }), t.paisos_europa.join(", "));
  }

  const dl = el("dl", {},
    t.cohort_mesotelioma ? [el("dt", { text: "Cohort de mesotelioma" }), el("dd", { text: t.cohort_mesotelioma })] : [],
    t.promotor ? [el("dt", { text: "Promotor" }), el("dd", { text: t.promotor })] : [],
    t.intervencions.length ? [el("dt", { text: "Tractament" }), el("dd", { text: t.intervencions.join(", ") })] : [],
    t.ciutats_espanya.length ? [el("dt", { text: "Altres ciutats d'Espanya" }), el("dd", { text: t.ciutats_espanya.join(", ") })] : [],
    t.paisos_europa.length ? [el("dt", { text: "Països europeus" }), el("dd", { text: t.paisos_europa.join(", ") })] : [],
    [el("dt", { text: "Seguit des del" }), el("dd", { text: fmtDate(t.primer_cop) })],
    t.canvi_estat ? [el("dt", { text: "Canvi d'estat" }), el("dd", { text: t.canvi_estat })] : [],
    t.titol_es && t.titol_es !== t.titol ? [el("dt", { text: "Títol en castellà" }), el("dd", { text: t.titol_es })] : []);
  const statuses = el("div", { class: "links" }, Object.entries(t.estats_per_font).map(([src, s]) =>
    el("a", { href: s.url, target: "_blank", rel: "noopener" }, `${SOURCES[src] || src}: ${s.text}`)));
  const details = el("details", {}, el("summary", { text: "Més detalls i registres oficials" }),
    el("div", { class: "more" }, dl, statuses));

  return el("article", { class: `trial lvl-${t.nivell}`, id: `t-${t.id.replace(/[^A-Za-z0-9-]/g, "_")}` },
    el("div", { class: "stripe", "aria-hidden": "true" }),
    el("div", { class: "prio", title: "Prioritat (0–100)" },
      el("div", { class: "num", text: String(t.puntuacio) }),
      el("div", { class: "bar", "aria-hidden": "true" }, el("span", { style: `width:${t.puntuacio}%` })),
      el("div", { class: "lab", text: "prioritat" })),
    el("div", { class: "body" }, meta, el("h3", { text: t.titol }), summary, tags, sites, details));
}

function render() {
  const list = sorted(trials.filter(visible));
  const root = $("#llista");
  root.replaceChildren(...(list.length ? list.map(trialNode)
    : [el("p", { class: "empty", text: "Cap assaig no coincideix amb aquests filtres. Prova de treure'n algun o d'ampliar la distància." })]));
  $("#count").textContent = `${plural(list.length, "assaig", "assaigs")} amb aquests filtres.`;
  document.querySelectorAll("#dist button").forEach((b) =>
    b.setAttribute("aria-pressed", String(Number(b.dataset.level) === state.maxLevel)));
  drawRadar();
}

function setLevel(lv) {
  state.maxLevel = lv;
  heroText();
  render();
}

function focusTrial(id) {
  const t = trials.find((x) => x.id === id);
  if (!t) return;
  if (!visible(t)) {
    Object.assign(state, { maxLevel: 3, q: "", rel: "", onlyNew: false });
    $("#q").value = ""; $("#rel").value = ""; $("#only-new").checked = false;
    render();
  }
  const node = document.getElementById(`t-${id.replace(/[^A-Za-z0-9-]/g, "_")}`);
  if (!node) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  node.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  node.classList.remove("target"); void node.offsetWidth; node.classList.add("target");
}

function bind() {
  $("#q").addEventListener("input", (e) => { state.q = e.target.value.trim(); render(); });
  $("#rel").addEventListener("change", (e) => { state.rel = e.target.value; render(); });
  $("#sort").addEventListener("change", (e) => { state.sort = e.target.value; render(); });
  $("#only-new").addEventListener("change", (e) => { state.onlyNew = e.target.checked; render(); });
  $("#hide-nt").addEventListener("change", (e) => { state.hideNT = e.target.checked; heroText(); render(); });
  $("#show-anr").addEventListener("change", (e) => { state.showANR = e.target.checked; heroText(); render(); });
  document.querySelectorAll("#dist button").forEach((b) =>
    b.addEventListener("click", () => setLevel(Number(b.dataset.level))));
}

async function main() {
  try {
    const [data, metadata] = await Promise.all([
      fetch("data/trials.json", { cache: "no-cache" }).then((r) => r.json()),
      fetch("data/metadata.json", { cache: "no-cache" }).then((r) => r.json()).catch(() => ({})),
    ]);
    trials = data.assaigs || [];
    meta = metadata;
    $("#updated").textContent = `Dades actualitzades el ${fmtDate(data.generat)}.`;
    const fonts = Object.entries(meta.fonts || {}).map(([k, v]) =>
      `${SOURCES[k] || k}: ${v.ok ? "correcte" : "no disponible aquesta setmana"} (${v.registres})`);
    if (fonts.length) $("#sources").textContent = `Fonts de l'última actualització. ${fonts.join("; ")}.`;
    bind();
    heroText();
    render();
  } catch (err) {
    $("#updated").textContent = "No s'han pogut carregar les dades (data/trials.json). Torneu-ho a provar més tard.";
    console.error(err);
  }
}
main();
