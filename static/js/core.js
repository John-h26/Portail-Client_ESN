/* ==========================================================================
   PORTAIL CLIENT ESN — NOYAU SPA
   État global, client API, authentification, navigation, helpers UI.
   ========================================================================== */

export const API_BASE = "/api/v1";
export const TOKEN_KEY = "esn_portal_token";

export const state = {
  token: localStorage.getItem(TOKEN_KEY) || "",
  user: null,
  clients: [],
  clientFilter: "ALL",
  view: "dashboard",
  mfaPolicy: null,
  loaders: {},
};

const VIEW_TITLES = {
  dashboard: "Tableau de bord",
  parc: "Parc Informatique",
  contrats: "Abonnements & Contrats",
  formulaires: "Formulaires",
  utilisateurs: "Utilisateurs & RBAC",
  faq: "FAQ Client",
  "doc-esn": "Documentation ESN",
  admin: "API & Audit",
};

/* ------------------------------- DOM utils ------------------------------- */
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export function esc(value) {
  if (value === null || value === undefined) return "";
  return String(value).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

export function qs(params = {}) {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "" && value !== "ALL") {
      sp.set(key, value);
    }
  });
  const text = sp.toString();
  return text ? `?${text}` : "";
}

export function initials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "—";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function debounce(fn, delay = 250) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

/* ------------------------------ Format dates ----------------------------- */
export function fmtDate(value) {
  if (!value) return "—";
  const raw = String(value);
  const datePart = raw.slice(0, 10);
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(datePart);
  if (match) return `${match[3]}/${match[2]}/${match[1]}`;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString("fr-FR");
}

export function fmtDateTime(value) {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return fmtDate(value);
  return d.toLocaleString("fr-FR", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

export function daysFromNow(value) {
  if (!value) return null;
  const d = new Date(String(value).slice(0, 10) + "T00:00:00");
  if (Number.isNaN(d.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d - today) / 86400000);
}

export function todayISO(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return d.toISOString().slice(0, 10);
}

export function fmtQty(value, unit) {
  const n = Number(value || 0);
  const text = Number.isInteger(n) ? String(n) : n.toFixed(1).replace(".", ",");
  return unit ? `${text} ${unit}` : text;
}

/* -------------------------------- Badges --------------------------------- */
const STATUS_LABELS = {
  submitted: "Soumise", in_progress: "En cours", waiting_client: "En attente client",
  closed: "Clôturée", cancelled: "Annulée",
  active: "Actif", expiring: "Échéance proche", ended: "Terminé", suspended: "Suspendu",
  pending: "En attente", archived: "Archivé",
  in_service: "En service", in_stock: "En stock", in_repair: "En réparation", returned: "Restitué",
};

const STATUS_TONES = {
  submitted: "blue", in_progress: "amber", waiting_client: "indigo",
  closed: "green", cancelled: "slate",
  active: "green", expiring: "amber", ended: "slate", suspended: "red",
  pending: "amber", archived: "slate",
  in_service: "green", in_stock: "blue", in_repair: "amber", returned: "slate",
};

const ROLE_TONES = { admin: "indigo", manager: "blue", viewer: "amber", user: "slate" };
const TYPE_TONES = { onboarding: "blue", specific: "indigo", offboarding: "amber" };
const PRIORITY_LABELS = { low: "Basse", normal: "Normale", high: "Élevée" };
const PRIORITY_TONES = { low: "slate", normal: "blue", high: "red" };

export const ROLE_LABELS = {
  admin: "Admin ESN", manager: "Gestionnaire", viewer: "Gestionnaire lecture seule", user: "User",
};

export const ASSET_TYPE_LABELS = {
  laptop: "PC Portable", desktop: "PC Fixe", mac: "Mac", mobile: "Mobile", other: "Autre",
};

export const CONTRACT_TYPE_LABELS = {
  hours_pack: "Carnet d'heures", unlimited: "Forfait illimité", tickets_pack: "Pack tickets", regie: "Régie",
};

export function badge(label, tone = "slate", extra = "") {
  return `<span class="badge badge-${esc(tone)} ${extra}">${esc(label)}</span>`;
}

export function statusBadge(status) {
  return badge(STATUS_LABELS[status] || status, STATUS_TONES[status] || "slate");
}

export function requestTypeBadge(type, label) {
  return badge(label || { onboarding: "Onboarding", specific: "Demande spécifique", offboarding: "Offboarding" }[type] || type, TYPE_TONES[type] || "slate");
}

export function priorityBadge(priority) {
  return badge(PRIORITY_LABELS[priority] || priority, PRIORITY_TONES[priority] || "slate");
}

export function roleBadge(role) {
  return badge(ROLE_LABELS[role] || role, ROLE_TONES[role] || "slate");
}

export function assetTypeLabel(type) {
  return ASSET_TYPE_LABELS[type] || type || "—";
}

export function contractTypeLabel(type) {
  return CONTRACT_TYPE_LABELS[type] || type || "—";
}

export function requestStatusLabel(status) {
  return STATUS_LABELS[status] || status;
}

export function emptyState(text, icon = "📭") {
  return `<div class="empty-state"><div style="font-size:22px;margin-bottom:4px;">${icon}</div>${esc(text)}</div>`;
}

export function warrantyBadge(asset) {
  if (!asset.warranty_end) return badge("Non renseignée", "slate");
  const diff = asset.warranty_days !== undefined && asset.warranty_days !== null
    ? Number(asset.warranty_days) : daysFromNow(asset.warranty_end);
  if (diff === null) return badge(fmtDate(asset.warranty_end), "slate");
  if (diff < 0) return badge(`Expirée (${fmtDate(asset.warranty_end)})`, "red");
  if (diff <= 90) return badge(`${diff} j restants`, "amber");
  return badge(fmtDate(asset.warranty_end), "green");
}

export function toneForPct(pct) {
  const value = Number(pct || 0);
  if (value >= 100) return "red";
  if (value >= 80) return "amber";
  return "green";
}

/* ---------------------------------- API ---------------------------------- */
function errorMessage(payload, fallback) {
  const detail = payload && payload.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg || item.message || JSON.stringify(item)).join(" · ");
  }
  if (detail && typeof detail === "object") return detail.message || detail.code || fallback;
  if (payload && payload.message) return payload.message;
  return fallback;
}

export async function api(path, options = {}) {
  const { method = "GET", body, headers = {} } = options;
  const config = { method, headers: { ...headers } };
  if (state.token) config.headers.Authorization = `Bearer ${state.token}`;
  if (body !== undefined) {
    if (body instanceof FormData) {
      config.body = body;
    } else {
      config.headers["Content-Type"] = "application/json";
      config.body = JSON.stringify(body);
    }
  }

  const response = await fetch(API_BASE + path, config);
  const contentType = response.headers.get("content-type") || "";
  let payload = null;
  if (contentType.includes("application/json")) {
    payload = await response.json().catch(() => null);
  } else {
    payload = await response.text().catch(() => "");
  }

  if (response.status === 401 && state.token && !path.startsWith("/auth/login")) {
    window.dispatchEvent(new CustomEvent("esn:unauthorized"));
  }
  if (!response.ok) {
    const err = new Error(errorMessage(payload, `Erreur ${response.status}`));
    err.status = response.status;
    err.payload = payload;
    err.code = payload && payload.detail && payload.detail.code;
    throw err;
  }
  return payload;
}

export async function download(path, fallbackName = "export") {
  const response = await fetch(API_BASE + path, {
    headers: state.token ? { Authorization: `Bearer ${state.token}` } : {},
  });
  if (!response.ok) {
    let payload = null;
    try { payload = await response.json(); } catch (_) { /* ignore */ }
    throw new Error(errorMessage(payload, `Téléchargement impossible (${response.status})`));
  }
  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const name = match ? match[1] : fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/* ------------------------------- Toasts ---------------------------------- */
let toastTimer = null;
export function toast(message, type = "success") {
  const el = $("#toast");
  if (!el) return;
  el.textContent = message;
  el.className = `toast ${type} visible`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("visible"), 4200);
}

/* --------------------------- Modale / tiroir ----------------------------- */
export function openModal({ title, body, footer = "", size = "" }) {
  const modal = $("#modal");
  const overlay = $("#modal-overlay");
  if (!modal || !overlay) return;
  modal.className = `modal${size ? ` modal-${size}` : ""}`;
  modal.innerHTML = `
    <div class="modal-head">
      <div class="modal-title">${title}</div>
      <button type="button" class="modal-close" data-close-modal aria-label="Fermer">✕</button>
    </div>
    <div class="modal-body">${body}</div>
    ${footer ? `<div class="modal-foot">${footer}</div>` : ""}`;
  overlay.classList.add("open");
  overlay.setAttribute("aria-hidden", "false");
  setTimeout(() => {
    const first = modal.querySelector("input:not([type=hidden]), select, textarea, button");
    if (first) first.focus();
  }, 40);
}

export function closeModal() {
  $("#modal-overlay")?.classList.remove("open");
  $("#modal-overlay")?.setAttribute("aria-hidden", "true");
}

export function openDrawer({ title, body }) {
  const drawer = $("#drawer");
  const overlay = $("#drawer-overlay");
  if (!drawer || !overlay) return;
  drawer.innerHTML = `
    <div class="drawer-head">
      <div>${title}</div>
      <button type="button" class="modal-close" data-close-drawer aria-label="Fermer">✕</button>
    </div>
    <div class="drawer-body">${body}</div>`;
  overlay.classList.add("open");
  overlay.setAttribute("aria-hidden", "false");
}

export function closeDrawer() {
  $("#drawer-overlay")?.classList.remove("open");
  $("#drawer-overlay")?.setAttribute("aria-hidden", "true");
}

export function setBusy(button, busy, busyLabel = "Traitement…") {
  if (!button) return;
  if (busy) {
    button.dataset.originalLabel = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `<span class="spinner"></span> ${esc(busyLabel)}`;
  } else {
    button.disabled = false;
    if (button.dataset.originalLabel) button.innerHTML = button.dataset.originalLabel;
  }
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (_) {
    const input = document.createElement("textarea");
    input.value = text;
    document.body.appendChild(input);
    input.select();
    document.execCommand("copy");
    input.remove();
  }
  toast("Copié dans le presse-papiers.");
}

/* ------------------------------- Auth / shell ---------------------------- */
export function saveSession(payload) {
  state.token = payload.access_token || state.token;
  state.user = payload.user || state.user;
  state.clients = payload.clients || state.clients || [];
  if (state.token) localStorage.setItem(TOKEN_KEY, state.token);
}

export function clearSession() {
  state.token = "";
  state.user = null;
  state.clients = [];
  state.clientFilter = "ALL";
  localStorage.removeItem(TOKEN_KEY);
}

export function showLogin(message = "") {
  $("#app-shell")?.classList.add("hidden");
  $("#login-screen")?.classList.remove("hidden");
  const error = $("#login-error");
  if (error) {
    if (message) {
      error.textContent = message;
      error.classList.remove("hidden");
    } else {
      error.classList.add("hidden");
    }
  }
}

export function showShell() {
  $("#login-screen")?.classList.add("hidden");
  $("#app-shell")?.classList.remove("hidden");
}

function applyRoleUI() {
  const role = state.user?.role || "user";
  const admin = role === "admin";
  const staff = admin || role === "manager";
  document.body.dataset.role = role;

  $("#nav-group-esn")?.classList.toggle("hidden", !admin);
  $("#nav-contrats")?.classList.toggle("hidden", role === "user");
  $$("[data-requires-contracts]").forEach((el) => el.classList.toggle("hidden", role === "user"));
  $$("[data-requires-exports]").forEach((el) => el.classList.toggle("hidden", role === "user"));
  $$("[data-requires-asset-write]").forEach((el) => el.classList.toggle("hidden", !staff));
  $$("[data-requires-user-manage]").forEach((el) => el.classList.toggle("hidden", !staff));
  $$("[data-admin-only]").forEach((el) => el.classList.toggle("hidden", !admin));
  $("#dash-new-request")?.classList.toggle("hidden", role === "viewer");
  $("#faq-new-request")?.classList.toggle("hidden", role === "viewer");
  $("#parc-export-csv")?.classList.toggle("hidden", role === "user");
  $("#parc-export-xlsx")?.classList.toggle("hidden", role === "user");
}

export function populateClientSelector() {
  const select = $("#client-select");
  if (!select) return;
  const clients = state.clients || [];
  const role = state.user?.role;

  if (role === "user") {
    const current = clients[0];
    select.innerHTML = current ? `<option value="${esc(current.id)}">${esc(current.name)}</option>` : "";
    select.disabled = true;
    state.clientFilter = current ? current.id : "ALL";
    $("#client-selector-box")?.classList.toggle("hidden", !current);
    return;
  }

  select.disabled = false;
  let html = "";
  if (role === "admin" || clients.length > 1) {
    html += `<option value="ALL">Tous les clients</option>`;
  }
  clients.forEach((client) => {
    html += `<option value="${esc(client.id)}">${esc(client.name)}</option>`;
  });
  select.innerHTML = html;

  if (clients.length === 1 && role !== "admin") {
    state.clientFilter = clients[0].id;
  }
  if (state.clientFilter !== "ALL" && !clients.some((c) => c.id === state.clientFilter)) {
    state.clientFilter = role === "admin" || clients.length > 1 ? "ALL" : (clients[0]?.id || "ALL");
  }
  select.value = state.clientFilter;
  $("#client-selector-box")?.classList.remove("hidden");
}

function renderUserIdentity() {
  const user = state.user;
  if (!user) return;
  const fullName = user.full_name || user.email;
  ["sidebar", "topbar"].forEach((scope) => {
    const initialsEl = document.getElementById(`${scope}-initials`);
    const nameEl = document.getElementById(`${scope}-name`);
    const roleEl = document.getElementById(`${scope}-role`);
    if (initialsEl) initialsEl.textContent = initials(fullName);
    if (nameEl) nameEl.textContent = fullName;
    if (roleEl) roleEl.textContent = user.role_label || ROLE_LABELS[user.role] || user.role;
  });
}

export function applySession(payload) {
  saveSession(payload);
  showShell();
  renderUserIdentity();
  applyRoleUI();
  populateClientSelector();
  refreshNavCounts();
}

export async function refreshNavCounts() {
  const clientId = state.clientFilter;
  try {
    const [assets, requests] = await Promise.all([
      api(`/assets${qs({ client_id: clientId, page: 1, page_size: 1 })}`),
      api(`/requests${qs({ client_id: clientId, page: 1, page_size: 1 })}`),
    ]);
    const parc = $("#nav-parc-count");
    const req = $("#nav-req-count");
    if (parc) parc.textContent = assets.total ?? 0;
    if (req) req.textContent = requests.total ?? 0;
  } catch (_) {
    /* compteurs silencieux */
  }
}

export function registerView(name, loader) {
  state.loaders[name] = loader;
}

export function navigate(name) {
  const role = state.user?.role;
  const adminOnly = ["doc-esn", "admin"];
  if (adminOnly.includes(name) && role !== "admin") {
    toast("Cette section est réservée au profil Admin ESN.", "error");
    name = "dashboard";
  }
  if (name === "contrats" && role === "user") {
    toast("Les contrats ne sont pas accessibles avec votre profil.", "error");
    name = "dashboard";
  }
  if (!state.loaders[name]) name = "dashboard";

  state.view = name;
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === name));
  $$(".view-panel").forEach((panel) => panel.classList.toggle("active", panel.id === `view-${name}`));
  const title = $("#topbar-title");
  if (title) title.textContent = VIEW_TITLES[name] || "Tableau de bord";
  $("#sidebar")?.classList.remove("open");
  window.scrollTo({ top: 0, behavior: "smooth" });

  Promise.resolve()
    .then(() => state.loaders[name]())
    .catch((err) => toast(err.message || "Chargement impossible.", "error"));
}

/* ----------------------------- Profil utilisateur ------------------------ */
function openProfileDrawer() {
  const user = state.user;
  if (!user) return;
  const clientNames = (state.clients || []).map((c) => c.name).join(", ") || "—";
  openDrawer({
    title: `<div class="modal-title">Mon profil</div>
      <div class="card-note">${esc(user.email)}</div>`,
    body: `
      <div class="detail-grid">
        <div class="detail-item"><div class="detail-label">Nom</div><div class="detail-value">${esc(user.full_name)}</div></div>
        <div class="detail-item"><div class="detail-label">Profil</div><div class="detail-value">${roleBadge(user.role)}</div></div>
        <div class="detail-item"><div class="detail-label">Statut</div><div class="detail-value">${statusBadge(user.status)}</div></div>
        <div class="detail-item"><div class="detail-label">Matricule</div><div class="detail-value">${esc(user.matricule || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Poste</div><div class="detail-value">${esc(user.job_title || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Service</div><div class="detail-value">${esc(user.department || "—")}</div></div>
        <div class="detail-item" style="grid-column:1/-1;"><div class="detail-label">Périmètre client</div><div class="detail-value">${esc(clientNames)}</div></div>
        <div class="detail-item"><div class="detail-label">MFA</div><div class="detail-value">${badge(user.mfa_enabled ? "Activée" : "Désactivée", user.mfa_enabled ? "green" : "slate")}</div></div>
        <div class="detail-item"><div class="detail-label">Dernière connexion</div><div class="detail-value">${esc(fmtDateTime(user.last_login_at))}</div></div>
      </div>
      <div class="divider"></div>
      <h3 class="card-title" style="margin-bottom:10px;">Changer le mot de passe</h3>
      <form id="profile-password-form">
        <div class="form-grid">
          <div class="form-col"><label>Mot de passe actuel</label><input class="input" type="password" name="current_password" required autocomplete="current-password"></div>
          <div class="form-col"><label>Nouveau mot de passe</label><input class="input" type="password" name="new_password" required minlength="10" autocomplete="new-password"><span class="hint">10 caractères, majuscule, minuscule, chiffre et caractère spécial.</span></div>
        </div>
        <div class="form-actions"><button type="submit" class="btn btn-primary">Mettre à jour</button></div>
      </form>`,
  });

  $("#profile-password-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    const data = Object.fromEntries(new FormData(form).entries());
    setBusy(button, true);
    try {
      await api("/auth/password", { method: "POST", body: data });
      toast("Mot de passe mis à jour.");
      form.reset();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(button, false);
    }
  });
}

/* ------------------------------ Global events ---------------------------- */
let globalEventsBound = false;

export function bindGlobalEvents() {
  if (globalEventsBound) return;
  globalEventsBound = true;

  document.addEventListener("click", (event) => {
    const nav = event.target.closest(".nav-item[data-view]");
    if (nav) { navigate(nav.dataset.view); return; }

    const goto = event.target.closest("[data-goto]");
    if (goto) { navigate(goto.dataset.goto); return; }

    if (event.target.closest("[data-close-modal]")) { closeModal(); return; }
    if (event.target.closest("[data-close-drawer]")) { closeDrawer(); return; }

    if (event.target.id === "modal-overlay") closeModal();
    if (event.target.id === "drawer-overlay") closeDrawer();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeModal();
      closeDrawer();
      $("#sidebar")?.classList.remove("open");
    }
  });

  $("#client-select")?.addEventListener("change", (event) => {
    state.clientFilter = event.target.value;
    refreshNavCounts();
    navigate(state.view);
  });

  $("#mobile-burger")?.addEventListener("click", () => $("#sidebar")?.classList.add("open"));
  $("#sidebar-close")?.addEventListener("click", () => $("#sidebar")?.classList.remove("open"));
  $("#user-chip")?.addEventListener("click", openProfileDrawer);

  $("#logout-btn")?.addEventListener("click", async () => {
    try { await api("/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ }
    clearSession();
    closeModal();
    closeDrawer();
    showLogin();
    toast("Vous êtes déconnecté.");
  });

  window.addEventListener("esn:unauthorized", () => {
    clearSession();
    closeModal();
    closeDrawer();
    showLogin("Votre session a expiré. Veuillez vous reconnecter.");
  });
}
