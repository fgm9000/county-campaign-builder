/**
 * Static page: compare counties with the advertiser's numbers, show storm signals and the copy
 * written per angle. All data reaches the DOM through textContent only.
 */

import { repeatedHeadlines } from "./copy_flags.js";
import { I18N, PEER_GROUPS_PT, REVIEW_REASONS_PT } from "./i18n.js";

const LANG_STORAGE_KEY = "ccb-lang";
const MAX_COUNTIES = 3;
const REQUEST_TIMEOUT_MS = 120_000;
const COPIED_FEEDBACK_MS = 2_000;
const FIPS_PATTERN = /^\d{5}$/;
const RECENT_KINDS = {
  hail: ["hail"],
  wind: ["wind", "wind_damage"],
  tornado: ["tornado"],
  tropical: ["tropical"],
};

const state = {
  lang: "en",
  apiUrl: "",
  examples: null,
  request: null,
  rows: [],
  comparison: null,
  signals: new Map(),
  packages: new Map(),
  caveats: [],
  isExample: true,
  activeCounty: null,
  accessCode: "",
  writing: null,
  copyError: "",
};

const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function t(key, values = {}) {
  const template = I18N[state.lang][key] ?? I18N.en[key] ?? key;
  return template.replace(/\{(\w+)\}/g, (match, name) => String(values[name] ?? match));
}

const locale = () => (state.lang === "pt" ? "pt-BR" : "en-US");

function fmtUsd(value) {
  return new Intl.NumberFormat(locale(), { style: "currency", currency: "USD" }).format(value);
}

function fmtPct(ratio) {
  const options = { style: "percent", maximumFractionDigits: 2 };
  return new Intl.NumberFormat(locale(), options).format(ratio);
}

const fmtNumber = (value) => new Intl.NumberFormat(locale()).format(value);

function fmtDate(isoDate) {
  const options = { dateStyle: "medium", timeZone: "UTC" };
  const day = new Date(`${isoDate.slice(0, 10)}T00:00:00Z`);
  return new Intl.DateTimeFormat(locale(), options).format(day);
}

const localized = (text) => text[state.lang] ?? text.en;

const capitalized = (text) => text.charAt(0).toLocaleUpperCase(locale()) + text.slice(1);

function banner(node, message) {
  node.textContent = message;
  node.hidden = !message;
}

function announce(message) {
  $("announcer").textContent = message;
}

/* ---------- Form ---------- */

function rowsFromRequest(request) {
  return request.counties.map((county) => ({
    fips: county.county_fips,
    min: String(county.cpc_usd.min),
    max: String(county.cpc_usd.max),
  }));
}

function fillForm(request) {
  const asPercent = (ratio) => +(ratio * 100).toFixed(4);
  $("leadValue").value = request.lead_value_usd;
  $("conversion").value = asPercent(request.conversion_rate);
  $("margin").value = asPercent(request.conversion_margin);
  $("acceptance").value = request.acceptance_rate ? asPercent(request.acceptance_rate) : "";
  state.rows = rowsFromRequest(request);
}

function rowField(row, key, labelKey, attributes) {
  const label = el("label", "field");
  label.append(el("span", "", t(labelKey)));
  const input = el("input");
  Object.assign(input, attributes);
  input.value = row[key];
  input.addEventListener("input", () => {
    row[key] = input.value.trim();
  });
  label.append(input);
  return label;
}

function renderCountyRows() {
  const container = $("countyRows");
  container.replaceChildren();
  state.rows.forEach((row, index) => {
    const line = el("div", "county-row");
    const known = state.signals.get(row.fips)?.county_name;
    const fips = rowField(row, "fips", "fips", { type: "text", inputMode: "numeric", maxLength: 5 });
    if (known) fips.append(el("span", "muted", known));
    line.append(
      fips,
      rowField(row, "min", "cpcMin", { type: "number", min: "0", step: "0.01" }),
      rowField(row, "max", "cpcMax", { type: "number", min: "0", step: "0.01" }),
    );
    const remove = el("button", "btn btn-quiet", t("remove"));
    remove.type = "button";
    remove.disabled = state.rows.length === 1;
    remove.setAttribute("aria-label", `${t("remove")} ${known ?? row.fips}`);
    remove.addEventListener("click", () => {
      state.rows.splice(index, 1);
      renderCountyRows();
    });
    line.append(remove);
    container.append(line);
  });
  $("addCounty").disabled = state.rows.length >= MAX_COUNTIES;
}

function numberOf(raw) {
  return String(raw).trim() === "" ? NaN : Number(raw);
}

function readCounty(row) {
  if (!FIPS_PATTERN.test(row.fips)) throw new Error(t("errFips"));
  const min = numberOf(row.min);
  const max = numberOf(row.max);
  if (!(min >= 0 && max > 0 && min <= max)) throw new Error(t("errCpc", { fips: row.fips }));
  return { county_fips: row.fips, cpc_usd: { min, max } };
}

/** Return the request body, or throw with the message to show. */
function readForm() {
  const lead = numberOf($("leadValue").value);
  const conversion = numberOf($("conversion").value) / 100;
  const margin = numberOf($("margin").value) / 100;
  const rawAcceptance = $("acceptance").value.trim();
  const acceptance = rawAcceptance === "" ? null : numberOf(rawAcceptance) / 100;
  if (!(lead > 0)) throw new Error(t("errLead"));
  if (!(conversion > 0 && conversion <= 1)) throw new Error(t("errConversion"));
  if (!(margin >= 0 && margin < 1)) throw new Error(t("errMargin"));
  if (acceptance !== null && !(acceptance > 0 && acceptance <= 1)) {
    throw new Error(t("errAcceptance"));
  }
  const counties = state.rows.map(readCounty);
  if (new Set(counties.map((c) => c.county_fips)).size !== counties.length) {
    throw new Error(t("errDuplicate"));
  }
  return {
    lead_value_usd: lead,
    conversion_rate: conversion,
    conversion_margin: margin,
    acceptance_rate: acceptance,
    counties,
  };
}

/* ---------- API ---------- */

async function errorMessage(response) {
  if (response.status === 401) return t("errCode");
  if (response.status === 429) return t("errRate");
  if (response.status === 502) return t("errModel");
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === "string") return body.detail;
  return t("errApi", { status: response.status });
}

async function api(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let response;
  try {
    response = await fetch(`${state.apiUrl}${path}`, { ...options, signal: controller.signal });
  } catch {
    throw new Error(t("errOffline"));
  } finally {
    clearTimeout(timer);
  }
  if (!response.ok) throw new Error(await errorMessage(response));
  return response.json();
}

function postJson(path, body, headers = {}) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

function savedEntry(fips) {
  const pack = state.examples?.packages.find((item) => item.county_fips === fips);
  return pack ? { pack, origin: "saved" } : null;
}

async function fetchComparison(request) {
  const comparison = await postJson("/v1/counties/compare", request);
  const signals = await Promise.all(
    comparison.counties.map((c) => api(`/v1/counties/${c.county_fips}/signals`)),
  );
  return { comparison, signals };
}

function showComparison(request, { comparison, signals }) {
  const kept = new Map();
  for (const county of comparison.counties) {
    const entry = state.packages.get(county.county_fips) ?? savedEntry(county.county_fips);
    if (entry) kept.set(county.county_fips, entry);
  }
  Object.assign(state, {
    request,
    comparison,
    signals: new Map(signals.map((item) => [item.county_fips, item])),
    packages: kept,
    isExample: false,
    copyError: "",
    activeCounty: comparison.counties[0].county_fips,
  });
  renderAll();
}

async function onCompare(event) {
  event.preventDefault();
  banner($("formError"), "");
  const button = $("compareBtn");
  try {
    const request = readForm();
    button.disabled = true;
    button.textContent = t("comparing");
    showComparison(request, await fetchComparison(request));
    announce(t("compared"));
  } catch (error) {
    banner($("formError"), error.message);
  } finally {
    button.disabled = false;
    button.textContent = t("compare");
  }
}

async function onWriteCopy(fips) {
  if (state.writing) return;
  const county = state.request.counties.find((c) => c.county_fips === fips);
  state.writing = fips;
  state.copyError = "";
  renderCopy();
  try {
    const pack = await postJson(
      "/v1/counties/ads",
      { ...state.request, counties: [county] },
      { "X-Access-Code": state.accessCode },
    );
    state.packages.set(fips, { pack, origin: "live" });
    state.caveats = pack.caveats;
    renderCaveats();
    announce(t("written"));
  } catch (error) {
    state.copyError = error.message;
  } finally {
    state.writing = null;
    renderCopy();
  }
}

/* ---------- Comparison table ---------- */

function pill(verdict) {
  return el("span", `pill pill-${verdict}`, t(`verdict_${verdict}`));
}

function lines(...texts) {
  const box = el("div");
  texts.forEach((text, index) => box.append(el("div", index ? "muted" : "", text)));
  return box;
}

function resultCell(county) {
  const box = lines(t(`verdictWhy_${county.verdict}`));
  box.prepend(pill(county.verdict));
  return box;
}

function scenarioCell(scenario) {
  const box = lines(
    t("cpl", { best: fmtUsd(scenario.cpl_best_usd), worst: fmtUsd(scenario.cpl_worst_usd) }),
    t("covers", { cpc: fmtUsd(scenario.max_cpc_usd) }),
    t("atConversion", { rate: fmtPct(scenario.conversion_rate) }),
  );
  box.prepend(pill(scenario.verdict));
  return box;
}

function rangeCell(range, format) {
  return el("div", "", t("range", { min: format(range.min), max: format(range.max) }));
}

function standoutText(item) {
  const group =
    state.lang === "pt" ? PEER_GROUPS_PT[item.peer_group] ?? item.peer_group : item.peer_group;
  return t("standout", {
    event: t(`event_${item.event}`),
    days: fmtNumber(item.days),
    share: fmtNumber(item.share_below),
    count: fmtNumber(item.peer_counties),
    group,
    period: item.period,
  });
}

function plainList(texts) {
  const list = el("ul", "plain");
  texts.forEach((text) => list.append(el("li", "", text)));
  return list;
}

function historyCell(signals) {
  if (!signals.standouts.length) return el("div", "muted", t("noStandout"));
  return plainList(signals.standouts.map(standoutText));
}

function recentEventText(event) {
  return t("recentEvent", {
    event: capitalized(t(`event_${event.event}`)),
    days: fmtNumber(event.days),
    last: fmtDate(event.last_date),
    fresh: fmtNumber(event.days_in_last_90),
  });
}

function recentCell(recent) {
  if (!recent.available) return el("div", "muted", t("recentUnavailable"));
  const box = el("div");
  if (recent.events.length) box.append(plainList(recent.events.map(recentEventText)));
  else box.append(el("div", "", t("recentEmpty")));
  const period = { start: fmtDate(recent.window_start), end: fmtDate(recent.window_end) };
  box.append(el("div", "muted", t("recentWindow", period)));
  return box;
}

function ownersCell(county) {
  const owners = county.owner_occupied;
  return el("div", "", owners === null ? t("notAvailable") : fmtNumber(owners));
}

function comparisonRows() {
  const signalsOf = (county) => state.signals.get(county.county_fips);
  const scenario = (index) => (county) => scenarioCell(county.scenarios[index]);
  return [
    ["rowResult", resultCell],
    ["rowCpc", (county) => rangeCell(county.cpc_usd, fmtUsd)],
    ["rowLow", scenario(0)],
    ["rowAverage", scenario(1)],
    ["rowHigh", scenario(2)],
    ["rowBreakEven", (county) => rangeCell(county.break_even_cvr, fmtPct)],
    ["rowHistory", (county) => historyCell(signalsOf(county))],
    ["rowRecent", (county) => recentCell(signalsOf(county).recent)],
    ["rowOwners", ownersCell],
  ];
}

function headerCell(text, scope) {
  const cell = el("th", "", text);
  cell.scope = scope;
  return cell;
}

function comparisonTable(counties) {
  const table = el("table", "compare");
  table.append(el("caption", "sr-only", t("comparisonTitle")));
  const head = el("tr");
  head.append(el("td"), ...counties.map((c) => headerCell(c.county_name, "col")));
  const thead = el("thead");
  thead.append(head);
  const body = el("tbody");
  for (const [labelKey, render] of comparisonRows()) {
    const row = el("tr");
    row.append(headerCell(t(labelKey), "row"));
    for (const county of counties) {
      const cell = el("td");
      cell.append(render(county));
      row.append(cell);
    }
    body.append(row);
  }
  table.append(thead, body);
  return table;
}

function renderComparison() {
  const { comparison } = state;
  if (!comparison) return;
  $("comparison").replaceChildren(comparisonTable(comparison.counties));
  $("acceptanceNote").textContent = comparison.acceptance_assumed
    ? t("acceptanceAssumed")
    : t("acceptanceUsed", { rate: fmtPct(comparison.acceptance_rate) });
}

/* ---------- Copy ---------- */

function assetLine(asset) {
  const item = el("li", `asset asset-${asset.status}`);
  const text = el("span", "asset-text", asset.text ?? asset.question);
  text.lang = "en";
  const meta = [t(`status_${asset.status}`)];
  if (asset.text !== undefined) meta.push(t("characters", { count: asset.text.length }));
  item.append(text, el("span", "asset-meta", meta.join(" · ")));
  if (asset.rejection_reason) item.append(el("span", "asset-reason", asset.rejection_reason));
  return item;
}

function assetList(assets) {
  const list = el("ul", "assets");
  assets.forEach((asset) => list.append(assetLine(asset)));
  return list;
}

function adSetNodes(ads) {
  return [
    el("h5", "", t("headlines")),
    assetList(ads.headlines),
    el("h5", "", t("description")),
    assetList(ads.description ? [ads.description] : []),
  ];
}

function labelled(labelKey, text) {
  const paragraph = el("p");
  paragraph.append(el("strong", "", `${t(labelKey)} `), document.createTextNode(text));
  return paragraph;
}

/** What the recent layer said when the copy was written. */
function recentLine(angle, recent) {
  if (!recent.available) return t("angleUnknownRecent");
  const fresh = recent.events.filter(
    (e) => RECENT_KINDS[angle].includes(e.event) && e.days_in_last_90 > 0,
  );
  if (!fresh.length) return t("angleNoRecent");
  const last = fresh.map((e) => e.last_date).sort().at(-1);
  return t("angleRecent", { last: fmtDate(last) });
}

function angleCard(angle, pack) {
  const { brief } = angle;
  const card = el("article", "card");
  const fact = `${standoutText(brief.standout)} ${recentLine(brief.angle, pack.signals.recent)}`;
  const forbidden = el("ul");
  brief.do_not_claim.forEach((item) => forbidden.append(el("li", "", localized(item))));
  card.append(
    el("h4", "", t("angleTitle", { label: localized(brief.label) })),
    el("p", "fact", fact),
    ...adSetNodes(angle.ads),
    labelled("hypothesis", localized(brief.hypothesis)),
    labelled("caveat", localized(brief.caveat)),
    el("p", "strong", t("doNotClaim")),
    forbidden,
    labelled("howToTest", localized(pack.test_plan)),
  );
  return card;
}

function controlCard(pack) {
  const card = el("article", "card");
  card.append(
    el("h4", "", t("controlTitle")),
    el("p", "fact", t("controlNote")),
    ...adSetNodes(pack.control),
  );
  return card;
}

function reviewReason(note) {
  const translated = state.lang === "pt" ? REVIEW_REASONS_PT[note.rule_id] : undefined;
  if (!translated) return note.reason;
  return note.rule_id === "asset-rejected" ? `${translated} ${note.reason}` : translated;
}

/** Headlines of this county repeated in another county that is on the screen. */
function repeatedFor(pack) {
  const shown = new Set(state.comparison.counties.map((c) => c.county_fips));
  const visible = [...state.packages.values()]
    .map((entry) => entry.pack)
    .filter((other) => shown.has(other.county_fips));
  return repeatedHeadlines(visible).filter((r) => r.counties.includes(pack.county_name));
}

function reviewCard(pack) {
  const list = el("ul");
  for (const note of pack.needs_human_review) {
    const item = el("li");
    item.append(el("code", "", note.item), document.createTextNode(` ${reviewReason(note)}`));
    list.append(item);
  }
  for (const entry of repeatedFor(pack)) {
    const values = { text: entry.text, counties: entry.counties.join("; ") };
    list.append(el("li", "", t("repeated", values)));
  }
  if (!list.children.length) list.append(el("li", "", t("reviewNothing")));
  const card = el("article", "card");
  card.append(el("h4", "", t("reviewTitle")), list, el("p", "muted", t("reviewAlways")));
  return card;
}

function markdownAds(title, ads) {
  const assets = [...ads.headlines, ...(ads.description ? [ads.description] : [])];
  const items = assets.map((a) => `- ${a.text} (${t(`status_${a.status}`)})`);
  return [`## ${title}`, "", ...items, ""];
}

function packageMarkdown(pack) {
  const angles = pack.angles.flatMap((angle) => [
    ...markdownAds(t("angleTitle", { label: localized(angle.brief.label) }), angle.ads),
    `${t("hypothesis")} ${localized(angle.brief.hypothesis)}`,
    `${t("caveat")} ${localized(angle.brief.caveat)}`,
    "",
  ]);
  const out = [
    `# ${pack.county_name}`,
    "",
    ...angles,
    ...markdownAds(t("controlTitle"), pack.control),
    `## ${t("landingTitle")}`,
    "",
    pack.landing_headline?.text ?? "",
    "",
    `## ${t("questionsTitle")}`,
    "",
    ...pack.questions.map((q) => `- ${q.question}`),
    "",
    `## ${t("reviewTitle")}`,
    "",
    ...pack.needs_human_review.map((n) => `- ${n.item}: ${reviewReason(n)}`),
    "",
    t("reviewAlways"),
  ];
  return `${out.join("\n")}\n`;
}

function copyButton(pack) {
  const button = el("button", "btn", t("copyMarkdown"));
  button.type = "button";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(packageMarkdown(pack));
      button.textContent = t("copied");
    } catch {
      button.textContent = t("copyFailed");
    }
    setTimeout(() => {
      button.textContent = t("copyMarkdown");
    }, COPIED_FEEDBACK_MS);
  });
  return button;
}

function originText({ pack, origin }) {
  const simulated = pack.source === "simulated";
  if (origin === "live") return t(simulated ? "originStandIn" : "originLive");
  const key = simulated ? "originSimulated" : "originSaved";
  return t(key, { date: fmtDate(state.examples.generated_at) });
}

function intakeCard(pack) {
  const card = el("article", "card");
  card.append(
    el("h4", "", t("landingTitle")),
    assetList(pack.landing_headline ? [pack.landing_headline] : []),
    el("h4", "", t("questionsTitle")),
    assetList(pack.questions),
  );
  return card;
}

function packageNodes(entry) {
  const { pack } = entry;
  const header = el("div", "package-head");
  header.append(el("p", "banner", originText(entry)), copyButton(pack));
  const nodes = [header];
  if (!pack.angles.length) nodes.push(el("p", "banner", t("noAngles")));
  const grid = el("div", "angle-grid");
  grid.append(...pack.angles.map((angle) => angleCard(angle, pack)), controlCard(pack));
  nodes.push(grid, intakeCard(pack), reviewCard(pack));
  return nodes;
}

function accessField() {
  const label = el("label", "field");
  const input = el("input");
  input.type = "password";
  input.autocomplete = "off";
  input.value = state.accessCode;
  input.addEventListener("input", () => {
    state.accessCode = input.value;
  });
  label.append(el("span", "", t("accessCode")), input);
  return label;
}

function writeForm(fips) {
  const form = el("form", "card write-form");
  const button = el("button", "btn btn-primary", state.writing ? t("writing") : t("writeLive"));
  button.type = "submit";
  button.disabled = state.writing !== null;
  form.append(el("p", "muted", t("liveNote")), accessField(), button);
  if (state.copyError) {
    const error = el("p", "banner banner-error", state.copyError);
    error.setAttribute("role", "alert");
    form.append(error);
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    onWriteCopy(fips);
  });
  return form;
}

function blockedNode(county) {
  const values = {
    needed: fmtPct(county.break_even_cvr.min),
    covered: fmtUsd(county.best_max_cpc_usd),
  };
  const box = el("div", "card blocked");
  box.append(
    el("h4", "", t("blockedTitle")),
    el("p", "", t("blockedWhy", values)),
    el("p", "muted", t("blockedNext")),
  );
  return box;
}

function countyTab(county) {
  const tab = el("button", "tab", county.county_name);
  tab.type = "button";
  tab.setAttribute("role", "tab");
  tab.setAttribute("aria-selected", String(county.county_fips === state.activeCounty));
  tab.append(pill(county.verdict));
  tab.addEventListener("click", () => {
    state.activeCounty = county.county_fips;
    state.copyError = "";
    renderCopy();
  });
  return tab;
}

function renderCopy() {
  if (!state.comparison) return;
  const { counties } = state.comparison;
  $("countyTabs").replaceChildren(...counties.map(countyTab));
  const county = counties.find((c) => c.county_fips === state.activeCounty);
  const panel = $("countyCopy");
  if (county.blocked) {
    panel.replaceChildren(blockedNode(county));
    return;
  }
  const entry = state.packages.get(county.county_fips);
  const nodes = entry ? packageNodes(entry) : [el("p", "banner", t("noCopyYet"))];
  panel.replaceChildren(...nodes, writeForm(county.county_fips));
}

/* ---------- Page ---------- */

function renderStatic() {
  document.documentElement.lang = state.lang === "pt" ? "pt-BR" : "en";
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  $("langEn").setAttribute("aria-pressed", String(state.lang === "en"));
  $("langPt").setAttribute("aria-pressed", String(state.lang === "pt"));
}

function renderOrigin() {
  const note = $("originNote");
  if (!state.isExample || !state.examples) {
    banner(note, "");
    return;
  }
  const key = state.examples.source === "live" ? "exampleLive" : "exampleSimulated";
  banner(note, t(key, { date: fmtDate(state.examples.generated_at) }));
}

function renderCaveats() {
  const texts = [...state.caveats.map(localized), t("caveatTraffic")];
  $("caveats").replaceChildren(...texts.map((text) => el("li", "", text)));
}

function renderAll() {
  renderStatic();
  renderOrigin();
  renderCountyRows();
  renderComparison();
  renderCopy();
  renderCaveats();
}

function readStoredLang() {
  try {
    return localStorage.getItem(LANG_STORAGE_KEY);
  } catch {
    return null;
  }
}

function setLang(lang) {
  state.lang = lang;
  try {
    localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch {
    /* The choice just does not survive a reload. */
  }
  banner($("formError"), "");
  state.copyError = "";
  renderAll();
}

async function loadJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

function showExamples(examples) {
  const packages = examples.packages.map((pack) => [pack.county_fips, { pack, origin: "saved" }]);
  Object.assign(state, {
    examples,
    request: examples.request,
    comparison: examples.comparison,
    signals: new Map(examples.signals.map((item) => [item.county_fips, item])),
    packages: new Map(packages),
    caveats: examples.packages[0]?.caveats ?? [],
    activeCounty: examples.comparison.counties[0].county_fips,
  });
  fillForm(examples.request);
}

function bindEvents() {
  $("langEn").addEventListener("click", () => setLang("en"));
  $("langPt").addEventListener("click", () => setLang("pt"));
  $("accountForm").addEventListener("submit", onCompare);
  $("addCounty").addEventListener("click", () => {
    if (state.rows.length < MAX_COUNTIES) state.rows.push({ fips: "", min: "", max: "" });
    renderCountyRows();
  });
}

async function init() {
  state.lang = readStoredLang() === "pt" ? "pt" : "en";
  bindEvents();
  renderStatic();
  const [config, examples] = await Promise.allSettled([
    loadJson("./config.json"),
    loadJson("./examples.json"),
  ]);
  if (config.status === "fulfilled") {
    state.apiUrl = String(config.value.apiUrl ?? "").replace(/\/+$/, "");
  }
  if (examples.status !== "fulfilled") {
    banner($("pageError"), t("errExamples"));
    return;
  }
  showExamples(examples.value);
  renderAll();
}

init();
