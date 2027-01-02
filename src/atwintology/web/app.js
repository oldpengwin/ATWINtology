const API = "/api/v1";
const STORAGE = {
  token: "atwintology.token",
  owner: "atwintology.owner",
  scope: "atwintology.scope",
  model: "atwintology.model",
  theme: "atwintology.theme",
  targetOwner: "atwintology.translate.targetOwner",
  targetScope: "atwintology.translate.targetScope",
  targetModel: "atwintology.translate.targetModel",
};

const state = {
  health: null,
  status: null,
  me: null,
  owners: [],
  owner: "",
  scope: "collated",
  model: "",
  lexicons: [],
  route: "overview",
  renderToken: 0,
  bootError: null,
  overview: null,
  lexicon: { query: "", sort: "usage", offset: 0, limit: 50, data: null, loadToken: 0 },
  map: { zoom: 1, data: null, view: null, showClasses: true },
  liveMaps: new Set(),
  ontology: {
    data: null,
    validation: null,
    validationError: null,
    validatedAt: null,
    result: null,
    queryError: null,
    query: "SELECT ?term ?sense ?definition WHERE {\n  ?sense a atw:Sense ;\n         skos:prefLabel ?term ;\n         skos:definition ?definition .\n}\nORDER BY ?term LIMIT 40",
    error: null,
    loadToken: 0,
  },
  sheet: {
    open: false,
    term: "",
    data: null,
    approvals: [],
    returnFocus: null,
    loadToken: 0,
  },
  translate: {
    targetOwner: "",
    targetScope: "human",
    targetModel: "",
    targetLexicons: [],
    text: "",
    result: null,
    loading: false,
    error: null,
    lexiconsByOwner: new Map(),
  },
  bridge: { credentials: [], loading: true },
};

const $ = (selector, root = document) => root.querySelector(selector);

function h(tag, attrs, ...children) {
  if (
    attrs === undefined ||
    attrs === null ||
    typeof attrs === "string" ||
    attrs instanceof Node ||
    Array.isArray(attrs)
  ) {
    if (attrs !== undefined) children.unshift(attrs);
    attrs = {};
  }
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
    else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (value === true) el.setAttribute(key, "");
    else el.setAttribute(key, String(value));
  }
  appendChildren(el, children);
  return el;
}

function appendChildren(el, children) {
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) appendChildren(el, child);
    else if (child instanceof Node) el.append(child);
    else el.append(document.createTextNode(String(child)));
  }
}

function svgIcon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.append(use);
  return svg;
}

function clear(el) {
  el.replaceChildren();
}

function truncate(value, length = 160) {
  const text = String(value || "");
  if (text.length <= length) return text;
  return text.slice(0, Math.max(0, length - 1)).trimEnd() + "…";
}

function formatDate(ms) {
  if (!ms) return "—";
  return new Intl.DateTimeFormat(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(Number(ms)));
}

function formatDay(day) {
  if (!day) return "";
  const parsed = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return String(day);
  return new Intl.DateTimeFormat(undefined, {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(parsed);
}

function formatTime(ms) {
  if (!ms) return "—";
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(Number(ms)));
}

function formatDateTime(ms) {
  if (!ms) return "—";
  return `${formatDate(ms)} · ${formatTime(ms)}`;
}

function numeric(value) {
  return new Intl.NumberFormat().format(Number(value || 0));
}

function formatAge(ms) {
  if (!ms) return "—";
  const seconds = Math.floor(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h`;
}

function sourceLabel(source) {
  return (
    {
      manual: "manual",
      agent: "agent",
      llm: "local model",
      import: "import",
      surface: "surface",
    }[source] || source || "unknown"
  );
}

function scopeLabel(scope) {
  return scope === "human" ? "Human" : scope === "collated" ? "Collated" : "Agent";
}

function viewUnavailable() {
  return state.scope === "agent" && !state.model;
}

function getToken() {
  return sessionStorage.getItem(STORAGE.token) || localStorage.getItem(STORAGE.token) || "";
}

function clearToken() {
  sessionStorage.removeItem(STORAGE.token);
  localStorage.removeItem(STORAGE.token);
}

function ownerById(id) {
  return state.owners.find((owner) => owner.id === id) || null;
}

function ownerLabel(id) {
  const owner = ownerById(id);
  return owner ? owner.label : id || "No ledger";
}

function currentOwnerLabel() {
  return ownerLabel(state.owner);
}

function ownerIsSynthetic(id = state.owner) {
  return /synthetic/i.test(ownerLabel(id));
}

function savePrefs() {
  if (state.owner) localStorage.setItem(STORAGE.owner, state.owner);
  localStorage.setItem(STORAGE.scope, state.scope);
  localStorage.setItem(STORAGE.model, state.model || "");
}

function saveTargetPrefs() {
  const target = state.translate;
  if (target.targetOwner) localStorage.setItem(STORAGE.targetOwner, target.targetOwner);
  localStorage.setItem(STORAGE.targetScope, target.targetScope);
  localStorage.setItem(STORAGE.targetModel, target.targetModel || "");
}

function routeFromHash() {
  const raw = location.hash.replace(/^#\/?/, "").split("?")[0];
  if (["overview", "lexicon", "map", "ontology", "translate", "bridge"].includes(raw)) return raw;
  return "overview";
}

function viewParams(extra = {}) {
  const params = new URLSearchParams();
  params.set("owner", state.owner);
  params.set("scope", state.scope);
  if (state.model) params.set("model", state.model);
  for (const [key, value] of Object.entries(extra)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, value);
  }
  return params.toString();
}

function targetParams(extra = {}) {
  const target = state.translate;
  const params = new URLSearchParams();
  params.set("owner", target.targetOwner);
  params.set("scope", target.targetScope);
  if (target.targetModel) params.set("model", target.targetModel);
  for (const [key, value] of Object.entries(extra)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, value);
  }
  return params.toString();
}

// ---------------------------------------------------------------------------
// API, auth, and toasts
// ---------------------------------------------------------------------------

async function apiFetch(path, { method = "GET", body = null, timeout = 60000 } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== null) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let response;
  try {
    response = await fetch(`${API}${path}`, {
      method,
      headers,
      body: body === null ? undefined : JSON.stringify(body),
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (error) {
    clearTimeout(timer);
    const failure = new Error(
      error.name === "AbortError"
        ? "The local service took too long to answer."
        : "The local service is not reachable."
    );
    failure.code = error.name === "AbortError" ? "timeout" : "offline";
    throw failure;
  }
  clearTimeout(timer);
  const text = await response.text();
  let payload = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    const failure = new Error(
      payload?.error?.message || `The service returned HTTP ${response.status}.`
    );
    failure.code = payload?.error?.code || "http_error";
    failure.hint = payload?.error?.hint || "";
    failure.validation = payload?.error?.validation || null;
    failure.status = response.status;
    if (response.status === 401) {
      clearToken();
      showAuthGate("That credential is not valid for this ledger.");
    }
    throw failure;
  }
  if (method !== "GET" && isOntologyChanging(path)) {
    state.ontology.validation = null;
    state.ontology.validationError = null;
    state.ontology.validatedAt = null;
    state.ontology.result = null;
  }
  return payload;
}

function isOntologyChanging(path) {
  return (
    path === "/define" ||
    path === "/ingest" ||
    path === "/approve" ||
    path === "/language/act" ||
    path.startsWith("/clarifications/")
  );
}

async function apiText(path, { timeout = 120000 } = {}) {
  const headers = {
    Accept: "text/turtle, application/n-triples, application/rdf+xml, application/ld+json",
  };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let response;
  try {
    response = await fetch(`${API}${path}`, {
      headers,
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (error) {
    clearTimeout(timer);
    const failure = new Error(
      error.name === "AbortError"
        ? "The semantic export took too long."
        : "The local service is not reachable."
    );
    failure.code = error.name === "AbortError" ? "timeout" : "offline";
    throw failure;
  }
  clearTimeout(timer);
  const text = await response.text();
  if (!response.ok) {
    let payload = null;
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
    const failure = new Error(
      payload?.error?.message || `The service returned HTTP ${response.status}.`
    );
    failure.code = payload?.error?.code || "http_error";
    failure.hint = payload?.error?.hint || "";
    if (response.status === 401) {
      clearToken();
      showAuthGate("That credential is not valid for this ledger.");
    }
    throw failure;
  }
  return text;
}

async function fetchHealth() {
  const response = await fetch(`${API}/health`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!response.ok) throw new Error("The local service did not report its health.");
  return response.json();
}

function resetTranslationState() {
  state.translate.targetOwner = "";
  state.translate.targetScope = "human";
  state.translate.targetModel = "";
  state.translate.targetLexicons = [];
  state.translate.text = "";
  state.translate.result = null;
  state.translate.loading = false;
  state.translate.error = null;
  state.translate.lexiconsByOwner = new Map();
}

function showAuthGate(message = "") {
  const gate = $("#auth-gate");
  const error = $("#auth-error");
  // Debounce concurrent 401s so open drafts are not repeatedly wiped.
  if (!gate.hidden) {
    if (message) error.textContent = message;
    return;
  }
  $("#app").hidden = true;
  gate.hidden = false;
  error.textContent = message;
  const input = $("#auth-token");
  if (!input.value) input.value = "";
  requestAnimationFrame(() => input.focus());
}

function hideAuthGate() {
  $("#auth-gate").hidden = true;
  $("#app").hidden = false;
}

function toast(message, type = "info", timeout = 6500) {
  const region = $("#toast-region");
  const item = h(
    "div",
    { class: `toast${type === "error" ? " is-error" : type === "success" ? " is-success" : ""}` },
    h("span", { text: message }),
    h(
      "button",
      { type: "button", "aria-label": "Dismiss notification" },
      svgIcon("close")
    )
  );
  item.querySelector("button").addEventListener("click", () => item.remove());
  region.append(item);
  setTimeout(() => item.remove(), type === "error" ? 10000 : timeout);
}

function errorMessage(error) {
  if (!error) return "Something did not complete.";
  return error.message || String(error);
}

function errorState(error, retryLabel = "Retry") {
  return h(
    "div",
    { class: "empty-state" },
    h("h2", { text: error.code === "offline" ? "The local service is not answering." : "That did not complete." }),
    h("p", { text: errorMessage(error) }),
    error.hint ? h("p", { class: "field-note", text: error.hint }) : null,
    h(
      "div",
      { class: "empty-actions" },
      h(
        "button",
        {
          class: "btn btn-ink",
          type: "button",
          onClick: () => renderRoute(),
        },
        retryLabel
      )
    )
  );
}

async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to the selection fallback.
  }
  const buffer = h("textarea", { class: "copy-buffer", readonly: true });
  buffer.value = text;
  document.body.append(buffer);
  buffer.select();
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  }
  buffer.remove();
  return copied;
}

// ---------------------------------------------------------------------------
// Theme
// ---------------------------------------------------------------------------

function decideTheme() {
  const stored = localStorage.getItem(STORAGE.theme);
  if (stored === "light" || stored === "dark") return stored;
  return "dark";
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem(STORAGE.theme, theme);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "dark" ? "#070b0e" : "#f4f2ec");
  const button = $("#theme-toggle");
  if (button) {
    button.replaceChildren(svgIcon(theme === "dark" ? "sun" : "moon"));
    button.setAttribute("aria-label", theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
}

// ---------------------------------------------------------------------------
// Chrome: owner, scope, model, provider state
// ---------------------------------------------------------------------------

function updateChrome() {
  const ownerSelect = $("#owner-select");
  ownerSelect.replaceChildren();
  if (!state.owners.length) {
    ownerSelect.append(h("option", { value: "", text: "No ledger yet" }));
    ownerSelect.disabled = true;
  } else {
    ownerSelect.disabled = false;
    for (const owner of state.owners) {
      ownerSelect.append(h("option", { value: owner.id, text: owner.label }));
    }
    ownerSelect.append(h("option", { value: "__new__", text: "+ New owner" }));
    ownerSelect.value = state.owner;
  }

  for (const button of document.querySelectorAll(".scope-seg button[data-scope]")) {
    button.setAttribute("aria-pressed", button.dataset.scope === state.scope ? "true" : "false");
    button.disabled = !state.owner;
  }

  const agents = state.lexicons.filter((item) => item.kind === "agent");
  const modelWrap = $("#model-wrap");
  const modelSelect = $("#model-select");
  modelWrap.hidden = state.scope === "human";
  modelSelect.replaceChildren();
  modelSelect.disabled = false;
  if (state.scope === "collated") {
    modelSelect.append(h("option", { value: "", text: "All models" }));
    for (const agent of agents) {
      modelSelect.append(h("option", { value: agent.model, text: agent.model }));
    }
    modelSelect.value = state.model || "";
    if (modelSelect.value !== (state.model || "")) {
      state.model = "";
      modelSelect.value = "";
    }
  } else if (state.scope === "agent") {
    if (agents.length) {
      for (const agent of agents) {
        modelSelect.append(h("option", { value: agent.model, text: agent.model }));
      }
      if (!agents.some((agent) => agent.model === state.model)) {
        state.model = agents[0].model;
      }
      modelSelect.value = state.model;
    } else {
      modelSelect.append(h("option", { value: "", text: "No agent lane yet" }));
      modelSelect.disabled = true;
      state.model = "";
    }
  }

  for (const link of document.querySelectorAll(".rail-link")) {
    if (link.dataset.route === state.route) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  const owner = ownerById(state.owner);
  $("#capture-owner-label").textContent = owner ? owner.label : "this ledger";
  const captureOpen = $("#capture-open");
  const mobileCapture = $("#mobile-capture");
  captureOpen.disabled = !state.owner;
  mobileCapture.disabled = !state.owner;

  const status = state.status;
  const dot = $("#rail-status-dot");
  const railText = $("#rail-status-text");
  dot.className = "status-dot";
  if (status?.models) {
    const embedding = status.models.embedding;
    const chat = status.models.chat;
    if (embedding?.builtin) dot.classList.add("is-builtin");
    if (chat?.error) dot.classList.add("is-offline");
    if (embedding?.builtin) {
      railText.textContent = "hash embedder";
    } else if (embedding?.provider) {
      railText.textContent = chat?.model ? "models ready" : "embedding ready";
    } else {
      railText.textContent = "no provider";
    }
  } else {
    railText.textContent = "checking";
  }
  $("#local-pill").textContent = state.health?.auth_required ? "Local · locked" : "Local";
}

async function loadLexicons() {
  if (!state.owner) {
    state.lexicons = [];
    updateChrome();
    return;
  }
  const payload = await apiFetch(`/lexicons?owner=${encodeURIComponent(state.owner)}`);
  state.lexicons = payload.lexicons || [];
  const agents = state.lexicons.filter((item) => item.kind === "agent");
  if (state.scope === "agent") {
    if (!agents.some((agent) => agent.model === state.model)) {
      state.model = agents[0]?.model || "";
    }
  } else if (state.scope === "collated") {
    if (state.model && !agents.some((agent) => agent.model === state.model)) {
      state.model = "";
    }
  } else {
    state.model = "";
  }
  savePrefs();
  updateChrome();
}

async function refreshStatus() {
  try {
    state.status = await apiFetch("/status");
  } catch (error) {
    if (error.code !== "unauthorized") toast(errorMessage(error), "error");
  }
  updateChrome();
}

async function setOwner(owner) {
  if (!owner || owner === state.owner) return;
  state.owner = owner;
  state.sheet.open && closeSheet();
  state.lexicon.query = "";
  state.lexicon.offset = 0;
  state.lexicon.data = null;
  state.map.zoom = 1;
  state.translate.result = null;
  state.ontology.validation = null;
  state.ontology.validationError = null;
  state.ontology.validatedAt = null;
  state.ontology.result = null;
  state.ontology.queryError = null;
  savePrefs();
  try {
    await loadLexicons();
    renderRoute();
  } catch (error) {
    if (error.code !== "unauthorized") {
      toast(errorMessage(error), "error");
    }
  }
}

async function setScope(scope) {
  if (!["human", "collated", "agent"].includes(scope) || scope === state.scope) return;
  state.scope = scope;
  if (state.sheet.open) closeSheet();
  state.lexicon.query = "";
  state.lexicon.offset = 0;
  state.lexicon.data = null;
  state.map.zoom = 1;
  state.translate.result = null;
  savePrefs();
  try {
    await loadLexicons();
    renderRoute();
  } catch (error) {
    if (error.code !== "unauthorized") toast(errorMessage(error), "error");
  }
}

async function setModel(model) {
  if (model === state.model) return;
  state.model = model;
  if (state.sheet.open) closeSheet();
  state.lexicon.offset = 0;
  state.lexicon.data = null;
  state.map.zoom = 1;
  state.translate.result = null;
  savePrefs();
  renderRoute();
}

// ---------------------------------------------------------------------------
// Boot and routing
// ---------------------------------------------------------------------------

async function init() {
  applyTheme(decideTheme());
  bindStaticEvents();
  await bootstrap();
}

async function bootstrap() {
  state.bootError = null;
  resetTranslationState();
  try {
    state.health = await fetchHealth();
    if (!state.health.auth_required) {
      localStorage.removeItem(STORAGE.token);
    }
    const token = getToken();
    if (state.health.auth_required && !token) {
      showAuthGate();
      return;
    }
    const [status, ownersPayload, me] = await Promise.all([
      apiFetch("/status"),
      apiFetch("/owners"),
      apiFetch("/me"),
    ]);
    state.status = status;
    state.me = me;
    state.owners = ownersPayload.owners || [];
    state.lexicons = [];
    hideAuthGate();
    if (!state.owners.length) {
      state.owner = "";
      state.scope = "human";
      state.model = "";
      state.route = routeFromHash();
      updateChrome();
      renderRoute();
      return;
    }
    let selected = localStorage.getItem(STORAGE.owner) || "";
    if (!state.owners.some((owner) => owner.id === selected)) selected = state.owners[0].id;
    state.owner = selected;
    const storedScope = localStorage.getItem(STORAGE.scope);
    state.scope = ["human", "collated", "agent"].includes(storedScope) ? storedScope : "collated";
    state.model = localStorage.getItem(STORAGE.model) || "";
    await loadLexicons();
    state.route = routeFromHash();
    updateChrome();
    renderRoute();
  } catch (error) {
    if (error.code === "unauthorized") return;
    state.bootError = error;
    hideAuthGate();
    renderRoute();
  }
}

function renderRoute({ preserveSheet = false } = {}) {
  if (!preserveSheet) closeSheet();
  destroyMaps();
  if (!preserveSheet) window.scrollTo({ top: 0, behavior: "auto" });
  state.renderToken += 1;
  state.route = routeFromHash();
  updateChrome();
  if (state.bootError) {
    const view = $("#view");
    view.replaceChildren(errorState(state.bootError));
    return;
  }
  if (!state.owner) {
    renderSetup();
    return;
  }
  if (viewUnavailable()) {
    renderAgentUnavailable();
    return;
  }
  switch (state.route) {
    case "lexicon":
      renderLexicon();
      break;
    case "map":
      renderMap();
      break;
    case "ontology":
      renderOntology();
      break;
    case "translate":
      renderTranslate();
      break;
    case "bridge":
      renderBridge();
      break;
    default:
      renderOverview();
  }
}

function navigate(route) {
  if (route === state.route) {
    renderRoute();
    return;
  }
  location.hash = `#/${route}`;
}

function destroyMaps() {
  for (const view of state.liveMaps) view.destroy();
  state.liveMaps.clear();
  state.map.view = null;
}

function handleHashChange() {
  const route = routeFromHash();
  if (route === state.route) return;
  state.route = route;
  closeSheet();
  renderRoute();
}

// ---------------------------------------------------------------------------
// Generic pieces
// ---------------------------------------------------------------------------

function pageHead({ title, lede, aside = null }) {
  return h(
    "header",
    { class: "page-head" },
    h(
      "div",
      {},
      h("h1", { text: title }),
      lede ? h("p", { class: "lede", text: lede }) : null
    ),
    aside ? h("div", { class: "head-aside" }, aside) : null
  );
}

function pageSkeleton() {
  return h(
    "div",
    { class: "route-skeleton" },
    h("div", { class: "skeleton skeleton-title" }),
    h("div", { class: "skeleton skeleton-copy" }),
    h("div", { class: "skeleton skeleton-panel" })
  );
}

function tableSkeleton(rows = 5) {
  const fragment = document.createDocumentFragment();
  for (let index = 0; index < rows; index += 1) {
    fragment.append(h("div", { class: "skeleton skeleton-row" }));
  }
  return fragment;
}

function emptyState({ title, copy, actions = [], extra = null }) {
  return h(
    "div",
    { class: "empty-state" },
    h("h2", { text: title }),
    h("p", { text: copy }),
    h("div", { class: "empty-actions" }, ...actions),
    extra
  );
}

function syntheticNote() {
  if (!ownerIsSynthetic(state.owner)) return null;
  return h(
    "div",
    { class: "owner-note" },
    h("strong", { text: "Synthetic demonstration. " }),
    document.createTextNode(
      "This owner was seeded as a teaching example. It is not a record of a real person's conversation."
    )
  );
}

function sparkline(points, width = 86, height = 26) {
  const values = (points || []).map((point) => Number(point.count || 0));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "spark");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  svg.setAttribute("aria-hidden", "true");
  if (!values.length) return svg;
  const max = Math.max(1, ...values);
  const padX = 2;
  const padY = 4;
  const step = values.length > 1 ? (width - padX * 2) / (values.length - 1) : 0;
  const coords = values.map((value, index) => {
    const x = padX + index * step;
    const y = height - padY - (value / max) * (height - padY * 2);
    return [x, y];
  });
  const line = coords
    .map(([x, y], index) => `${index === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`)
    .join(" ");
  const area = `${line} L${coords[coords.length - 1][0].toFixed(2)},${height} L${coords[0][0].toFixed(2)},${height} Z`;
  const areaPath = document.createElementNS("http://www.w3.org/2000/svg", "path");
  areaPath.setAttribute("class", "spark-area");
  areaPath.setAttribute("d", area);
  const linePath = document.createElementNS("http://www.w3.org/2000/svg", "path");
  linePath.setAttribute("d", line);
  svg.append(areaPath, linePath);
  return svg;
}

function timelineFigure(points) {
  const days = points || [];
  const total = days.reduce((sum, point) => sum + Number(point.count || 0), 0);
  const peak = days.reduce((best, point) => Math.max(best, Number(point.count || 0)), 0);
  const start = days.length ? formatDay(days[0].day) : "";
  const end = days.length ? formatDay(days[days.length - 1].day) : "";
  const svg = sparkline(days, 430, 68);
  svg.setAttribute("class", "spark timeline-spark");
  const summary = `${numeric(total)} use${total === 1 ? "" : "s"} over ${days.length} days. Peak ${numeric(peak)} in one day.`;
  return h(
    "figure",
    {
      class: "timeline-chart",
      role: "img",
      "aria-label": `Use timeline from ${start} to ${end}: ${summary}`,
    },
    h("div", { class: "timeline-axis" }, h("span", { text: start }), h("span", { text: end })),
    svg,
    h("figcaption", { class: "field-note", text: summary })
  );
}

function codeBlock(text) {
  const copy = h(
    "button",
    { class: "code-copy", type: "button", "aria-label": "Copy code" },
    svgIcon("copy")
  );
  copy.addEventListener("click", async () => {
    const ok = await copyText(text);
    toast(ok ? "Copied." : "Could not copy.", ok ? "success" : "error", 2500);
  });
  return h("div", { class: "code-block" }, h("pre", {}, h("code", { text })), copy);
}

function formatToken(token) {
  return token?.token || "";
}

// ---------------------------------------------------------------------------
// Setup and empty states
// ---------------------------------------------------------------------------

function renderSetup() {
  const view = $("#view");
  const lede =
    "A private dictionary for you and your agents. Keep the meaning of your own words, watch it move, and translate it for someone else.";
  const root = h(
    "div",
    {},
    pageHead({ title: "Start a private lexicon.", lede }),
    h(
      "div",
      { class: "empty-state" },
      h("h2", { text: "Your words are worth keeping." }),
      h(
        "p",
        {
          text:
            "Create an owner for yourself. Every message you add is stored locally with its time, its source, and the definitions it has held.",
        }
      ),
      h(
        "div",
        { class: "empty-split" },
        h(
          "form",
          { class: "owner-create", id: "setup-owner-form" },
          h("span", { class: "edition", text: "Create a ledger" }),
          h("label", { for: "setup-owner-id", text: "Owner id" }),
          h("input", {
            id: "setup-owner-id",
            type: "text",
            maxlength: "64",
            pattern: "[a-z0-9][a-z0-9._-]*",
            placeholder: "alex",
            required: true,
          }),
          h("label", { for: "setup-owner-label", text: "Display name" }),
          h("input", {
            id: "setup-owner-label",
            type: "text",
            maxlength: "80",
            placeholder: "Alex",
          }),
          h("p", { class: "form-error", id: "setup-owner-error", role: "alert" }),
          h(
            "button",
            { class: "btn btn-ink", type: "submit", id: "setup-owner-submit" },
            "Create ledger"
          )
        ),
        h(
          "div",
          { class: "demo-card" },
          h("span", { class: "edition", text: "Look before you write" }),
          h(
            "p",
            {
              text:
                "Load a synthetic lexicon: two people, two agent models, evolving definitions, a moving grid, and a distinction to resolve.",
            }
          ),
          h(
            "button",
            { class: "btn btn-ghost", type: "button", id: "load-demo" },
            "Load synthetic demo"
          ),
          h("p", {
            class: "field-note",
            text: "Synthetic sample data only. You can remove it later with the CLI.",
          })
        )
      )
    )
  );
  view.replaceChildren(root);
  $("#setup-owner-form").addEventListener("submit", submitSetupOwner);
  $("#load-demo").addEventListener("click", loadDemo);
}

async function submitSetupOwner(event) {
  event.preventDefault();
  const id = $("#setup-owner-id").value.trim().toLowerCase();
  const label = $("#setup-owner-label").value.trim();
  const error = $("#setup-owner-error");
  error.textContent = "";
  const button = $("#setup-owner-submit");
  button.disabled = true;
  try {
    const result = await apiFetch("/owners", {
      method: "POST",
      body: { owner: id, label: label || undefined },
    });
    localStorage.setItem(STORAGE.owner, result.owner_id);
    state.owner = result.owner_id;
    await bootstrap();
  } catch (failure) {
    if (failure.code !== "unauthorized") error.textContent = failure.hint || failure.message;
  } finally {
    button.disabled = false;
  }
}

async function loadDemo() {
  const button = $("#load-demo");
  if (!button) return;
  button.disabled = true;
  button.textContent = "Building the demo…";
  try {
    const result = await apiFetch("/demo", {
      method: "POST",
      body: { owner: "demo" },
      timeout: 180000,
    });
    localStorage.setItem(STORAGE.owner, result.owner);
    state.owner = result.owner;
    await bootstrap();
    toast(
      `Demo ready: ${result.observations} observations and ${result.terms} words.`,
      "success"
    );
  } catch (failure) {
    if (failure.code !== "unauthorized") toast(failure.hint || failure.message, "error");
    button.disabled = false;
    button.textContent = "Load synthetic demo";
  }
}

function renderAgentUnavailable() {
  const view = $("#view");
  const root = h(
    "div",
    {},
    pageHead({
      title: "No agent lane yet.",
      lede: "This owner has no separate dictionary from a model. Connect an agent, or switch back to the human or collated view.",
    }),
    emptyState({
      title: "Give a model its own lane.",
      copy:
        "An agent lane is created the first time that model writes an observation. A scoped credential keeps the provenance honest.",
      actions: [
        h(
          "button",
          { class: "btn btn-ink", type: "button", onClick: () => navigate("bridge") },
          "Open the bridge"
        ),
        h(
          "button",
          { class: "btn btn-ghost", type: "button", onClick: () => setScope("human") },
          "Use the human lane"
        ),
      ],
    })
  );
  view.replaceChildren(root);
}

function renderEmptyOwnerView(title) {
  const view = $("#view");
  const owner = ownerLabel(state.owner);
  const root = h(
    "div",
    {},
    pageHead({
      title,
      lede: `${owner} is ready. Add a message or a meaning and the ledger will begin to form.`,
    }),
    emptyState({
      title: "This ledger is still quiet.",
      copy:
        "Capture a sentence in your own words. The local model is optional; explicit meanings and agent-supplied meanings work without it.",
      actions: [
        h(
          "button",
          { class: "btn btn-signal", type: "button", onClick: openCapture },
          "Capture a message"
        ),
        h(
          "a",
          { class: "btn btn-ghost", href: "#/bridge" },
          "Connect an agent"
        ),
      ],
      extra: codeBlock(`atwintology ingest --owner ${state.owner} --text "..."`),
    })
  );
  view.replaceChildren(root);
}

// ---------------------------------------------------------------------------
// Overview
// ---------------------------------------------------------------------------

async function renderOverview() {
  const view = $("#view");
  const token = state.renderToken;
  view.replaceChildren(pageSkeleton());
  try {
    const params = viewParams();
    const [data, grid] = await Promise.all([
      apiFetch(`/overview?${params}`),
      apiFetch(`/grid?${params}`),
    ]);
    if (token !== state.renderToken) return;
    state.overview = data;
    if (!data.counts.terms) {
      renderEmptyOwnerView("The same word. Three meanings.");
      return;
    }
    view.replaceChildren(buildOverview(data, grid));
    const canvas = $("#overview-map-canvas");
    const wrapper = $("#overview-map-wrap");
    if (canvas && wrapper) {
      new SemanticMap({
        canvas,
        wrapper,
        data: grid,
        mode: "mini",
        liveSet: state.liveMaps,
        labelLimit: 220,
        onOpen: openWordSheet,
      });
    }
  } catch (error) {
    if (token !== state.renderToken || error.code === "unauthorized") return;
    view.replaceChildren(errorState(error));
  }
}

function buildOverview(data, grid) {
  const counts = data.counts;
  const lastSeen = data.observations[0]?.observed_at;
  const root = h("div", {});
  if (syntheticNote()) root.append(syntheticNote());
  root.append(
    pageHead({
      title: "The same word. Three meanings.",
      lede:
        "Every word you and your agents use, when you use it, and what it comes to mean. The timestamp is kept; the definition is allowed to move.",
      aside: h(
        "div",
        {},
        h("strong", { text: lastSeen ? "Last evidence" : "Nothing recorded yet" }),
        lastSeen ? formatDateTime(lastSeen) : "—",
        h("br"),
        h("span", { text: `${data.lexicons.length} lane${data.lexicons.length === 1 ? "" : "s"} in this view` })
      ),
    })
  );
  root.append(
    h(
      "div",
      { class: "ledger-strip" },
      metricCell(numeric(counts.terms), "Words"),
      metricCell(numeric(counts.senses), "Senses"),
      metricCell(numeric(counts.observations), "Observations"),
      metricCell(numeric(counts.uses), "Uses"),
      metricCell(numeric(counts.open_clarifications), "Open distinctions")
    )
  );
  root.append(
    h(
      "div",
      { class: "overview-grid" },
      buildMovers(data),
      buildOverviewMapPanel(data, grid)
    )
  );
  root.append(
    h(
      "div",
      { class: "overview-lower" },
      buildClarificationPanel(data.clarifications),
      buildRecentPanel(data.observations)
    )
  );
  return root;
}

function metricCell(value, label) {
  return h(
    "div",
    { class: "ledger-cell" },
    h("strong", { class: "num", text: value }),
    h("span", { class: "meta-label", text: label })
  );
}

function buildMovers(data) {
  const items = data.trending || [];
  const list = h("div", { class: "mover-list" });
  if (!items.length) {
    list.append(
      h("p", {
        class: "distinction-empty",
        text: "No word has moved enough in the last 14 days. Capture another use.",
      })
    );
  } else {
    items.forEach((item, index) => {
      const button = h(
        "button",
        {
          class: "mover",
          type: "button",
          onClick: () => openWordSheet(item.norm),
        },
        h("span", { class: "mover-rank", text: String(index + 1).padStart(2, "0") }),
        h(
          "span",
          { class: "mover-main" },
          h("span", { class: "mover-word", text: item.term }),
          h("span", {
            class: "mover-meta",
            text: `${numeric(item.recent)} recent · ${item.provisional ? "definition pending" : "meaning held"}`,
          })
        ),
        h("span", { class: "mover-spark" }, sparkline(item.activity?.spark, 86, 26)),
        h("span", {
          class: "mover-velocity",
          text: item.prior ? `${Number(item.velocity).toFixed(1)}×` : "new",
        })
      );
      list.append(button);
    });
  }
  return h(
    "section",
    { class: "panel panel-pad", "aria-labelledby": "movers-title" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "movers-title", text: "Moving now" }),
      h("span", { class: "meta-label", text: "last 14 days" })
    ),
    list
  );
}

function buildOverviewMapPanel(data, grid) {
  return h(
    "section",
    { class: "panel map-panel", "aria-labelledby": "overview-map-title" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "overview-map-title", text: "The shape of it" }),
      h(
        "button",
        { class: "panel-link", type: "button", onClick: () => navigate("map") },
        "Open map →"
      )
    ),
    h(
      "div",
      { class: "panel-body" },
      h(
        "div",
        { class: "map-canvas-wrap", id: "overview-map-wrap" },
        h("canvas", {
          class: "map-canvas",
          id: "overview-map-canvas",
          role: "img",
          "aria-label": `Semantic grid with ${grid.count} words in ${grid.width} by ${grid.height} cells.`,
        })
      ),
      h(
        "div",
        { class: "map-meta" },
        h("span", { text: `${grid.width} × ${grid.height} · ${grid.count} words` }),
        h(
          "span",
          { class: "map-legend" },
          h("span", { class: "legend-item" }, h("i", { class: "legend-swatch is-defined" }), "defined"),
          h("span", { class: "legend-item" }, h("i", { class: "legend-swatch is-provisional" }), "pending")
        )
      )
    )
  );
}

function buildClarificationPanel(clarifications) {
  const rows = clarifications || [];
  const body = h("div", { class: "clarification-list" });
  if (!rows.length) {
    body.append(
      h("p", {
        class: "distinction-empty",
        text: "No open distinctions. When two definitions get too close, the ledger will ask which one is which.",
      })
    );
  } else {
    for (const row of rows) body.append(clarificationCard(row));
  }
  return h(
    "section",
    { class: "panel panel-pad", "aria-labelledby": "distinctions-title" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "distinctions-title", text: "Where words need a distinction" }),
      h("span", { class: "meta-label", text: `${rows.length} open` })
    ),
    body
  );
}

function clarificationCard(row) {
  const note = h("input", {
    type: "text",
    maxlength: "500",
    placeholder: "What separates them?",
    "aria-label": "Note describing the difference",
  });
  const error = h("p", { class: "form-error" });
  const buttons = [];
  const submit = async (resolution) => {
    error.textContent = "";
    if (resolution === "different" && !note.value.trim()) {
      error.textContent = "Add a note describing the difference.";
      note.focus();
      return;
    }
    buttons.forEach((button) => (button.disabled = true));
    try {
      await apiFetch(`/clarifications/${row.id}`, {
        method: "POST",
        body: {
          resolution,
          note: resolution === "dismiss" ? undefined : note.value.trim() || undefined,
        },
      });
      toast(
        resolution === "same"
          ? "Marked as equivalent."
          : resolution === "different"
          ? "Recorded as a contrast."
          : "Distinction dismissed.",
        "success"
      );
      renderRoute();
    } catch (failure) {
      if (failure.code !== "unauthorized") {
        error.textContent = failure.hint || failure.message;
        buttons.forEach((button) => (button.disabled = false));
      }
    }
  };
  for (const [label, resolution] of [
    ["Same", "same"],
    ["Different", "different"],
    ["Dismiss", "dismiss"],
  ]) {
    const button = h(
      "button",
      {
        class: `btn ${resolution === "dismiss" ? "btn-quiet" : "btn-ghost"}`,
        type: "button",
        onClick: () => submit(resolution),
      },
      label
    );
    buttons.push(button);
  }
  return h(
    "article",
    { class: "clarification" },
    h("p", { class: "question", text: row.question }),
    h(
      "div",
      { class: "pair-definitions" },
      h(
        "div",
        { class: "pair-definition" },
        h("strong", { text: row.a_term }),
        h("p", { text: row.a_definition || "No definition yet." })
      ),
      h(
        "div",
        { class: "pair-definition" },
        h("strong", { text: row.b_term }),
        h("p", { text: row.b_definition || "No definition yet." })
      )
    ),
    h("div", { class: "clarification-actions" }, note, ...buttons),
    error
  );
}

function buildRecentPanel(observations) {
  const rows = observations || [];
  const list = h("div", { class: "recent-list" });
  if (!rows.length) {
    list.append(h("p", { class: "distinction-empty", text: "Nothing has been recorded in this view." }));
  }
  for (const item of rows) {
    const speaker = h(
      "span",
      { class: `speaker ${item.author_kind === "agent" ? "agent" : ""}` },
      item.author_kind === "agent"
        ? `${item.author_name || "Agent"}${item.model ? ` · ${item.model}` : ""}`
        : "Human"
    );
    list.append(
      h(
        "div",
        { class: "recent-item" },
        h(
          "div",
          { class: "recent-meta" },
          h("span", { text: formatDateTime(item.observed_at) }),
          speaker
        ),
        h("p", { class: "recent-text", text: item.text || "" }),
        item.warnings?.length
          ? h("p", { class: "recent-warning", text: item.warnings.join(" ") })
          : null
      )
    );
  }
  return h(
    "section",
    { class: "panel panel-pad", "aria-labelledby": "recent-title" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "recent-title", text: "Last heard" }),
      h("span", { class: "meta-label", text: `${rows.length} recent` })
    ),
    list
  );
}

// ---------------------------------------------------------------------------
// Lexicon
// ---------------------------------------------------------------------------

function renderLexicon() {
  const view = $("#view");
  const search = h("input", {
    id: "lexicon-search",
    type: "search",
    placeholder: "Search by word or meaning",
    value: state.lexicon.query,
    "aria-label": "Search terms by word or meaning",
  });
  const resultLine = h("span", { class: "pager-label", id: "lexicon-result-line", text: "" });
  const results = h("div", { id: "lexicon-results" });
  const root = h("div", {});
  root.append(
    pageHead({
      title: "Every word, with its history.",
      lede:
        "Search reads both the spelling and the definition. A word with no definition yet is held as provisional, not invented.",
      aside: h(
        "div",
        {},
        h("strong", { text: "What stays" }),
        "Every revision, its timestamp, and the sentence that supported it."
      ),
    })
  );
  root.append(
    h(
      "div",
      { class: "lexicon-tools" },
      h("div", { class: "search-box" }, svgIcon("search"), search),
      h(
        "div",
        { class: "lexicon-sort" },
        h("span", { class: "meta-label", text: "Order" }),
        h(
          "div",
          { class: "sort-seg", role: "group", "aria-label": "Sort terms" },
          ...[
            ["usage", "Usage"],
            ["recent", "Recent"],
            ["alpha", "A–Z"],
          ].map(([value, label]) =>
            h(
              "button",
              {
                type: "button",
                "data-sort": value,
                "aria-pressed": state.lexicon.sort === value ? "true" : "false",
              },
              label
            )
          )
        )
      )
    )
  );
  root.append(resultLine, results);
  view.replaceChildren(root);

  let timer = null;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      state.lexicon.query = search.value.trim();
      state.lexicon.offset = 0;
      loadLexiconResults();
    }, 240);
  });
  for (const button of root.querySelectorAll(".sort-seg button")) {
    button.addEventListener("click", () => {
      state.lexicon.sort = button.dataset.sort;
      state.lexicon.offset = 0;
      for (const sibling of root.querySelectorAll(".sort-seg button")) {
        sibling.setAttribute("aria-pressed", sibling === button ? "true" : "false");
      }
      loadLexiconResults();
    });
  }
  loadLexiconResults();
}

async function loadLexiconResults() {
  const container = $("#lexicon-results");
  const line = $("#lexicon-result-line");
  if (!container) return;
  const token = ++state.lexicon.loadToken;
  container.replaceChildren(tableSkeleton(6));
  line.textContent = "Reading the ledger…";
  const extra = {
    sort: state.lexicon.sort,
    limit: state.lexicon.limit,
    offset: state.lexicon.offset,
  };
  if (state.lexicon.query) extra.q = state.lexicon.query;
  try {
    const data = await apiFetch(`/terms?${viewParams(extra)}`);
    if (token !== state.lexicon.loadToken) return;
    if (!data.items.length && data.total > 0 && state.lexicon.offset > 0) {
      state.lexicon.offset = 0;
      loadLexiconResults();
      return;
    }
    state.lexicon.data = data;
    state.lexicon.offset = data.offset;
    renderLexiconResults(data, container, line);
  } catch (error) {
    if (token !== state.lexicon.loadToken || error.code === "unauthorized") return;
    container.replaceChildren();
    line.textContent = "";
    container.append(errorState(error));
  }
}

function renderLexiconResults(data, container, line) {
  container.replaceChildren();
  const items = data.items || [];
  if (!items.length) {
    if (state.lexicon.query) {
      line.textContent = `No matches for “${state.lexicon.query}”`;
      container.append(
        emptyState({
          title: "No word matches that.",
          copy:
            "The ledger searches the word and its definitions. Try a shorter phrase or capture the word first.",
          actions: [
            h(
              "button",
              {
                class: "btn btn-ink",
                type: "button",
                onClick: () => {
                  state.lexicon.query = "";
                  state.lexicon.offset = 0;
                  const input = $("#lexicon-search");
                  if (input) input.value = "";
                  loadLexiconResults();
                },
              },
              "Clear search"
            ),
          ],
        })
      );
    } else {
      line.textContent = "0 terms";
      container.append(
        emptyState({
          title: "No words yet.",
          copy: "Capture a message and the first words will appear here, with or without a definition.",
          actions: [
            h(
              "button",
              { class: "btn btn-signal", type: "button", onClick: openCapture },
              "Capture a message"
            ),
          ],
        })
      );
    }
    return;
  }
  const start = data.offset + 1;
  const end = data.offset + items.length;
  line.textContent = state.lexicon.query
    ? `Top results for “${state.lexicon.query}”`
    : `${start}–${end} of ${data.total}`;

  const tbody = h("tbody");
  for (const item of items) {
    const provisional = Boolean(item.provisional);
    const approved =
      Boolean(item.approved) &&
      typeof item.approved_definition === "string" &&
      item.approved_definition.trim();
    const effectiveStatus =
      item.effective_status || (approved ? "approved" : "current");
    const shownDefinition =
      item.effective_definition ||
      (approved ? item.approved_definition : item.definition);
    const word = h(
      "button",
      {
        class: "term-link",
        type: "button",
        "aria-label": `Open ${item.term}`,
        onClick: () => openWordSheet(item.norm),
      },
      item.term
    );
    const definitionLead = provisional
      ? h("span", { class: "no-definition", text: "No definition yet." })
      : document.createTextNode(shownDefinition);
    const approvalBadge = provisional
      ? h("span", { class: "provisional-badge", text: "provisional" })
      : h(
          "span",
          {
            class: `provisional-badge${effectiveStatus === "approved" ? " is-approved" : ""}`,
            title:
              approved && effectiveStatus !== "approved"
                ? "An approved baseline is recorded; the current revision is effective."
                : "",
          },
          effectiveStatus === "approved"
            ? `approved${item.approved_stale ? " · newer current" : ""}`
            : effectiveStatus === "proposal"
              ? "proposal"
              : "current"
        );
    tbody.append(
      h(
        "tr",
        {},
        h("td", { class: "word-cell" }, word),
        h(
          "td",
          { class: "definition-cell" },
          definitionLead,
          approvalBadge
        ),
        h(
          "td",
          { class: "source-cell col-source" },
          h(
            "span",
            { class: `source-tag${provisional ? " is-provisional" : ""}` },
            provisional ? "awaiting" : sourceLabel(item.source)
          )
        ),
        h(
          "td",
          { class: "trend-cell col-trend" },
          sparkline(item.activity?.spark, 92, 27)
        ),
        h("td", { class: "usage-cell num", text: numeric(item.usage) }),
        h("td", {
          class: "seen-cell col-seen",
          text: item.last_seen ? formatDate(item.last_seen) : "—",
        })
      )
    );
  }
  const table = h(
    "table",
    { class: "term-table" },
    h("caption", { class: "sr-only", text: `Terms in ${currentOwnerLabel()}` }),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        h("th", { scope: "col", text: "Word" }),
        h("th", { scope: "col", text: "Working definition" }),
        h("th", { scope: "col", class: "col-source", text: "Source" }),
        h("th", { scope: "col", class: "col-trend", text: "Trend" }),
        h("th", { scope: "col", class: "usage-cell", text: "Uses" }),
        h("th", { scope: "col", class: "seen-cell col-seen", text: "Last seen" })
      )
    ),
    tbody
  );
  container.append(h("div", { class: "table-wrap" }, table));
  if (data.total > 0) {
    container.append(
      h(
        "div",
        { class: "pager" },
        h("span", { class: "pager-label", text: `Page ${Math.floor(data.offset / data.limit) + 1}` }),
        h(
          "div",
          { class: "pager-actions" },
          h(
            "button",
            {
              class: "btn btn-ghost",
              type: "button",
              disabled: data.offset <= 0,
              onClick: () => {
                state.lexicon.offset = Math.max(0, data.offset - data.limit);
                loadLexiconResults();
              },
            },
            "Previous"
          ),
          h(
            "button",
            {
              class: "btn btn-ghost",
              type: "button",
              disabled: !data.has_more,
              onClick: () => {
                state.lexicon.offset = data.offset + data.limit;
                loadLexiconResults();
              },
            },
            "Next"
          )
        )
      )
    );
  }
}

// ---------------------------------------------------------------------------
// Semantic map
// ---------------------------------------------------------------------------


const TAXONOMY_COLORS = [
  "#2f6b5e",
  "#a8623b",
  "#5566a8",
  "#8a6d2f",
  "#7a4a73",
  "#3b7f8c",
];

function taxonomyRootId(classes, classId) {
  const byId = new Map((classes || []).map((item) => [item.id, item]));
  let current = byId.get(classId);
  const seen = new Set();
  while (current && current.parent_id != null && !seen.has(current.id)) {
    seen.add(current.id);
    const parent = byId.get(current.parent_id);
    if (!parent) break;
    current = parent;
  }
  return current ? current.id : classId;
}

function taxonomyClassColor(classes, classId) {
  const roots = [
    ...new Set((classes || []).map((item) => taxonomyRootId(classes, item.id))),
  ].sort((a, b) => a - b);
  const root = taxonomyRootId(classes, classId);
  const index = Math.max(0, roots.indexOf(root));
  return TAXONOMY_COLORS[index % TAXONOMY_COLORS.length];
}

class SemanticMap {

  constructor({
    canvas,
    wrapper,
    data,
    mode = "full",
    zoom = 1,
    liveSet = null,
    labelLimit = null,
    showTaxonomy = null,
    onOpen = null,
  }) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.wrapper = wrapper;
    this.data = data;
    this.mode = mode;
    this.zoom = zoom;
    this.liveSet = liveSet;
    this.labelLimit = labelLimit;
    this.showTaxonomy = showTaxonomy !== false && mode === "full";
    this.onOpen = onOpen;
    this.colors = this.readColors();
    this.cellSize = 48;
    this.pad = 24;
    this.logicalWidth = 1;
    this.logicalHeight = 1;
    this.nodeMap = new Map();
    this.topIds = new Set();
    this.topLabels = new Set();
    this.maxUsage = 1;
    this.hoverNode = null;
    this.tooltip = null;
    this.raf = null;
    this.animation = null;
    this.animationT = 1;
    this.destroyed = false;
    this.observer = null;
    this.boundMove = (event) => this.handleMove(event);
    this.boundLeave = () => this.handleLeave();
    this.boundClick = (event) => this.handleClick(event);
    this.build();
    this.bind();
    this.layout();
    this.draw();
    if (liveSet) liveSet.add(this);
  }

  readColors() {
    const styles = getComputedStyle(document.documentElement);
    const value = (name) => styles.getPropertyValue(name).trim();
    return {
      paper: value("--paper"),
      paper2: value("--paper-2"),
      ink: value("--ink"),
      ink2: value("--ink-2"),
      ink3: value("--ink-3"),
      rule: value("--rule"),
      ruleSoft: value("--rule-soft"),
      leaf: value("--leaf"),
      signal: value("--signal"),
      serif: value("--serif"),
      sans: value("--sans"),
    };
  }

  build() {
    this.nodeMap = new Map();
    this.topIds = new Set();
    this.topLabels = new Set();
    const nodes = this.data.nodes || [];
    this.maxUsage = Math.max(1, ...nodes.map((node) => Number(node.usage || 0)));
    const sorted = [...nodes].sort((a, b) => Number(b.usage || 0) - Number(a.usage || 0));
    for (const node of sorted.slice(0, 5)) this.topIds.add(node.id);
    const limit = this.mode === "mini" ? this.labelLimit || 220 : this.labelLimit;
    if (limit) {
      for (const node of sorted.slice(0, limit)) this.topLabels.add(node.id);
    }
    for (const node of nodes) {
      this.nodeMap.set(`${node.column},${node.row}`, node);
    }
    this.canvas.setAttribute(
      "aria-label",
      `Semantic grid with ${nodes.length} words in ${this.data.width} by ${this.data.height} cells.`
    );
    if (!this.tooltip) {
      this.tooltip = h("div", { class: "map-tooltip", role: "status" });
      document.body.append(this.tooltip);
    }
  }

  bind() {
    this.canvas.addEventListener("pointermove", this.boundMove);
    this.canvas.addEventListener("pointerleave", this.boundLeave);
    this.canvas.addEventListener("click", this.boundClick);
    if (this.mode === "mini") {
      this.observer = new ResizeObserver(() => {
        if (!this.destroyed) {
          this.layout();
          this.draw();
        }
      });
      this.observer.observe(this.wrapper);
      window.addEventListener("resize", this.boundLeave);
    }
  }

  readCellSize() {
    if (this.mode === "mini") {
      const available = this.wrapper.clientWidth || 620;
      this.pad = 10;
      return Math.max(6, (available - this.pad * 2) / Math.max(1, this.data.width));
    }
    const maxDim = Math.max(this.data.width, this.data.height);
    let cell = 64;
    if (maxDim > 16) cell = 52;
    if (maxDim > 22) cell = 42;
    if (maxDim > 30) cell = 34;
    if (maxDim > 44) cell = 28;
    this.pad = 26;
    return cell;
  }

  layout() {
    this.cellSize = this.readCellSize();
    this.logicalWidth = Math.max(1, this.data.width * this.cellSize + this.pad * 2);
    this.logicalHeight = Math.max(1, this.data.height * this.cellSize + this.pad * 2);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    let scale = dpr;
    if (this.mode === "full") {
      const cssWidth = this.logicalWidth * this.zoom;
      const cssHeight = this.logicalHeight * this.zoom;
      scale = dpr * this.zoom;
      const maxSide = Math.max(this.logicalWidth, this.logicalHeight) * scale;
      if (maxSide > 8192) scale = (8192 / Math.max(this.logicalWidth, this.logicalHeight));
      this.canvas.style.width = `${cssWidth}px`;
      this.canvas.style.height = `${cssHeight}px`;
      this.canvas.width = Math.max(1, Math.round(this.logicalWidth * scale));
      this.canvas.height = Math.max(1, Math.round(this.logicalHeight * scale));
    } else {
      this.canvas.style.width = "100%";
      this.canvas.style.height = "auto";
      this.canvas.width = Math.max(1, Math.round(this.logicalWidth * scale));
      this.canvas.height = Math.max(1, Math.round(this.logicalHeight * scale));
    }
    this.ctx.setTransform(scale, 0, 0, scale, 0, 0);
    this.buildTaxonomy();
  }

  buildTaxonomy() {
    this.classes = this.data.taxonomy || [];
    this.classById = new Map(this.classes.map((item) => [item.id, item]));
    this.classChildren = new Map();
    for (const item of this.classes) {
      if (item.parent_id == null) continue;
      if (!this.classChildren.has(item.parent_id)) this.classChildren.set(item.parent_id, []);
      this.classChildren.get(item.parent_id).push(item.id);
    }
    this.nodesById = new Map((this.data.nodes || []).map((node) => [node.id, node]));
    this.directClassMembers = new Map();
    for (const node of this.data.nodes || []) {
      for (const classId of node.class_ids || []) {
        if (!this.directClassMembers.has(classId)) this.directClassMembers.set(classId, new Set());
        this.directClassMembers.get(classId).add(node.id);
      }
    }
    const memo = new Map();
    const collect = (classId) => {
      if (memo.has(classId)) return memo.get(classId);
      const members = new Set(this.directClassMembers.get(classId) || []);
      for (const childId of this.classChildren.get(classId) || []) {
        for (const id of collect(childId)) members.add(id);
      }
      memo.set(classId, members);
      return members;
    };
    this.hubByClass = new Map();
    this.nodesById.forEach((node) => {
      for (const classId of node.class_ids || []) collect(classId);
    });
    for (const item of this.classes) {
      const members = collect(item.id);
      if (!members.size) continue;
      let sx = 0;
      let sy = 0;
      let count = 0;
      for (const nodeId of members) {
        const node = this.nodesById.get(nodeId);
        if (!node) continue;
        const position = this.nodePosition(node);
        sx += position.x + this.cellSize / 2;
        sy += position.y + this.cellSize / 2;
        count += 1;
      }
      if (!count) continue;
      const hub = {
        x: sx / count,
        y: sy / count,
        color: taxonomyClassColor(this.classes, item.id),
        class: item,
        members,
        direct: this.directClassMembers.get(item.id) || new Set(),
      };
      if (members.size === 1) {
        hub.x += this.cellSize * 0.3;
        hub.y -= this.cellSize * 0.3;
      }
      this.hubByClass.set(item.id, hub);
    }
  }

  setShowTaxonomy(show) {
    this.showTaxonomy = Boolean(show) && this.mode === "full";
    this.draw();
  }

  drawRope(ctx, x1, y1, x2, y2, bend) {
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const length = Math.hypot(dx, dy) || 1;
    const cx = mx + (-dy / length) * bend;
    const cy = my + (dx / length) * bend;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.quadraticCurveTo(cx, cy, x2, y2);
    ctx.stroke();
  }

  drawTaxonomy(ctx) {
    if (!this.showTaxonomy || !this.hubByClass?.size) return;
    const colors = this.colors;
    ctx.save();
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    for (const hub of this.hubByClass.values()) {
      const parent = hub.class.parent_id != null ? this.hubByClass.get(hub.class.parent_id) : null;
      if (!parent) continue;
      ctx.globalAlpha = 0.32;
      ctx.strokeStyle = hub.color;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      this.drawRope(ctx, hub.x, hub.y, parent.x, parent.y, 8);
    }
    ctx.setLineDash([]);
    for (const hub of this.hubByClass.values()) {
      ctx.globalAlpha = 0.28;
      ctx.strokeStyle = hub.color;
      ctx.lineWidth = 1;
      for (const nodeId of hub.direct) {
        const node = this.nodesById.get(nodeId);
        if (!node) continue;
        const position = this.nodePosition(node);
        this.drawRope(
          ctx,
          position.x + this.cellSize / 2,
          position.y + this.cellSize / 2,
          hub.x,
          hub.y,
          Math.min(16, this.cellSize * 0.14)
        );
      }
    }
    ctx.setLineDash([]);
    for (const hub of this.hubByClass.values()) {
      ctx.globalAlpha = 0.92;
      ctx.fillStyle = hub.color;
      ctx.beginPath();
      ctx.arc(hub.x, hub.y, Math.max(3.5, this.cellSize * 0.075), 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 0.9;
      ctx.strokeStyle = colors.paper;
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
    ctx.restore();
  }

  draw() {
    const ctx = this.ctx;
    const colors = this.colors;
    ctx.clearRect(0, 0, this.logicalWidth, this.logicalHeight);
    ctx.fillStyle = colors.paper;
    ctx.fillRect(0, 0, this.logicalWidth, this.logicalHeight);
    const fontPx = Math.max(
      8,
      Math.min(this.mode === "mini" ? 11 : 13, this.cellSize * 0.23)
    );
    const fontFamily = colors.serif || "Georgia, serif";
    for (let row = 0; row < this.data.height; row += 1) {
      for (let column = 0; column < this.data.width; column += 1) {
        const x = this.pad + column * this.cellSize;
        const y = this.pad + row * this.cellSize;
        ctx.lineWidth = 1;
        ctx.strokeStyle = colors.ruleSoft;
        ctx.strokeRect(x + 0.5, y + 0.5, this.cellSize - 1, this.cellSize - 1);
      }
    }
    const nodes = [...this.nodeMap.values()];
    for (const node of nodes) {
      const { x, y } = this.nodePosition(node);
      const intensity = Math.log1p(Number(node.usage || 0)) / Math.log1p(this.maxUsage);
      if (node.provisional) {
        ctx.fillStyle = colors.paper2;
      } else {
        ctx.fillStyle = rgba(colors.leaf, 0.13 + intensity * 0.26);
      }
      ctx.fillRect(x, y, this.cellSize, this.cellSize);
      if (!node.provisional) {
        ctx.lineWidth = this.topIds.has(node.id) ? 2 : 1;
        ctx.strokeStyle = this.topIds.has(node.id) ? colors.signal : colors.rule;
        ctx.strokeRect(
          x + (this.topIds.has(node.id) ? 1 : 0.5),
          y + (this.topIds.has(node.id) ? 1 : 0.5),
          this.cellSize - (this.topIds.has(node.id) ? 2 : 1),
          this.cellSize - (this.topIds.has(node.id) ? 2 : 1)
        );
      } else {
        ctx.save();
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.strokeStyle = colors.ink3;
        ctx.strokeRect(x + 0.5, y + 0.5, this.cellSize - 1, this.cellSize - 1);
        ctx.restore();
      }
    }
    if (this.showTaxonomy) this.drawTaxonomy(ctx);
    for (const node of nodes) {
      if (this.labelLimit && !this.topLabels.has(node.id)) continue;
      const { x, y } = this.nodePosition(node);
      ctx.save();
      ctx.font = `${fontPx}px ${fontFamily}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = node.provisional ? colors.ink3 : colors.ink;
      const label = this.fitLabel(String(node.term || ""), this.cellSize - 8);
      ctx.fillText(label, x + this.cellSize / 2, y + this.cellSize / 2 + 0.5);
      ctx.restore();
    }
    if (this.hoverNode) {
      const { x, y } = this.nodePosition(this.hoverNode);
      ctx.save();
      ctx.lineWidth = 2;
      ctx.strokeStyle = colors.leaf;
      ctx.strokeRect(x + 1, y + 1, this.cellSize - 2, this.cellSize - 2);
      ctx.restore();
    }
  }

  fitLabel(text, maxWidth) {
    if (this.ctx.measureText(text).width <= maxWidth) return text;
    let result = text;
    while (result.length > 1 && this.ctx.measureText(`${result}…`).width > maxWidth) {
      result = result.slice(0, -1);
    }
    return `${result}…`;
  }

  nodeFromEvent(event) {
    const rect = this.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const x = ((event.clientX - rect.left) / rect.width) * this.logicalWidth;
    const y = ((event.clientY - rect.top) / rect.height) * this.logicalHeight;
    const column = Math.floor((x - this.pad) / this.cellSize);
    const row = Math.floor((y - this.pad) / this.cellSize);
    if (column < 0 || row < 0 || column >= this.data.width || row >= this.data.height) return null;
    return this.nodeMap.get(`${column},${row}`) || null;
  }

  handleMove(event) {
    const node = this.nodeFromEvent(event);
    if ((node?.id || null) === (this.hoverNode?.id || null)) {
      if (node) this.positionTooltip(event);
      return;
    }
    this.hoverNode = node || null;
    this.draw();
    if (node) {
      const classPaths = (node.class_ids || [])
        .map((classId) => this.classById?.get(classId)?.path?.join(" › "))
        .filter(Boolean);
      this.tooltip.replaceChildren(
        h("strong", { text: node.term }),
        h("span", {
          text: node.provisional
            ? "No definition yet."
            : node.effective_definition || node.approved_definition || node.definition || "No definition yet.",
        }),
        ...(classPaths.length
          ? [h("small", { text: `Class: ${classPaths.join(" · ")}` })]
          : []),
        h("small", { text: `${numeric(node.usage)} uses · ${node.lexicons?.length || 1} lane${(node.lexicons?.length || 1) === 1 ? "" : "s"}` })
      );
      this.tooltip.classList.add("is-visible");
      this.positionTooltip(event);
    } else {
      this.tooltip.classList.remove("is-visible");
    }
  }

  positionTooltip(event) {
    const padding = 12;
    const width = this.tooltip.offsetWidth || 240;
    const height = this.tooltip.offsetHeight || 96;
    let left = event.clientX + 14;
    let top = event.clientY + 14;
    if (left + width > window.innerWidth - padding) left = event.clientX - width - 14;
    if (top + height > window.innerHeight - padding) top = event.clientY - height - 14;
    this.tooltip.style.left = `${Math.max(padding, left)}px`;
    this.tooltip.style.top = `${Math.max(padding, top)}px`;
  }

  handleLeave() {
    this.hoverNode = null;
    this.draw();
    this.tooltip?.classList.remove("is-visible");
  }

  handleClick(event) {
    const node = this.nodeFromEvent(event);
    if (node && this.onOpen) this.onOpen(node.norm);
  }

  setZoom(zoom) {
    if (this.mode !== "full") return;
    this.zoom = Math.max(1, Math.min(4, Number(zoom) || 1));
    this.layout();
    this.draw();
  }

  setData(data) {
    const previous =
      this.mode === "full" && this.data?.nodes?.length
        ? new Map(
            this.data.nodes.map((node) => [
              node.id,
              { column: node.column, row: node.row },
            ])
          )
        : null;
    this.data = data;
    this.hoverNode = null;
    this.build();
    this.layout();
    if (previous) this.startAnimation(previous);
    this.draw();
    this.tooltip?.classList.remove("is-visible");
  }

  startAnimation(previous) {
    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceMotion) {
      this.animation = null;
      this.animationT = 1;
      return;
    }
    const positions = new Map();
    let moved = false;
    for (const node of this.data.nodes || []) {
      const before = previous.get(node.id);
      if (!before) continue;
      if (before.column !== node.column || before.row !== node.row) {
        positions.set(node.id, before);
        moved = true;
      }
    }
    if (!moved) return;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.animation = { positions };
    this.animationT = 0;
    const started = performance.now();
    const duration = 560;
    const tick = (now) => {
      if (this.destroyed) return;
      const progress = Math.min(1, (now - started) / duration);
      this.animationT = progress;
      this.draw();
      if (progress < 1) {
        this.raf = requestAnimationFrame(tick);
      } else {
        this.raf = null;
        this.animationT = 1;
        this.animation = null;
        this.draw();
      }
    };
    this.raf = requestAnimationFrame(tick);
  }

  nodePosition(node) {
    const before = this.animation?.positions.get(node.id);
    if (!before) {
      return {
        x: this.pad + node.column * this.cellSize,
        y: this.pad + node.row * this.cellSize,
      };
    }
    const eased = 1 - Math.pow(1 - Math.min(1, this.animationT), 3);
    const column = before.column + (node.column - before.column) * eased;
    const row = before.row + (node.row - before.row) * eased;
    return {
      x: this.pad + column * this.cellSize,
      y: this.pad + row * this.cellSize,
    };
  }

  refresh() {
    this.colors = this.readColors();
    this.layout();
    this.draw();
  }

  destroy() {
    this.destroyed = true;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.animation = null;
    this.canvas.removeEventListener("pointermove", this.boundMove);
    this.canvas.removeEventListener("pointerleave", this.boundLeave);
    this.canvas.removeEventListener("click", this.boundClick);
    if (this.observer) this.observer.disconnect();
    if (this.mode === "mini") window.removeEventListener("resize", this.boundLeave);
    this.tooltip?.remove();
    if (this.liveSet) this.liveSet.delete(this);
  }
}

function rgba(hex, alpha) {
  const value = String(hex || "").replace("#", "").trim();
  let r = 0;
  let g = 0;
  let b = 0;
  if (value.length === 3) {
    r = parseInt(value[0] + value[0], 16);
    g = parseInt(value[1] + value[1], 16);
    b = parseInt(value[2] + value[2], 16);
  } else if (value.length >= 6) {
    r = parseInt(value.slice(0, 2), 16);
    g = parseInt(value.slice(2, 4), 16);
    b = parseInt(value.slice(4, 6), 16);
  }
  if ([r, g, b].some((channel) => Number.isNaN(channel))) return `rgba(100,120,100,${alpha})`;
  return `rgba(${r},${g},${b},${alpha})`;
}

function cellList(data) {
  return h(
    "div",
    { class: "cell-list", id: "map-cell-list" },
    ...data.nodes
      .slice()
      .sort((a, b) => Number(b.usage || 0) - Number(a.usage || 0))
      .map((node) =>
        h(
          "button",
          {
            type: "button",
            title: node.provisional
              ? "No definition yet."
              : node.effective_definition || node.approved_definition || node.definition,
            onClick: () => openWordSheet(node.norm),
          },
          node.term
        )
      )
  );
}

function downloadText(filename, text, type) {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const link = h("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ontologyShort(value) {
  return String(value || "").slice(0, 16);
}

function ontologyLocal(iri) {
  return String(iri || "").split("#").pop().split("/").pop();
}

function ontologyClassMapping(item) {
  const tables = [...new Set((item.mapped_by || []).map((entry) => entry.table))];
  if (tables.length) return tables.join(", ");
  const iri = String(item.iri || "");
  if (iri.endsWith("#HumanLexicon") || iri.endsWith("#AgentLexicon")) {
    return "OWL hasValue inference";
  }
  return "—";
}

async function renderOntology() {
  const view = $("#view");
  const token = state.renderToken;
  const loadToken = ++state.ontology.loadToken;
  const head = pageHead({
    title: "Semantics",
    lede:
      "The written meaning layer behind the words: RDF facts, OWL rules, SHACL checks, and the mapping back to SQLite.",
    aside: h(
      "div",
      {},
      h("strong", { text: "Read-only graph" }),
      "T-Box + on-demand A-Box",
      h("br"),
      h("span", { text: "open standards, not a private engine" })
    ),
  });
  view.replaceChildren(head, pageSkeleton());
  try {
    const data = await apiFetch(`/ontology?owner=${encodeURIComponent(state.owner)}`, {
      timeout: 60000,
    });
    if (token !== state.renderToken || loadToken !== state.ontology.loadToken) return;
    state.ontology.data = data;
    state.ontology.error = null;
    if (data.enabled === false) {
      view.replaceChildren(head, buildSemanticsUnavailable(data));
      return;
    }
    view.replaceChildren(buildOntologyPage(state.ontology.data));
  } catch (error) {
    if (
      token !== state.renderToken ||
      loadToken !== state.ontology.loadToken ||
      error.code === "unauthorized"
    ) {
      return;
    }
    state.ontology.error = error;
    view.replaceChildren(head, errorState(error, "Retry"));
  }
}

function buildSemanticsUnavailable(data) {
  return h(
    "section",
    { class: "panel panel-pad" },
    h("div", { class: "panel-head" }, h("h2", { text: "Semantic layer not installed" })),
    h("p", {
      text:
        "The core lexicon and the MCP tools work without the semantic extra. " +
        "Install it to use OWL-RL, SHACL, SPARQL, exports and validation receipts.",
    }),
    h(
      "div",
      { class: "code-block" },
      h("pre", { text: data.install || "pip install 'atwintology[semantics]'" })
    ),
    h("p", {
      class: "field-note",
      text: data.reason || "The optional semantic dependencies are not available.",
    }),
  );
}

function buildValidationPanel() {
  const ontology = state.ontology;
  const validation = ontology.validation;
  const nodes = [
    h(
      "div",
      { class: "panel-head" },
      h("h2", { text: "Closed-world check" }),
      h("span", { class: "meta-label", text: "SHACL + OWL-RL" })
    ),
  ];
  if (ontology.validationError) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: `The check could not complete: ${ontology.validationError.hint || ontology.validationError.message}`,
      })
    );
    return h("section", { class: "panel panel-pad" }, ...nodes);
  }
  if (!validation) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: "No check has run in this session. Validation materializes the owner's graph and runs SHACL plus OWL-RL; run it when you want the current report.",
      }),
      h(
        "div",
        { class: "ontology-actions" },
        h(
          "button",
          {
            class: "btn btn-ink",
            type: "button",
            onClick: () => runOntologyValidation(),
          },
          "Run check"
        )
      )
    );
    return h("section", { class: "panel panel-pad" }, ...nodes);
  }
  const owl = validation.owl || {};
  nodes.push(
    h(
      "div",
      { class: "sense-meta" },
      h("span", {
        class: `chip${validation.conforms ? " is-approved" : " is-warning"}`,
        text: validation.conforms ? "conforms" : "does not conform",
      }),
      h("span", {
        class: "chip",
        text: `${numeric(validation.shacl_result_count)} SHACL result${validation.shacl_result_count === 1 ? "" : "s"}`,
      }),
      h("span", {
        class: `chip${owl.consistent ? "" : " is-warning"}`,
        text: owl.consistent ? "OWL consistent" : "OWL inconsistent",
      }),
      h("span", {
        class: "chip",
        text: `${numeric(validation.dangling_count)} dangling reference${validation.dangling_count === 1 ? "" : "s"}`,
      })
    )
  );
  nodes.push(
    h("p", {
      class: "field-note",
      text: `Graph ${ontologyShort(validation.digest)} · ${numeric(validation.triples)} triples · checked ${formatDateTime(ontology.validatedAt || Date.now())}. SHACL ${validation.shacl_conforms ? "passed" : "failed"}; the OWL-RL reasoner added ${numeric(owl.inferred_triples || 0)} triples.`,
    })
  );
  if (validation.conforms) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: "No SHACL violations, no OWL contradictions, and no dangling mapping references.",
      })
    );
  }
  if (validation.results?.length) {
    nodes.push(
      h(
        "div",
        { class: "ontology-rules" },
        ...validation.results.slice(0, 12).map((result) =>
          h(
            "div",
            { class: "ontology-rule" },
            h(
              "p",
              {},
              h("strong", { text: ontologyLocal(result.focus) }),
              " ",
              h("code", { text: ontologyLocal(result.path) || "—" })
            ),
            h("p", { class: "field-note", text: result.message || result.constraint || "SHACL violation" })
          )
        )
      )
    );
  }
  if (owl.contradictions?.length) {
    nodes.push(
      h("p", { class: "field-note", text: "OWL contradictions:" }),
      ...owl.contradictions.slice(0, 6).map((item) =>
        h("p", {
          class: "field-note",
          text: `${ontologyLocal(item.iri)} is typed ${(item.types || []).map(ontologyLocal).join(" and ")} (${item.rule}).`,
        })
      )
    );
  }
  if (owl.inferred_same_as_count) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: `OWL inferred ${numeric(owl.inferred_same_as_count)} owl:sameAs link${owl.inferred_same_as_count === 1 ? "" : "s"} from functional properties. They are reported, never used to merge two people's lanes or two terms.`,
      })
    );
  }
  if (validation.dangling?.length) {
    nodes.push(
      h(
        "div",
        { class: "ontology-rules" },
        ...validation.dangling.slice(0, 6).map((item) =>
          h("p", {
            class: "field-note",
            text: `${item.map} → ${ontologyLocal(item.parent)} missing for ${ontologyLocal(item.subject)} (${ontologyLocal(item.predicate)}).`,
          })
        )
      )
    );
  }
  return h("section", { class: "panel panel-pad" }, ...nodes);
}

function buildQueryResult() {
  const ontology = state.ontology;
  if (ontology.queryError) {
    return h("p", {
      class: "field-note",
      text: ontology.queryError.hint || ontology.queryError.message,
    });
  }
  const result = ontology.result;
  if (!result) {
    return h("p", {
      class: "field-note",
      text: "No query has been run in this session. Prefixes atw, skos, rdf, rdfs, owl, xsd, schema and prov are bound.",
    });
  }
  const columns = result.columns || [];
  const rows = result.rows || [];
  const nodes = [
    h("p", {
      class: "field-note",
      text: `${numeric(result.row_count)} row${result.row_count === 1 ? "" : "s"}${result.truncated ? " · limit hit" : ""} · inference ${result.inferred ? "on" : "off"} · ${numeric(result.inferred_triples || 0)} inferred triples · graph ${ontologyShort(result.digest)}`,
    }),
  ];
  const contradictions = result.contradictions || [];
  const warnings = result.warnings || [];
  if (contradictions.length || warnings.length) {
    nodes.push(
      h(
        "div",
        { class: "sense-meta" },
        warnings.length
          ? h("span", {
              class: "chip is-warning",
              text: `${warnings.length} inferred owl:sameAs`,
            })
          : null,
        contradictions.length
          ? h("span", {
              class: "chip is-warning",
              text: `${contradictions.length} contradiction${contradictions.length === 1 ? "" : "s"}`,
            })
          : null
      )
    );
  }
  for (const item of contradictions.slice(0, 5)) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: `Contradiction: ${ontologyLocal(item.iri)} is typed ${(item.types || []).map(ontologyLocal).join(" and ")} (${item.rule}).`,
      })
    );
  }
  for (const warning of warnings.slice(0, 5)) {
    nodes.push(
      h("p", {
        class: "field-note",
        text: `Inferred owl:sameAs: ${ontologyLocal(warning.from)} ≡ ${ontologyLocal(warning.to)} (reported, not merged).`,
      })
    );
  }
  if (!columns.length || !rows.length) {
    nodes.push(h("p", { class: "field-note", text: "The query returned no rows." }));
    return h("div", {}, ...nodes);
  }
  const table = h(
    "table",
    { class: "term-table" },
    h("caption", { class: "sr-only", text: "SPARQL query results" }),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        ...columns.map((column) => h("th", { scope: "col", text: column }))
      )
    ),
    h(
      "tbody",
      {},
      ...rows.map((row) =>
        h(
          "tr",
          {},
          ...columns.map((column) => {
            const value = row[column];
            return h("td", {
              title: value ?? "",
              text: value === null || value === undefined ? "—" : truncate(String(value), 240),
            });
          })
        )
      )
    )
  );
  nodes.push(h("div", { class: "table-wrap" }, table));
  return h("div", {}, ...nodes);
}

function buildOntologyPage(data) {
  const classes = data.classes || [];
  const properties = data.properties || [];
  const rules = data.rules || [];
  const root = h("div", { class: "ontology-page" });
  root.append(
    pageHead({
      title: "Semantics",
      lede:
        "The written meaning layer behind the words: RDF facts, OWL rules, SHACL checks, and the mapping back to SQLite.",
      aside: h(
        "div",
        {},
        h("strong", { text: "Built on written rules" }),
        "RDF facts · RDFS kinds · OWL rules",
        h("br"),
        h("span", { text: "SHACL checks · R2RML mapping" })
      ),
    })
  );
  root.append(
    h(
      "div",
      { class: "ledger-strip" },
      metricCell(String(classes.length), "Classes"),
      metricCell(String(properties.length), "Properties"),
      metricCell(String(rules.length), "SHACL rules"),
      metricCell(String((data.reused_classes || []).length), "Reused vocabularies")
    )
  );
  const written = h(
    "section",
    { class: "panel panel-pad" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { text: "The written layer" }),
      h("span", { class: "meta-label", text: "T-Box · shapes · mapping" })
    ),
    h(
      "div",
      { class: "ontology-facts" },
      h("div", {}, h("span", { class: "meta-label", text: "Namespace" }), h("code", { text: data.vocabulary })),
      h("div", {}, h("span", { class: "meta-label", text: "Instance IRIs" }), h("code", { text: data.iri_base })),
      h("div", {}, h("span", { class: "meta-label", text: "T-Box digest" }), h("code", { text: `sha256 ${ontologyShort(data.tbox_digest)}` })),
      h("div", {}, h("span", { class: "meta-label", text: "Shapes digest" }), h("code", { text: `sha256 ${ontologyShort(data.shapes_digest)}` })),
      h("div", {}, h("span", { class: "meta-label", text: "Mapping digest" }), h("code", { text: `sha256 ${ontologyShort(data.mapping_digest)}` }))
    ),
    h("p", { class: "field-note", text: data.materialization }),
    h("p", {
      class: "field-note",
      text: "Write the meaning down in open standards, reason over it, check it closed-world, and map every class back to the table where its data lives. The graph is read from SQLite on demand; the store of record is unchanged.",
    }),
    h(
      "div",
      { class: "ontology-actions" },
      h(
        "button",
        {
          class: "btn btn-ink",
          type: "button",
          onClick: () => runOntologyValidation(),
        },
        state.ontology.validation || state.ontology.validationError
          ? "Re-run check"
          : "Run check"
      ),
      h(
        "button",
        {
          class: "btn btn-ghost",
          type: "button",
          onClick: (event) => downloadOntology("turtle", event.currentTarget),
        },
        "Download Turtle"
      ),
      h(
        "button",
        {
          class: "btn btn-ghost",
          type: "button",
          onClick: (event) => downloadMapping(event.currentTarget),
        },
        "Download R2RML"
      )
    )
  );
  root.append(h("div", { class: "overview-grid" }, written, buildValidationPanel()));
  const classTable = h(
    "table",
    { class: "term-table ontology-class-table" },
    h("caption", { class: "sr-only", text: "Classes and their mappings" }),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        h("th", { scope: "col", text: "Class" }),
        h("th", { scope: "col", text: "Instances" }),
        h("th", { scope: "col", text: "Mapped by" })
      )
    ),
    h(
      "tbody",
      {},
      ...classes.map((item) =>
        h(
          "tr",
          {},
          h(
            "td",
            {},
            h("strong", { text: item.label }),
            h("br"),
            h("code", { class: "ontology-iri", text: item.iri })
          ),
          h("td", { class: "num", text: numeric(item.count ?? 0) }),
          h("td", { text: ontologyClassMapping(item) })
        )
      )
    )
  );
  const classPanel = h(
    "section",
    { class: "panel panel-pad" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { text: "Classes and mappings" }),
      h("span", { class: "meta-label", text: `${classes.length} classes` })
    ),
    h("p", {
      class: "field-note",
      text: "HumanLexicon and AgentLexicon are inferred by OWL from atw:kind; the other classes come from tables or the v_sense_index view. The mapping table is the only address book.",
    }),
    h("div", { class: "table-wrap" }, classTable)
  );
  const ruleItems = rules.map((rule) =>
    h(
      "div",
      { class: "ontology-rule" },
      h(
        "p",
        {},
        h("strong", { text: ontologyLocal(rule.shape) }),
        " · target ",
        h("code", { text: ontologyLocal(rule.target) })
      ),
      ...(rule.messages || []).map((message) =>
        h("p", { class: "field-note", text: message })
      )
    )
  );
  const rulesPanel = h(
    "section",
    { class: "panel panel-pad" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { text: "SHACL rules" }),
      h("span", { class: "meta-label", text: `${rules.length} shapes` })
    ),
    h(
      "div",
      { class: "ontology-rules" },
      ...(ruleItems.length
        ? ruleItems
        : [h("p", { class: "field-note", text: "No SHACL shapes are loaded." })])
    )
  );
  root.append(h("div", { class: "overview-lower" }, classPanel, rulesPanel));

  const textarea = h("textarea", {
    id: "ontology-query",
    rows: "9",
    spellcheck: "false",
    "aria-label": "SPARQL query",
    onInput: (event) => {
      state.ontology.query = event.target.value;
    },
  });
  textarea.value = state.ontology.query;
  const limitInput = h("input", {
    id: "ontology-limit",
    type: "number",
    min: "1",
    max: "1000",
    value: "200",
  });
  const inferInput = h("input", { id: "ontology-infer", type: "checkbox", checked: true });
  const form = h(
    "form",
    {
      class: "query-form",
      onSubmit: (event) => {
        event.preventDefault();
        state.ontology.query = textarea.value;
        state.ontology.queryError = null;
        const button = event.currentTarget.querySelector('button[type="submit"]');
        runOntologyQuery(textarea.value, limitInput.value, inferInput.checked, button);
      },
    },
    textarea,
    h(
      "div",
      { class: "ontology-actions" },
      h(
        "label",
        { for: "ontology-limit", class: "field-note" },
        "Row limit ",
        limitInput
      ),
      h(
        "label",
        { for: "ontology-infer", class: "check-row" },
        inferInput,
        h("span", { text: "Infer OWL-RL before querying" })
      ),
      h("button", { class: "btn btn-ink", type: "submit" }, "Run query")
    )
  );
  root.append(
    h(
      "section",
      { class: "panel panel-pad" },
      h(
        "div",
        { class: "panel-head" },
        h("h2", { text: "SPARQL" }),
        h("span", { class: "meta-label", text: "owner-scoped · read-only" })
      ),
      h("p", {
        class: "field-note",
        text: "SELECT or ASK only. SERVICE, FROM, SPARQL Update, REGEX/REPLACE and unbounded paths are refused. The worker is capped at 30 seconds and 1,000 rows; prefixes are pre-bound.",
      }),
      form,
      h("div", { class: "ontology-query-result" }, buildQueryResult())
    )
  );
  return root;
}

async function runOntologyValidation() {
  try {
    const report = await apiFetch(
      `/ontology/validate?owner=${encodeURIComponent(state.owner)}`,
      { timeout: 180000 }
    );
    state.ontology.validation = report;
    state.ontology.validationError = null;
    state.ontology.validatedAt = Date.now();
    toast(
      report.conforms ? "The semantic graph conforms." : "The semantic graph needs attention.",
      report.conforms ? "success" : "error",
      5000
    );
    renderOntology();
  } catch (error) {
    if (error.code === "unauthorized") return;
    state.ontology.validation = null;
    state.ontology.validationError = error;
    state.ontology.validatedAt = null;
    renderOntology();
    toast(error.hint || error.message, "error", 9000);
  }
}

async function runOntologyQuery(query, limit, infer, button) {
  if (button) {
    button.disabled = true;
    button.textContent = "Querying…";
  }
  try {
    const result = await apiFetch("/ontology/sparql", {
      method: "POST",
      body: {
        owner: state.owner,
        query,
        limit: Number(limit) || 200,
        infer: Boolean(infer),
      },
      timeout: 120000,
    });
    state.ontology.result = result;
    state.ontology.queryError = null;
    renderOntology();
  } catch (error) {
    if (error.code === "unauthorized") return;
    state.ontology.result = null;
    state.ontology.queryError = error;
    renderOntology();
    toast(error.hint || error.message, "error", 9000);
  }
}

async function downloadOntology(format, button) {
  const label = button?.textContent || "Download";
  if (button) {
    button.disabled = true;
    button.textContent = "Preparing…";
  }
  try {
    const text = await apiText(
      `/ontology/export?owner=${encodeURIComponent(state.owner)}&format=${encodeURIComponent(format)}`
    );
    downloadText(
      `atwintology-${state.owner}.${format === "turtle" ? "ttl" : format}`,
      text,
      format === "turtle" ? "text/turtle" : "text/plain"
    );
    toast("Export ready.", "success", 3000);
  } catch (error) {
    toast(error.hint || error.message, "error", 9000);
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = label;
    }
  }
}

async function downloadMapping(button) {
  const label = button?.textContent || "Download";
  if (button) {
    button.disabled = true;
    button.textContent = "Preparing…";
  }
  try {
    const text = await apiText(
      `/ontology/mappings?owner=${encodeURIComponent(state.owner)}`
    );
    downloadText("atwintology-mapping.ttl", text, "text/turtle");
    toast("R2RML mapping ready.", "success", 3000);
  } catch (error) {
    toast(error.hint || error.message, "error", 9000);
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = label;
    }
  }
}

function renderMap() {
  const view = $("#view");
  const token = state.renderToken;
  view.replaceChildren(pageSkeleton());
  apiFetch(`/grid?${viewParams()}`)
    .then((data) => {
      if (token !== state.renderToken) return;
      state.map.data = data;
      view.replaceChildren(buildMapPage(data));
      const canvas = $("#map-canvas");
      const wrapper = $("#map-canvas-wrap");
      if (canvas && wrapper) {
        state.map.view = new SemanticMap({
          canvas,
          wrapper,
          data,
          mode: "full",
          zoom: state.map.zoom || 1,
          liveSet: state.liveMaps,
          showTaxonomy: state.map.showClasses !== false,
          onOpen: openWordSheet,
        });
        updateMapZoomLabel();
      }
    })
    .catch((error) => {
      if (token !== state.renderToken || error.code === "unauthorized") return;
      view.replaceChildren(errorState(error));
    });
}

function buildMapPage(data) {
  const root = h("div", {});
  if (syntheticNote()) root.append(syntheticNote());
  root.append(
    pageHead({
      title: "The shape of your vocabulary.",
      lede:
        "Meaning is a position, not an edge. Words move closer as they converge and drift apart as they change. The grid grows to hold them.",
      aside: h(
        "div",
        {},
        h("strong", { text: "How it is placed" }),
        "A two-dimensional projection of the current meaning vectors. Cells slide on a reflow."
      ),
    })
  );
  if (!data.count) {
    root.append(
      emptyState({
        title: "The grid has no words.",
        copy: "Capture a message and the first words will take their places.",
        actions: [
          h("button", { class: "btn btn-signal", type: "button", onClick: openCapture }, "Capture a message"),
        ],
      })
    );
    return root;
  }
  const scroll = h(
    "div",
    { class: "map-scroll" },
    h(
      "div",
      { class: "map-canvas-wrap", id: "map-canvas-wrap" },
      h("canvas", {
        class: "map-canvas",
        id: "map-canvas",
        role: "img",
        "aria-label": `Semantic grid with ${data.count} words in ${data.width} by ${data.height} cells.`,
      })
    )
  );
  const zoomLabel = h("span", { class: "zoom-value", id: "zoom-value", text: "100%" });
  const controls = h(
    "div",
    { class: "map-controls" },
    h(
      "button",
      {
        class: "btn btn-ghost",
        type: "button",
        onClick: () => {
          if (!state.map.view) return;
          state.map.zoom = Math.max(1, state.map.zoom - 0.25);
          state.map.view.setZoom(state.map.zoom);
          updateMapZoomLabel();
        },
      },
      "−"
    ),
    zoomLabel,
    h(
      "button",
      {
        class: "btn btn-ghost",
        type: "button",
        onClick: () => {
          if (!state.map.view) return;
          state.map.zoom = Math.min(4, state.map.zoom + 0.25);
          state.map.view.setZoom(state.map.zoom);
          updateMapZoomLabel();
        },
      },
      "+"
    ),
    h(
      "button",
      {
        class: "btn btn-ghost",
        type: "button",
        onClick: () => {
          state.map.zoom = 1;
          state.map.view?.setZoom(1);
          updateMapZoomLabel();
        },
      },
      "Reset"
    ),
    h(
      "button",
      {
        class: "btn btn-ink",
        type: "button",
        onClick: reflowMap,
      },
      "Reflow"
    )
  );
  const taxonomyClasses = data.taxonomy || [];
  if (taxonomyClasses.length) {
    controls.append(
      h(
        "button",
        {
          class: "btn btn-ghost",
          type: "button",
          id: "map-classes-toggle",
          "aria-pressed": String(state.map.showClasses !== false),
          onClick: (event) => {
            state.map.showClasses = !(state.map.showClasses !== false);
            event.currentTarget.setAttribute(
              "aria-pressed",
              String(state.map.showClasses)
            );
            state.map.view?.setShowTaxonomy(state.map.showClasses);
          },
        },
        "Classes"
      )
    );
  }
  const stage = h(
    "section",
    { class: "map-stage", "aria-labelledby": "map-title" },
    h(
      "div",
      { class: "map-toolbar" },
      h("span", { class: "map-toolbar-title", id: "map-title", text: "Semantic grid" }),
      controls
    ),
    scroll
  );
  const taxonomyLegend = taxonomyClasses.length
    ? h(
        "section",
        { class: "panel panel-pad" },
        h("h3", { class: "meta-label", text: "Class overlay" }),
        h("p", {
          class: "field-note",
          style: { marginTop: "8px" },
          text:
            "Ropes join words that share a class. Dashed links are the class hierarchy. " +
            "Words that sit close on the grid can still take different class paths.",
        }),
        h(
          "div",
          { class: "taxonomy-legend" },
          ...taxonomyClasses
            .slice()
            .sort((a, b) =>
              String(a.path?.join(" › ") || a.name).localeCompare(
                String(b.path?.join(" › ") || b.name)
              )
            )
            .map((item) =>
              h(
                "div",
                {
                  class: "taxonomy-row",
                  title: item.path?.join(" › ") || item.name,
                  style: { paddingLeft: `${Math.max(0, (item.path?.length || 1) - 1) * 12}px` },
                },
                h("span", {
                  class: "taxonomy-swatch",
                  style: { background: taxonomyClassColor(taxonomyClasses, item.id) },
                }),
                h("span", { text: item.name })
              )
            )
        )
      )
    : null;
  const cells = cellList(data);
  const side = h(
    "aside",
    { class: "map-side" },
    h(
      "section",
      { class: "panel panel-pad" },
      h("h3", { class: "meta-label", text: "This plate" }),
      h("div", { class: "map-stat" }, h("span", { text: "Dimensions" }), h("strong", { id: "map-dimensions", text: `${data.width} × ${data.height}` })),
      h("div", { class: "map-stat" }, h("span", { text: "Words" }), h("strong", { id: "map-words", text: numeric(data.count) })),
      h("div", { class: "map-stat" }, h("span", { text: "Open cells" }), h("strong", { id: "map-open-cells", text: numeric(data.empty) })),
      h("div", { class: "map-stat" }, h("span", { text: "Projection" }), h("strong", { text: data.projection })),
      h(
        "details",
        { class: "map-index" },
        h("summary", { text: "Cell list" }),
        cells
      )
    ),
    taxonomyLegend,
    h(
      "section",
      { class: "panel panel-pad" },
      h("h3", { class: "meta-label", text: "Reading the plate" }),
      h("p", {
        class: "field-note",
        style: { marginTop: "8px" },
        text:
          "Each cell is one tracked word. Shades show use; a solid outline marks a settled meaning. Dashed cells are waiting for a definition. A new term can push the whole grid as the larger plate fills.",
      })
    )
  );
  root.append(h("div", { class: "map-layout" }, stage, side));
  return root;
}

function updateMapZoomLabel() {
  const label = $("#zoom-value");
  if (label) label.textContent = `${Math.round((state.map.zoom || 1) * 100)}%`;
}

async function reflowMap() {
  if (!state.map.view) return;
  try {
    const data = await apiFetch(`/grid?${viewParams()}`);
    state.map.data = data;
    state.map.view.setData(data);
    const dimensions = $("#map-dimensions");
    if (dimensions) dimensions.textContent = `${data.width} × ${data.height}`;
    const words = $("#map-words");
    if (words) words.textContent = numeric(data.count);
    const openCells = $("#map-open-cells");
    if (openCells) openCells.textContent = numeric(data.empty);
    const list = $("#map-cell-list");
    if (list) list.replaceWith(cellList(data));
    toast("Reflown from the current definitions.", "success", 2600);
  } catch (error) {
    if (error.code !== "unauthorized") toast(errorMessage(error), "error");
  }
}

// ---------------------------------------------------------------------------
// Word sheet
// ---------------------------------------------------------------------------

function openWordSheet(term) {
  if (!term) return;
  state.sheet.returnFocus = document.activeElement;
  state.sheet.term = term;
  state.sheet.open = true;
  const sheet = $("#word-sheet");
  const scrim = $("#sheet-scrim");
  sheet.classList.add("is-open");
  sheet.setAttribute("aria-hidden", "false");
  sheet.inert = false;
  scrim.hidden = false;
  document.body.classList.add("sheet-open");
  $("#view").inert = true;
  document.querySelector(".rail").inert = true;
  document.querySelector(".topbar").inert = true;
  loadSheet(term);
  requestAnimationFrame(() => $("#sheet-close")?.focus());
}

function closeSheet() {
  if (!state.sheet.open) return;
  const sheet = $("#word-sheet");
  const scrim = $("#sheet-scrim");
  sheet.classList.remove("is-open");
  sheet.setAttribute("aria-hidden", "true");
  sheet.inert = true;
  scrim.hidden = true;
  document.body.classList.remove("sheet-open");
  $("#view").inert = false;
  document.querySelector(".rail").inert = false;
  document.querySelector(".topbar").inert = false;
  state.sheet.open = false;
  state.sheet.data = null;
  state.sheet.approvals = [];
  state.sheet.term = "";
  const returnFocus = state.sheet.returnFocus;
  state.sheet.returnFocus = null;
  if (returnFocus && document.contains(returnFocus)) returnFocus.focus?.();
}

async function loadSheet(term) {
  const token = ++state.sheet.loadToken;
  const body = $("#sheet-body");
  body.replaceChildren(
    h("div", { class: "skeleton skeleton-title" }),
    h("div", { class: "skeleton skeleton-copy" }),
    h("div", { class: "skeleton skeleton-row" })
  );
  try {
    const [termResult, approvalResult, taxonomyResult] = await Promise.allSettled([
      apiFetch(`/term?${viewParams({ term })}`),
      apiFetch(`/approvals?${viewParams({ limit: 100 })}`),
      apiFetch(`/taxonomy?owner=${encodeURIComponent(state.owner)}`),
    ]);
    if (token !== state.sheet.loadToken) return;
    if (termResult.status !== "fulfilled") throw termResult.reason;
    const data = termResult.value;
    const approvals =
      approvalResult.status === "fulfilled"
        ? approvalResult.value.approvals || []
        : [];
    const taxonomy =
      taxonomyResult.status === "fulfilled"
        ? taxonomyResult.value.classes || []
        : [];
    state.sheet.data = data;
    state.sheet.approvals = approvals;
    $("#sheet-term").textContent = data.term;
    body.replaceChildren(...buildSheet(data, approvals, taxonomy));
  } catch (error) {
    if (token !== state.sheet.loadToken || error.code === "unauthorized") return;
    body.replaceChildren(errorState(error));
  }
}

function approvalActions(sense) {
  if (!sense || sense.provisional) return null;
  if (state.health?.semantics_available === false) return null;
  const buttons = [];
  const currentRevision = sense.current_revision_id;
  if (!sense.approved) {
    buttons.push(
      h(
        "button",
        {
          class: "btn btn-ink btn-small",
          type: "button",
          onClick: () => updateApproval(sense.id, currentRevision, false),
        },
        "Approve this revision"
      )
    );
  } else if (sense.approval_stale) {
    buttons.push(
      h(
        "button",
        {
          class: "btn btn-ink btn-small",
          type: "button",
          onClick: () => updateApproval(sense.id, currentRevision, false),
        },
        "Approve current revision"
      )
    );
  }
  if (sense.approved) {
    buttons.push(
      h(
        "button",
        {
          class: "btn btn-ghost btn-small",
          type: "button",
          onClick: () => updateApproval(sense.id, null, true),
        },
        "Withdraw"
      )
    );
  }
  return buttons.length ? h("div", { class: "ontology-actions" }, ...buttons) : null;
}

function approvalStateChip(sense) {
  if (!sense) return null;
  if (sense.provisional) return h("span", { class: "chip", text: "provisional" });
  const status = sense.effective_status || (sense.approved ? "approved" : "current");
  if (status === "approved") {
    return h("span", {
      class: "chip is-approved",
      text: sense.approval_stale ? "approved · newer current" : "approved",
    });
  }
  if (status === "proposal") {
    return h("span", { class: "chip is-warning", text: "proposal" });
  }
  return h("span", {
    class: "chip",
    text: sense.approved ? "current · approved baseline" : "current",
  });
}

async function updateApproval(senseId, revisionId, withdraw) {
  try {
    const body = { owner: state.owner, sense_id: senseId, withdraw: Boolean(withdraw) };
    if (!withdraw && revisionId) body.revision_id = revisionId;
    await apiFetch("/approve", { method: "POST", body, timeout: 120000 });
    toast(withdraw ? "Approval withdrawn." : "Definition approved.", "success", 4000);
    if (state.sheet.open && state.sheet.term) await loadSheet(state.sheet.term);
  } catch (error) {
    if (error.code === "unauthorized") return;
    const first = error.validation?.results?.[0];
    toast(
      first
        ? `Not approved: ${first.message}${first.focus ? ` (${first.focus})` : ""}`
        : error.hint || error.message,
      "error",
      9000
    );
  }
}

function taxonomyPath(taxonomy, classId) {
  const item = (taxonomy || []).find((entry) => entry.id === classId);
  return item?.path?.join(" › ") || item?.name || "";
}

async function assignTaxonomyClass(senseId, classRef) {
  try {
    const data = state.sheet.data || {};
    await apiFetch("/taxonomy/assign", {
      method: "POST",
      body: {
        owner: state.owner,
        sense_id: senseId,
        class: classRef,
        scope: data.scope,
        model: data.model,
      },
    });
    toast("Class assigned.", "success", 3000);
    await loadSheet(state.sheet.term);
  } catch (error) {
    if (error.code === "unauthorized") return;
    toast(error.hint || error.message, "error", 9000);
  }
}

async function unassignTaxonomyClass(senseId, classId) {
  try {
    await apiFetch("/taxonomy/unassign", {
      method: "POST",
      body: { owner: state.owner, sense_id: senseId, class: classId },
    });
    toast("Class removed.", "success", 3000);
    await loadSheet(state.sheet.term);
  } catch (error) {
    if (error.code === "unauthorized") return;
    toast(error.hint || error.message, "error", 9000);
  }
}

async function createTaxonomyClass(name, parent) {
  try {
    await apiFetch("/taxonomy/classes", {
      method: "POST",
      body: {
        owner: state.owner,
        name,
        parent: parent || null,
      },
    });
    toast("Class created.", "success", 3000);
    await loadSheet(state.sheet.term);
  } catch (error) {
    if (error.code === "unauthorized") return;
    toast(error.hint || error.message, "error", 9000);
  }
}

function buildTaxonomySection(data, primary, taxonomy) {
  const classes = taxonomy || [];
  const assigned = (primary?.class_ids || [])
    .map((classId) => classes.find((item) => item.id === classId))
    .filter(Boolean);
  const chips = assigned.length
    ? assigned.map((item) =>
        h(
          "span",
          { class: "taxonomy-chip", title: item.path?.join(" › ") || item.name },
          h("span", { text: item.path?.join(" › ") || item.name }),
          h(
            "button",
            {
              type: "button",
              "aria-label": `Remove ${item.name}`,
              onClick: () => unassignTaxonomyClass(primary.id, item.id),
            },
            "×"
          )
        )
      )
    : [h("span", { class: "no-definition", text: "No class yet." })];

  const select = h(
    "select",
    { class: "taxonomy-select", "aria-label": "Class to assign" },
    ...classes.map((item) =>
      h("option", { value: item.id }, item.path?.join(" › ") || item.name)
    )
  );
  const assignButton = h(
    "button",
    {
      class: "btn btn-ghost btn-small",
      type: "button",
      disabled: classes.length === 0,
      onClick: () => assignTaxonomyClass(primary.id, select.value),
    },
    "Assign"
  );
  const parentSelect = h(
    "select",
    { class: "taxonomy-select", "aria-label": "Parent class" },
    h("option", { value: "" }, "No parent"),
    ...classes.map((item) =>
      h("option", { value: item.id }, item.path?.join(" › ") || item.name)
    )
  );
  const nameInput = h("input", {
    type: "text",
    placeholder: "New class name",
    "aria-label": "New class name",
  });
  const createButton = h(
    "button",
    {
      class: "btn btn-ghost btn-small",
      type: "button",
      onClick: () => {
        const name = nameInput.value.trim();
        if (!name) {
          toast("Name the new class first.", "error", 3000);
          return;
        }
        createTaxonomyClass(name, parentSelect.value);
      },
    },
    "Create"
  );
  return h(
    "section",
    { class: "sheet-section" },
    h("h3", { text: "Classes" }),
    h(
      "p",
      {
        class: "field-note",
        text:
          "Classes are shared across lanes. The grid draws a rope for shared classes and a dashed path for the hierarchy.",
      }
    ),
    h("div", { class: "taxonomy-chips" }, ...chips),
    h(
      "div",
      { class: "taxonomy-form-row" },
      select,
      assignButton
    ),
    h(
      "div",
      { class: "taxonomy-form-row" },
      nameInput,
      parentSelect,
      createButton
    )
  );
}

function buildSheet(data, approvals = [], taxonomy = []) {
  const nodes = [];
  const primary = data.senses?.[0];
  const governance = state.health?.governance || "current";
  const definition = primary?.provisional
    ? "No definition yet."
    : primary?.effective_definition || primary?.definition || "No definition yet.";
  const lanes = data.lanes || [];
  const definitionNode = h(
    "section",
    { class: "sheet-section" },
    h("h3", { text: "Meaning" }),
    h("p", { class: "sense-definition", text: definition }),
    h(
      "div",
      { class: "sense-meta" },
      primary
        ? h("span", { class: `chip${primary.provisional ? " is-provisional" : ""}` }, primary.provisional ? "provisional" : sourceLabel(primary.source))
        : null,
      primary ? approvalStateChip(primary) : null,
      primary && !primary.provisional
        ? h("span", { class: "chip", text: `confidence ${Number(primary.confidence).toFixed(2)}` })
        : null,
      primary ? h("span", { class: "chip", text: `${numeric(primary.usage_count)} uses` }) : null,
      data.ambiguity > 0.05
        ? h("span", { class: "chip", text: `sense entropy ${Number(data.ambiguity).toFixed(2)}` })
        : null
    ),
    primary?.provisional
      ? h("p", {
          class: "field-note",
          text: "The word is tracked, but no meaning has been recorded. Add one below and the grid will move to reflect it.",
        })
      : null,
    primary && !primary.provisional && primary.effective_status === "proposal"
      ? h("p", {
          class: "field-note",
          text: "This meaning is a proposal; no revision is approved yet. Approval is the steward's decision and is kept with the revision.",
        })
      : null,
    primary && primary.approved && primary.approval_stale
      ? h("p", {
          class: "field-note",
          text:
            governance === "steward"
              ? "A newer revision is recorded. The approved baseline remains effective."
              : "The current revision is effective; the approved baseline is shown separately.",
        })
      : null,
    state.health?.semantics_available === false && primary && !primary.provisional
      ? h("p", {
          class: "field-note",
          text: "Approval controls need the semantic extra. The current definition is usable without them.",
        })
      : null,
    approvalActions(primary)
  );
  nodes.push(definitionNode);
  nodes.push(buildTaxonomySection(data, primary, taxonomy));

  if ((data.senses || []).length > 1) {
    const senseList = h("div", { class: "lane-cut" });
    for (const sense of data.senses) {
      senseList.append(
        h(
          "div",
          { class: "lane-item" },
          h(
            "h4",
            {},
            h("span", {
              text: sense.provisional
                ? "Provisional"
                : `${sourceLabel(sense.source)}${sense.model ? ` · ${sense.model}` : ""}`,
            }),
            h("span", { text: `${numeric(sense.usage_count)} uses` })
          ),
          h("div", { class: "sense-meta" }, approvalStateChip(sense)),
          h("p", { text: sense.provisional ? "No definition yet." : sense.definition }),
          sense.approved &&
          sense.approved_definition &&
          sense.approved_definition !== sense.definition
            ? h("p", {
                class: "field-note",
                text: `Approved meaning: ${sense.approved_definition}`,
              })
            : null,
          sense.approval_stale
            ? h("p", {
                class: "field-note",
                text: "The current revision is newer than the approved one.",
              })
            : null,
          approvalActions(sense)
        )
      );
    }
    nodes.push(
      h("section", { class: "sheet-section" }, h("h3", { text: "Senses" }), senseList)
    );
  }

  if (lanes.length > 1) {
    const laneList = h("div", { class: "lane-cut" });
    for (const lane of lanes) {
      laneList.append(
        h(
          "div",
          { class: "lane-item" },
          h(
            "h4",
            {},
            h("span", { text: lane.lexicon_kind === "human" ? "Human lane" : `Agent · ${lane.model}` }),
            h("span", { text: `${numeric(lane.activity?.total || 0)} uses` })
          ),
          h("p", { text: lane.senses?.[0]?.definition || "No definition yet." })
        )
      );
    }
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Lanes" }),
        laneList
      )
    );
  }

  const token = data.timestamp_token;
  nodes.push(
    h(
      "section",
      { class: "sheet-section" },
      h("h3", { text: "Timestamp token" }),
      h("div", { class: "token-box", text: token?.token || "—" }),
      h(
        "div",
        { class: "token-caption" },
        h("span", { text: `${numeric(token?.stamps || 0)} stamps shown` }),
        h("span", {
          text: token?.truncated ? `${numeric(token.total)} uses total` : `${numeric(token?.total || 0)} uses total`,
        })
      )
    )
  );

  const timelinePoints = data.activity?.spark || data.spark || [];
  if (timelinePoints.length) {
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Use timeline" }),
        timelineFigure(timelinePoints)
      )
    );
  }

  const history = h("div", { class: "revision-list" });
  const revisions = primary?.revisions || [];
  if (!revisions.length) {
    history.append(
      h("p", { class: "field-note", text: "No revisions yet. This sense is still surface-only." })
    );
  } else {
    for (const revision of revisions) {
      history.append(
        h(
          "div",
          { class: `revision${revision.current ? " is-current" : ""}` },
          h("p", { text: revision.definition }),
          h(
            "span",
            {
              class: "revision-meta",
              text: `${formatDateTime(revision.observed_at)} · ${sourceLabel(revision.source)}${revision.model ? ` · ${revision.model}` : ""}${revision.current ? " · current" : ""}${revision.approved ? " · approved" : ""}`,
            }
          )
        )
      );
    }
  }
  nodes.push(
    h(
      "section",
      { class: "sheet-section" },
      h("h3", { text: "Meaning history" }),
      history
    )
  );

  const senseIds = new Set((data.senses || []).map((sense) => sense.id));
  const termApprovals = (approvals || []).filter((row) =>
    senseIds.has(row.sense_id)
  );
  const approvalHistory = h("div", { class: "revision-list" });
  if (!termApprovals.length) {
    approvalHistory.append(
      h("p", {
        class: "field-note",
        text: "No approval decisions recorded for this term.",
      })
    );
  } else {
    for (const row of termApprovals) {
      approvalHistory.append(
        h(
          "div",
          { class: "revision" },
          h("p", {
            text: `${row.decision === "approve" ? "Approved" : "Withdrew approval"}${
              row.revision_id ? ` revision ${row.revision_id}` : ""
            } · sense ${row.sense_id}`,
          }),
          h("span", {
            class: "revision-meta",
            text: `${row.approver} · ${formatDateTime(row.created_at)}${
              row.validation_digest ? ` · ${String(row.validation_digest).slice(0, 12)}` : ""
            }`,
          }),
          row.note ? h("p", { class: "field-note", text: row.note }) : null
        )
      );
    }
  }
  nodes.push(
    h(
      "section",
      { class: "sheet-section" },
      h("h3", { text: "Approval history" }),
      approvalHistory
    )
  );

  const pragmatics = data.pragmatics || {};
  const pragmaLines = [];
  const pragmaLine = (label, items, render) => {
    if (!items?.length) return;
    pragmaLines.push(
      h(
        "div",
        { class: "pragma-row" },
        h("span", { class: "meta-label", text: label }),
        h(
          "div",
          { class: "sense-meta" },
          ...items.map((item) => h("span", { class: "chip", text: render(item) }))
        )
      )
    );
  };
  pragmaLine("Role", pragmatics.roles, (item) => `${item.role} · ${numeric(item.uses)}`);
  pragmaLine("Source", pragmatics.sources, (item) => `${item.source} · ${numeric(item.uses)}`);
  pragmaLine("Author", pragmatics.authors, (item) => {
    const name =
      item.author_kind === "agent"
        ? item.author_name || item.model || "Agent"
        : item.author_name || "Human";
    return `${name} · ${numeric(item.uses)}`;
  });
  if (pragmaLines.length) {
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Pragmatics" }),
        h("p", {
          class: "field-note",
          text: "Speaker role, observation source, and author distribution from the stored occurrences.",
        }),
        h("div", { class: "pragma-list" }, ...pragmaLines)
      )
    );
  }

  const evidence = h("div", { class: "evidence-list" });
  const occurrences = data.occurrences || [];
  if (!occurrences.length) {
    evidence.append(h("p", { class: "field-note", text: "No evidence snippets yet." }));
  } else {
    for (const item of occurrences.slice(0, 14)) {
      evidence.append(
        h(
          "div",
          { class: "evidence-item" },
          h(
            "div",
            { class: "evidence-meta" },
            h("span", { text: formatDateTime(item.observed_at) }),
            h("span", { text: item.author_kind === "agent" ? item.author_name || "Agent" : "Human" }),
            item.model ? h("span", { text: item.model }) : null,
            item.count > 1 ? h("span", { text: `${item.count} uses` }) : null
          ),
          h("p", { class: "evidence-context", text: item.context || item.observation_text || "" })
        )
      );
    }
  }
  nodes.push(
    h(
      "section",
      { class: "sheet-section" },
      h("h3", { text: "Evidence" }),
      evidence
    )
  );

  if (data.variants?.length || data.stem) {
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Morphology" }),
        h("p", {
          class: "field-note",
          text: data.stem
            ? `Stem hint: ${data.stem}. Observed spellings are below; related forms share this hint.`
            : "Observed spellings for this term.",
        }),
        data.variants?.length
          ? h(
              "div",
              { class: "sense-meta" },
              ...data.variants.map((variant) =>
                h("span", { class: "chip", text: `${variant.surface} · ${numeric(variant.count)}` })
              )
            )
          : null
      )
    );
  }

  if (data.relations?.length) {
    const relationList = h("div", {});
    for (const relation of data.relations) {
      relationList.append(
        h(
          "div",
          { class: "relation" },
          h("strong", { text: relation.kind === "equivalent" ? "Equivalent" : "Contrast" }),
          h("p", { text: relation.note || "No note was recorded." })
        )
      );
    }
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Known relations" }),
        relationList
      )
    );
  }

  const openClarifications = (data.clarifications || []).filter((item) => item.status === "open");
  if (openClarifications.length) {
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h(
          "div",
          { class: "sheet-callout" },
          h("strong", { text: "This word is part of an open distinction." }),
          h("p", { text: openClarifications[0].question }),
          h("p", { class: "field-note", text: "Resolve it on the Overview page. The answer is recorded as a relation, not a silent merge." })
        )
      )
    );
  }

  if (data.related?.length) {
    const related = h(
      "div",
      { class: "related-list" },
      ...data.related.slice(0, 14).map((item) =>
        h(
          "button",
          {
            type: "button",
            onClick: () => {
              closeSheet();
              openWordSheet(item.norm);
            },
          },
          item.norm
        )
      )
    );
    nodes.push(
      h(
        "section",
        { class: "sheet-section" },
        h("h3", { text: "Related forms" }),
        related
      )
    );
  }

  const definitionInput = h("textarea", {
    id: "sheet-definition",
    rows: "3",
    maxlength: "1000",
    placeholder: `What does "${data.term}" mean to you?`,
  });
  const definitionError = h("p", { class: "form-error", role: "alert" });
  const separate = h("input", {
    id: "sheet-definition-new",
    type: "checkbox",
  });
  const save = h(
    "button",
    { class: "btn btn-ink", type: "submit" },
    "Save meaning"
  );
  const form = h(
    "form",
    { class: "inline-definition", id: "sheet-definition-form" },
    h("label", { for: "sheet-definition", class: "sr-only", text: "Definition" }),
    definitionInput,
    h(
      "label",
      { class: "check-row", for: "sheet-definition-new" },
      separate,
      h(
        "span",
        {},
        h("strong", { text: "Add as a separate sense" }),
        h("small", {
          text: "Leave unchecked to grow this meaning. Check it if this word has a distinct second sense.",
        })
      )
    ),
    definitionError,
    save,
    h("p", {
      class: "field-note",
      text: `Writes to ${currentOwnerLabel()}'s human lane. Agent lanes stay authored by their model.`,
    })
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const value = definitionInput.value.trim();
    if (!value) {
      definitionError.textContent = "Write a definition first.";
      definitionInput.focus();
      return;
    }
    save.disabled = true;
    definitionError.textContent = "";
    try {
      const result = await apiFetch("/define", {
        method: "POST",
        body: {
          owner: state.owner,
          scope: "human",
          term: data.norm,
          definition: value,
          source: "manual",
          mode: separate.checked ? "new" : "update",
        },
      });
      toast(result.changed ? "Meaning recorded. The history keeps the old one." : "That meaning is already current.", "success");
      definitionInput.value = "";
      await refreshAfterWrite({ preserveSheet: true });
    } catch (error) {
      if (error.code !== "unauthorized") definitionError.textContent = error.hint || error.message;
    } finally {
      save.disabled = false;
    }
  });
  nodes.push(
    h(
      "section",
      { class: "sheet-section" },
      h("h3", { text: "Refine or add a meaning" }),
      form
    )
  );
  return nodes;
}

async function refreshAfterWrite({ preserveSheet = false } = {}) {
  await refreshStatus();
  const jobs = [renderRoute({ preserveSheet })];
  if (state.sheet.open && state.sheet.term) jobs.push(loadSheet(state.sheet.term));
  await Promise.all(jobs);
}

// ---------------------------------------------------------------------------
// Translate
// ---------------------------------------------------------------------------

async function ensureTargetOwner() {
  const target = state.translate;
  if (state.owners.some((owner) => owner.id === target.targetOwner)) return;
  const stored = localStorage.getItem(STORAGE.targetOwner);
  const fallback =
    state.owners.find((owner) => owner.id === `${state.owner}-peer`) ||
    state.owners.find((owner) => owner.id !== state.owner) ||
    state.owners.find((owner) => owner.id === state.owner) ||
    state.owners[0];
  target.targetOwner = stored && state.owners.some((owner) => owner.id === stored) ? stored : fallback?.id || "";
  target.targetScope = localStorage.getItem(STORAGE.targetScope) || "human";
  target.targetModel = localStorage.getItem(STORAGE.targetModel) || "";
  saveTargetPrefs();
}

async function loadTargetLexicons(owner) {
  if (!owner) {
    state.translate.targetLexicons = [];
    return;
  }
  const cache = state.translate.lexiconsByOwner;
  if (!cache.has(owner)) {
    cache.set(
      owner,
      (await apiFetch(`/lexicons?owner=${encodeURIComponent(owner)}`)).lexicons || []
    );
  }
  state.translate.targetLexicons = cache.get(owner) || [];
  normalizeTargetSelection();
}

function normalizeTargetSelection() {
  const target = state.translate;
  const lexicons = target.targetLexicons || [];
  const agents = lexicons.filter((item) => item.kind === "agent");
  if (target.targetScope === "agent") {
    if (!agents.some((agent) => agent.model === target.targetModel)) {
      target.targetModel = agents[0]?.model || "";
    }
    if (!agents.length) {
      target.targetScope = "collated";
      target.targetModel = "";
    }
  } else if (target.targetScope === "collated") {
    if (target.targetModel && !agents.some((agent) => agent.model === target.targetModel)) {
      target.targetModel = "";
    }
  } else {
    target.targetScope = "human";
    target.targetModel = "";
  }
  saveTargetPrefs();
}

async function renderTranslate() {
  const view = $("#view");
  const token = state.renderToken;
  view.replaceChildren(pageSkeleton());
  await ensureTargetOwner();
  try {
    await loadTargetLexicons(state.translate.targetOwner);
  } catch (error) {
    if (token !== state.renderToken || error.code === "unauthorized") return;
    view.replaceChildren(errorState(error));
    return;
  }
  if (token !== state.renderToken) return;
  view.replaceChildren(buildTranslatePage());
  const textarea = $("#translate-text");
  textarea.addEventListener("input", () => {
    state.translate.text = textarea.value;
  });
  textarea.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      submitTranslation();
    }
  });
  const targetOwner = $("#translate-owner");
  targetOwner.addEventListener("change", async () => {
    state.translate.targetOwner = targetOwner.value;
    state.translate.targetModel = "";
    saveTargetPrefs();
    state.translate.result = null;
    try {
      await loadTargetLexicons(state.translate.targetOwner);
    } catch (error) {
      if (error.code !== "unauthorized") toast(errorMessage(error), "error");
    }
    renderTranslate();
  });
  const targetScope = $("#translate-scope");
  targetScope.addEventListener("change", () => {
    state.translate.targetScope = targetScope.value;
    normalizeTargetSelection();
    state.translate.result = null;
    saveTargetPrefs();
    renderTranslate();
  });
  const targetModel = $("#translate-model");
  targetModel.addEventListener("change", () => {
    state.translate.targetModel = targetModel.value;
    state.translate.result = null;
    saveTargetPrefs();
    renderTranslate();
  });
  $("#translate-submit").addEventListener("click", submitTranslation);
  $("#translate-swap").addEventListener("click", swapTranslation);
}

function buildTranslatePage() {
  const target = state.translate;
  const targetOwner = target.targetOwner;
  const targetLexicons = target.targetLexicons || [];
  const selectedTarget = targetLexicons.find((item) => {
    if (target.targetScope === "human") return item.kind === "human";
    if (target.targetScope === "agent") return item.kind === "agent" && item.model === target.targetModel;
    return false;
  });
  const root = h("div", {});
  root.append(
    pageHead({
      title: "Say it in their words.",
      lede:
        "The source is the ledger you are viewing. Translate replaces the words you have defined with the nearest meaning in another ledger, and shows every concept it used.",
      aside: h(
        "div",
        {},
        h("strong", { text: "How it works" }),
        "A shared surface word wins when its meaning is compatible. Otherwise the closest defined term is chosen; an unmatched word stays as it was."
      ),
    })
  );
  const sourceOwner = ownerLabel(state.owner);
  const sourceTarget = h(
    "div",
    { class: "translate-route" },
    h(
      "div",
      { class: "route-card" },
      h(
        "div",
        { class: "route-title" },
        h("strong", { text: "From" }),
        h("span", { class: "meta-label", text: "current ledger" })
      ),
      h("div", { class: "route-fields" },
        h("label", {}, "Owner", h("span", { class: "field-note", text: sourceOwner })),
        h("label", {}, "View", h("span", { class: "field-note", text: scopeLabel(state.scope) })),
        state.scope !== "human" && state.model
          ? h("label", {}, "Model", h("span", { class: "field-note", text: state.model }))
          : null
      ),
      h("p", { class: "field-note", style: { marginTop: "10px" }, text: "Change the source with the ledger controls above." })
    ),
    h(
      "button",
      { class: "icon-btn swap-btn", id: "translate-swap", type: "button", "aria-label": "Swap source and target" },
      svgIcon("translate")
    ),
    h(
      "div",
      { class: "route-card" },
      h(
        "div",
        { class: "route-title" },
        h("strong", { text: "To" }),
        h("span", { class: "meta-label", text: "their vocabulary" })
      ),
      h(
        "div",
        { class: "route-fields" },
        h(
          "label",
          {},
          "Owner",
          h(
            "select",
            { id: "translate-owner" },
            ...state.owners.map((owner) =>
              h("option", { value: owner.id, text: owner.label, selected: owner.id === targetOwner })
            )
          )
        ),
        h(
          "label",
          {},
          "View",
          h(
            "select",
            { id: "translate-scope" },
            ...[
              ["human", "Human"],
              ["collated", "Collated"],
              ["agent", "Agent"],
            ].map(([value, label]) =>
              h("option", {
                value,
                text: label,
                selected: target.targetScope === value,
              })
            )
          )
        ),
        h(
          "label",
          {},
          "Model",
          h(
            "select",
            { id: "translate-model", disabled: target.targetScope === "human" || target.targetScope === "collated" && !targetLexicons.some((item) => item.kind === "agent") },
            ...(target.targetScope === "collated"
              ? [h("option", { value: "", text: "All models", selected: !target.targetModel })]
              : []),
            ...targetLexicons
              .filter((item) => item.kind === "agent")
              .map((item) =>
                h("option", {
                  value: item.model,
                  text: item.model,
                  selected: item.model === target.targetModel,
                })
              )
          )
        )
      ),
      h("p", { class: "field-note", style: { marginTop: "10px" }, text: targetOwnersSummary() })
    )
  );
  root.append(sourceTarget);
  const input = h("textarea", {
    id: "translate-text",
    rows: "6",
    maxlength: "4000",
    placeholder: "Write a message in your own words…",
    text: target.text || "",
  });
  input.value = target.text || "";
  const result = target.loading
    ? h("div", { class: "panel translation-result" }, h("div", { class: "skeleton skeleton-line" }), h("div", { class: "skeleton skeleton-row" }))
    : target.result
    ? buildTranslationResult(target.result)
    : h(
        "div",
        { class: "panel translation-empty" },
        h("h2", { text: "The result will land here." }),
        h(
          "p",
          {
            text:
              "Every mapping will show the source meaning, the target term, and a score. If the system cannot find a compatible meaning, the source word is left in place instead of guessed.",
          }
        )
      );
  root.append(
    h(
      "div",
      { class: "translate-grid" },
      h(
        "section",
        { class: "panel translate-input-panel" },
        h(
          "label",
          { for: "translate-text" },
          h("span", { text: "Message" }),
          h("span", { class: "meta-label", text: `${sourceOwner} / ${scopeLabel(state.scope)}` })
        ),
        input,
        h(
          "div",
          { class: "translate-submit" },
          h("span", {
            class: "translate-hint",
            text: "Only tracked source terms change. Everything else stays exactly as written.",
          }),
          h(
            "button",
            { class: "btn btn-signal", id: "translate-submit", type: "button", disabled: target.loading },
            target.loading ? "Translating…" : "Translate"
          )
        )
      ),
      result
    )
  );
  return root;
}

function targetOwnersSummary() {
  const label = ownerLabel(state.translate.targetOwner);
  if (state.translate.targetScope === "agent") {
    return `Uses ${label} / Agent${state.translate.targetModel ? ` / ${state.translate.targetModel}` : ""}`;
  }
  if (state.translate.targetScope === "collated") {
    return `Uses ${label} / Collated${state.translate.targetModel ? ` / ${state.translate.targetModel}` : " / all models"}`;
  }
  return `Uses ${label} / Human`;
}

function buildTranslationResult(result) {
  const mappings = result.mappings || [];
  const concepts = result.concepts || [];
  const wrapper = h(
    "section",
    { class: "panel translation-result" },
    h("h2", { text: "In their words" }),
    h("div", {
      class: `translation-output${result.output === result.input && !mappings.length ? " is-empty" : ""}`,
      text: result.output || result.input,
    })
  );
  if (result.reason && !mappings.length) {
    wrapper.append(h("p", { class: "field-note", text: result.reason }));
  }
  if (concepts.length) {
    const conceptBlock = h("div", { class: "concept-block" });
    conceptBlock.append(h("h3", { text: "Concepts used" }));
    conceptBlock.append(
      h(
        "div",
        { class: "concept-list" },
        ...concepts.map((concept) =>
          h(
            "span",
            { class: "concept-chip", title: concept.definition },
            h("strong", { text: concept.source }),
            ` — ${truncate(concept.definition, 120)}`
          )
        )
      )
    );
    wrapper.append(conceptBlock);
  }
  if (mappings.length) {
    const mappingBlock = h("div", { class: "concept-block" });
    mappingBlock.append(h("h3", { text: "Mappings" }));
    const list = h("div", { class: "mapping-list" });
    for (const mapping of mappings) {
      const kind = mapping.kind === "unmapped" ? "unmapped" : mapping.kind;
      list.append(
        h(
          "div",
          { class: "mapping" },
          h("span", { class: "mapping-source", text: mapping.source }),
          h("span", { class: "mapping-arrow", text: "→" }),
          h(
            "span",
            { class: "mapping-target" },
            mapping.kind === "unmapped" ? "—" : mapping.target,
            h("span", { class: "mapping-kind", text: kind })
          ),
          h("span", {
            class: "mapping-score",
            text: mapping.kind === "unmapped" ? "" : Number(mapping.score || 0).toFixed(2),
          })
        )
      );
    }
    mappingBlock.append(list);
    wrapper.append(mappingBlock);
  }
  return wrapper;
}

async function submitTranslation() {
  const target = state.translate;
  const text = ($("#translate-text")?.value || "").trim();
  if (!text) {
    toast("Write a message to translate.", "error", 3500);
    return;
  }
  state.translate.text = text;
  target.loading = true;
  target.error = null;
  target.result = null;
  renderRoute({ preserveSheet: true });
  try {
    const result = await apiFetch("/translate", {
      method: "POST",
      body: {
        text,
        source_owner: state.owner,
        source_scope: state.scope,
        source_model: state.scope === "human" ? null : state.model || null,
        target_owner: target.targetOwner,
        target_scope: target.targetScope,
        target_model: target.targetScope === "human" ? null : target.targetModel || null,
      },
    });
    target.result = result;
  } catch (error) {
    if (error.code !== "unauthorized") {
      target.error = error;
      toast(errorMessage(error), "error");
    }
  } finally {
    target.loading = false;
    renderRoute({ preserveSheet: true });
  }
}

async function swapTranslation() {
  const target = state.translate;
  if (!target.targetOwner) return;
  const oldSource = { owner: state.owner, scope: state.scope, model: state.model };
  const newSource = {
    owner: target.targetOwner,
    scope: target.targetScope,
    model: target.targetModel,
  };
  state.owner = newSource.owner;
  state.scope = newSource.scope;
  state.model = newSource.model;
  state.lexicon.query = "";
  state.lexicon.offset = 0;
  state.map.zoom = 1;
  savePrefs();
  await loadLexicons();
  state.translate.targetOwner = oldSource.owner;
  state.translate.targetScope = oldSource.scope;
  state.translate.targetModel = oldSource.model;
  saveTargetPrefs();
  state.translate.result = null;
  await loadTargetLexicons(state.translate.targetOwner);
  state.translate.result = null;
  renderRoute({ preserveSheet: true });
}

// ---------------------------------------------------------------------------
// Bridge
// ---------------------------------------------------------------------------

async function renderBridge() {
  const view = $("#view");
  const token = state.renderToken;
  view.replaceChildren(pageSkeleton());
  try {
    const [status, me, credentials, languageAgents] = await Promise.all([
      apiFetch("/status"),
      apiFetch("/me"),
      apiFetch(`/credentials?owner=${encodeURIComponent(state.owner)}`),
      apiFetch(`/language/agents?owner=${encodeURIComponent(state.owner)}`),
    ]);
    if (token !== state.renderToken) return;
    state.status = status;
    state.me = me;
    state.bridge.credentials = credentials.credentials || [];
    state.bridge.agents = languageAgents.agents || [];
    updateChrome();
    view.replaceChildren(buildBridgePage());
  } catch (error) {
    if (token !== state.renderToken || error.code === "unauthorized") return;
    view.replaceChildren(errorState(error));
  }
}

function buildBridgePage() {
  const models = state.status?.models || {};
  const embedding = models.embedding || {};
  const chat = models.chat || {};
  const owner = state.owner;
  const origin = window.location.origin;
  const canIssue = !state.health?.auth_required || state.me?.kind === "master";
  const authNote = state.health?.auth_required
    ? "The service is in authenticated mode. A scoped agent credential is checked on every call."
    : "The service is in local open mode. Any local process can write. Set ATWINTOLOGY_TOKEN and restart the service to make credentials authoritative.";
  const setupCode = `ATWINTOLOGY_EMBED_PROVIDER=ollama
ATWINTOLOGY_EMBED_MODEL=<embedding-model>
ATWINTOLOGY_LLM_PROVIDER=ollama
ATWINTOLOGY_CHAT_MODEL=<chat-model>
atwintology doctor`;
  const queue = state.status?.queue || { counts: {} };
  const tokenCode = `atwintology token create --owner ${owner} --model <model-id> --label "agent"`;
  const skillCode = `atwintology install-skill --target .
atwintology skill`;
  const httpCode = `curl -s -X POST ${origin}/api/v1/ingest \\
  -H "Authorization: Bearer <agent-token>" \\
  -H "Content-Type: application/json" \\
  -d '{"owner":"${owner}","author_kind":"agent","model":"<model-id>","text":"..."}'`;
  const providerRows = h(
    "div",
    {},
    providerRow(
      "Embedding",
      embedding.builtin
        ? `built-in / ${embedding.model || "hash"} / ${embedding.dim || "—"}d`
        : `${embedding.provider || "—"} / ${embedding.model || "—"} / ${embedding.dim || "—"}d`
    ),
    providerRow(
      "Definition model",
      chat.provider ? `${chat.provider} / ${chat.model}` : "not configured"
    ),
    providerRow("Access", state.health?.auth_required ? "token required" : "loopback open")
  );
  const credentials = state.bridge.credentials || [];
  const language = state.status?.language || {};
  const languageAgents = state.bridge.agents || [];
  const languageRows = h("div", { class: "credential-list" });
  if (!languageAgents.length) {
    languageRows.append(
      h("p", { class: "field-note", text: "No agent has acknowledged the language feed yet." })
    );
  }
  for (const agent of languageAgents) {
    languageRows.append(
      h(
        "div",
        { class: "credential" },
        h(
          "div",
          { class: "credential-name" },
          h("strong", { text: `${agent.kind === "agent" ? "Agent" : agent.kind || "Client"} · ${agent.model || agent.label || agent.client_id}` }),
          h("span", {
            text: `${agent.client_id} · cursor ${numeric(agent.cursor)} · ${agent.lag ? `${numeric(agent.lag)} behind` : "in sync"} · seen ${formatAge(Math.max(0, Date.now() - agent.last_seen_at))} ago`,
          })
        )
      )
    );
  }
  const credentialList = h("div", { class: "credential-list" });
  if (!credentials.length) {
    credentialList.append(h("p", { class: "field-note", text: "No credentials issued for this owner." }));
  }
  for (const credential of credentials) {
    credentialList.append(
      h(
        "div",
        { class: "credential" },
        h(
          "div",
          { class: "credential-name" },
          h("strong", { text: `${credential.kind === "agent" ? "Agent" : "Human"} · ${credential.model || "owner"}` }),
          h("span", {
            text: `${credential.label} · ${credential.token_prefix}… · ${credential.revoked_at ? "revoked" : credential.last_used_at ? `used ${formatDate(credential.last_used_at)}` : "not used"}`,
          })
        ),
        canIssue && !credential.revoked_at
          ? h(
              "button",
              {
                class: "btn btn-quiet",
                type: "button",
                onClick: () => revokeCredential(credential.id),
              },
              "Revoke"
            )
          : h("span", { class: "meta-label", text: credential.revoked_at ? "revoked" : "read-only" })
      )
    );
  }
  const credentialForm = canIssue
    ? h(
        "form",
        { class: "token-form", id: "credential-form" },
        h(
          "label",
          {},
          "Model id",
          h("input", { id: "credential-model", type: "text", maxlength: "120", placeholder: "your-model", required: true })
        ),
        h(
          "label",
          {},
          "Label",
          h("input", { id: "credential-label", type: "text", maxlength: "80", placeholder: "research agent" })
        ),
        h(
          "button",
          { class: "btn btn-ink", type: "submit", id: "credential-submit" },
          "Issue agent token"
        )
      )
    : null;
  const root = h("div", {});
  root.append(
    pageHead({
      title: "Bring your agent.",
      lede:
        "ATWINtology is agent-agnostic. Give any agent a shell, a scoped credential, and the skill file. No framework, plugin, or vendor account is required.",
      aside: h(
        "div",
        {},
        h("strong", { text: "The contract" }),
        "The agent writes its own words to its own model lane. The human lane stays authored by the person."
      ),
    })
  );
  const left = h(
    "div",
    { class: "bridge-stack" },
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "Connect an agent" }),
      h("p", {
        text: "Four steps. Each one is a command or a plain HTTP call; nothing here needs a particular agent framework.",
      }),
      h(
        "ol",
        { class: "step-list" },
        h("li", {}, h("strong", { text: "Start the local service" }), "Run ATWINtology on loopback and leave it running.", codeBlock("atwintology serve --open")),
        h("li", {}, h("strong", { text: "Issue a scoped credential" }), "The token identifies one owner and one model lane. It is shown once.", codeBlock(tokenCode)),
        h("li", {}, h("strong", { text: "Give the agent the skill" }), "The skill explains capture, lookup, translation, and the lane rules.", codeBlock(skillCode)),
        h("li", {}, h("strong", { text: "Write through the API or CLI" }), "Use an explicit model id on every agent write.", codeBlock(httpCode))
      ),
      h("p", { class: "bridge-note", text: authNote })
    ),
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "The local model" }),
      h("p", {
        text: "Embeddings are a fixed vector space for this database. Definition extraction is optional and only runs when asked. A built-in hash embedder is enough to start.",
      }),
      providerRows,
      h("p", { class: "field-note", style: { marginTop: "12px" }, text: "Set the variables in your shell before `atwintology serve` or `atwintology doctor`." }),
      codeBlock(setupCode),
      chat.error ? h("p", { class: "bridge-note", text: chat.error }) : null
    )
  );
  const right = h(
    "div",
    { class: "bridge-stack" },
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "Background bot" }),
      h("p", {
        text: "Agent writes sent with `async: true` land in a durable SQLite inbox. A separate worker drains it in the background and applies the same lane checks.",
      }),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Pending" }),
        h("span", { class: "provider-value", text: numeric(queue.counts?.pending || 0) })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Processing" }),
        h("span", { class: "provider-value", text: numeric(queue.counts?.processing || 0) })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Done" }),
        h("span", { class: "provider-value", text: numeric(queue.counts?.done || 0) })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Errors" }),
        h("span", { class: "provider-value", text: numeric(queue.counts?.error || 0) })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Oldest pending" }),
        h("span", { class: "provider-value", text: formatAge(queue.oldest_pending_age_ms) })
      ),
      h("p", {
        class: "bridge-note",
        text: "Run `atwintology worker`, or start the service with `atwintology serve --worker`. Failed items stay in the error column and can be retried with `atwintology worker --retry-errors`.",
      })
    ),
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "Agent mesh" }),
      h("p", {
        text: "Agents receive each other's language changes as cursor deltas and answer with typed acts. A private vocabulary outside this feed is a tunnel; the shared feed is the update.",
      }),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Feed cursor" }),
        h("span", { class: "provider-value", text: numeric(language.latest_cursor || 0) })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Events / acts" }),
        h("span", { class: "provider-value", text: `${numeric(language.event_count || 0)} / ${numeric(language.act_count || 0)}` })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Sync gate" }),
        h("span", { class: "provider-value", text: language.sync_required ? `strict · max lag ${numeric(language.max_lag || 0)}` : "off" })
      ),
      h("h3", { class: "bridge-subhead", text: "Agent instances" }),
      languageRows,
      h("p", {
        class: "bridge-note",
        text: "Before each write an agent reads `/api/v1/language/updates`, acknowledges the cursor, and sends `X-Atwin-Agent-Id`. A stale agent receives 409 language_sync_required. Agents talk with `/api/v1/language/act`; every act is a grounded, typed event in this feed.",
      })
    ),
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "Agent credentials" }),
      h("p", {
        text: `Scoped credentials for ${ownerLabel(owner)}. A credential can write one model lane and read this owner's lexicons. Cross-owner reads require the master token or local open mode.`,
      }),
      credentialList,
      credentialForm,
      h("p", { class: "bridge-note", text: "A token is shown once. If it is lost, revoke it and issue another." })
    ),
    h(
      "section",
      { class: "panel bridge-card" },
      h("h2", { text: "Local notes" }),
      h("p", {
        text: "This is a language record, not an execution control. It makes provenance and shifts of meaning visible; it does not block an agent action.",
      }),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Bind" }),
        h("span", { class: "provider-value", text: state.health?.auth_required ? "token required" : "127.0.0.1 / open" })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "API base" }),
        h("span", { class: "provider-value", text: `${origin}${API}` })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Skill" }),
        h("span", { class: "provider-value", text: "atwintology skill" })
      ),
      h(
        "div",
        { class: "provider-row" },
        h("span", { class: "provider-name", text: "Store" }),
        h("span", { class: "provider-value", text: "one local SQLite file" })
      ),
      state.health?.auth_required
        ? h(
            "button",
            {
              class: "btn btn-ghost",
              type: "button",
              style: { marginTop: "10px" },
              onClick: () => {
                localStorage.removeItem(STORAGE.token);
                showAuthGate();
              },
            },
            "Forget this browser's token"
          )
        : null
    )
  );
  root.append(h("div", { class: "bridge-grid" }, left, right));
  const form = root.querySelector("#credential-form");
  if (form) form.addEventListener("submit", createCredential);
  return root;
}

function providerRow(name, value) {
  return h(
    "div",
    { class: "provider-row" },
    h("span", { class: "provider-name", text: name }),
    h("span", { class: "provider-value", text: value })
  );
}

async function createCredential(event) {
  event.preventDefault();
  const model = $("#credential-model").value.trim();
  const label = $("#credential-label").value.trim();
  const button = $("#credential-submit");
  if (!model) {
    toast("Enter the model id the agent will use.", "error");
    return;
  }
  button.disabled = true;
  try {
    const result = await apiFetch("/credentials", {
      method: "POST",
      body: { owner: state.owner, kind: "agent", model, label },
    });
    openTokenDialog(result.token, result);
    toast("Agent credential issued.", "success");
    renderRoute({ preserveSheet: true });
  } catch (error) {
    if (error.code !== "unauthorized") toast(error.hint || error.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function revokeCredential(id) {
  try {
    await apiFetch(`/credentials/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Credential revoked.", "success");
    renderRoute({ preserveSheet: true });
  } catch (error) {
    if (error.code !== "unauthorized") toast(error.hint || error.message, "error");
  }
}

function openTokenDialog(token, result) {
  $("#token-dialog-title").textContent = "Agent token issued";
  $("#token-dialog-copy").textContent = `${result.owner_id} / ${result.model} · ${result.label}`;
  $("#token-value").textContent = token;
  const dialog = $("#token-dialog");
  if (!dialog.open) dialog.showModal();
}

// ---------------------------------------------------------------------------
// Dialogs: capture, owner, token
// ---------------------------------------------------------------------------

function openCapture() {
  if (!state.owner) {
    toast("Create an owner first.", "error");
    return;
  }
  const dialog = $("#capture-dialog");
  $("#capture-text").value = "";
  $("#capture-error").textContent = "";
  const extract = $("#capture-extract");
  const hasChat = Boolean(state.status?.models?.chat?.provider);
  extract.checked = hasChat;
  extract.disabled = !hasChat;
  $("#capture-extract-note").textContent = hasChat
    ? "A second model proposes meanings. The source is marked."
    : "No chat model is configured. Add one in Bridge, or use explicit meanings.";
  dialog.showModal();
  requestAnimationFrame(() => $("#capture-text").focus());
}

async function submitCapture(event) {
  event.preventDefault();
  const text = $("#capture-text").value.trim();
  const error = $("#capture-error");
  error.textContent = "";
  if (!text) {
    error.textContent = "Write a message first.";
    $("#capture-text").focus();
    return;
  }
  const button = $("#capture-submit");
  button.disabled = true;
  try {
    const extract = $("#capture-extract").checked;
    const result = await apiFetch("/ingest", {
      method: "POST",
      body: {
        owner: state.owner,
        author_kind: "human",
        text,
        role: "user",
        source: "manual",
        extract,
      },
    });
    $("#capture-dialog").close();
    toast(
      result.degraded
        ? "Message stored; the local model did not complete the inference."
        : `Stored ${result.terms.length} term${result.terms.length === 1 ? "" : "s"} in the human lane.`,
      result.degraded ? "info" : "success"
    );
    await refreshAfterWrite({ preserveSheet: true });
  } catch (failure) {
    if (failure.code !== "unauthorized") error.textContent = failure.hint || failure.message;
  } finally {
    button.disabled = false;
  }
}

function openOwnerDialog() {
  const dialog = $("#owner-dialog");
  $("#owner-id").value = "";
  $("#owner-label").value = "";
  $("#owner-error").textContent = "";
  dialog.showModal();
  requestAnimationFrame(() => $("#owner-id").focus());
}

async function submitOwner(event) {
  event.preventDefault();
  const id = $("#owner-id").value.trim().toLowerCase();
  const label = $("#owner-label").value.trim();
  const error = $("#owner-error");
  error.textContent = "";
  const button = event.target.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const result = await apiFetch("/owners", {
      method: "POST",
      body: { owner: id, label: label || undefined },
    });
    state.owner = result.owner_id;
    localStorage.setItem(STORAGE.owner, result.owner_id);
    state.lexicon.query = "";
    state.lexicon.offset = 0;
    state.map.zoom = 1;
    $("#owner-dialog").close();
    await bootstrap();
    navigate("overview");
    toast(`Ledger ${ownerLabel(result.owner_id)} created.`, "success");
  } catch (failure) {
    if (failure.code !== "unauthorized") error.textContent = failure.hint || failure.message;
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Static event binding
// ---------------------------------------------------------------------------

function bindStaticEvents() {
  $("#auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const token = $("#auth-token").value.trim();
    const error = $("#auth-error");
    error.textContent = "";
    if (!token) {
      error.textContent = "Enter an access token.";
      return;
    }
    try {
      const response = await fetch(`${API}/status`, {
        headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
        cache: "no-store",
      });
      if (!response.ok) {
        error.textContent = response.status === 401 ? "That credential is not valid." : "The service did not accept that token.";
        return;
      }
      localStorage.setItem(STORAGE.token, token);
      await bootstrap();
    } catch {
      error.textContent = "The local service is not reachable.";
    }
  });

  $("#owner-select").addEventListener("change", (event) => {
    const value = event.target.value;
    if (value === "__new__") {
      event.target.value = state.owner;
      openOwnerDialog();
      return;
    }
    setOwner(value);
  });

  for (const button of document.querySelectorAll(".scope-seg button[data-scope]")) {
    button.addEventListener("click", () => setScope(button.dataset.scope));
  }
  $("#model-select").addEventListener("change", (event) => setModel(event.target.value));
  $("#theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    for (const view of state.liveMaps) view.refresh();
  });

  for (const selector of ["#capture-open", "#mobile-capture"]) {
    const element = $(selector);
    if (element) element.addEventListener("click", openCapture);
  }
  $("#sheet-close").addEventListener("click", closeSheet);
  $("#sheet-scrim").addEventListener("click", closeSheet);
  $("#capture-form").addEventListener("submit", submitCapture);
  $("#owner-form").addEventListener("submit", submitOwner);
  for (const button of document.querySelectorAll("[data-close-dialog]")) {
    button.addEventListener("click", () => {
      const dialog = button.closest("dialog");
      if (dialog) dialog.close();
    });
  }
  $("#token-copy").addEventListener("click", async () => {
    const ok = await copyText($("#token-value").textContent || "");
    toast(ok ? "Token copied." : "Could not copy the token.", ok ? "success" : "error", 2500);
  });
  window.addEventListener("hashchange", handleHashChange);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.sheet.open) closeSheet();
  });
}

init();
