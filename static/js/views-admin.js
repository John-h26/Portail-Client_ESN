/* ==========================================================================
   VUE — API & AUDIT (ADMIN ESN)
   ========================================================================== */
import {
  $, $$, api, badge, clearSession, closeDrawer, closeModal, copyText, debounce,
  download, emptyState, esc, fmtDate, fmtDateTime, openModal, qs, registerView,
  setBusy, showLogin, state, toast,
} from "./core.js";
import { applyBranding, applyDemoMode, getBranding, loadBranding } from "./branding.js";

let initialized = false;
let activePanel = "tokens";
let auditRows = [];
let auditFilters = { search: "", action: "", actor: "" };
let backups = [];
let demoModeEnabled = false;

const DELIVERY_TONES = { sent: "green", pending: "amber", failed: "red" };

function deliveryBadge(status) {
  return badge({ sent: "Envoyé", pending: "En attente", failed: "Échec" }[status] || status, DELIVERY_TONES[status] || "slate");
}

function actorBadge(type) {
  return badge({ user: "Utilisateur", api: "API", system: "Système" }[type] || type, { user: "blue", api: "indigo", system: "slate" }[type] || "slate");
}

/* ------------------------------- Supervision ----------------------------- */
async function loadOverview() {
  try {
    const data = await api("/admin/overview");
    const c = data.counters;
    const items = [
      ["Clients actifs", c.clients, "Tenants", "indigo"],
      ["Utilisateurs actifs", c.users_active, `${c.users_pending} en attente`, "green"],
      ["Équipements", c.assets, "Parc total", ""],
      ["Demandes ouvertes", c.requests_open, "En cours", "amber"],
      ["Clés actives", c.tokens_active, "API d'ingestion", "indigo"],
      ["Webhooks en attente", c.webhooks_pending, `${c.webhooks_sent} envoyés`, "amber"],
      ["Audit 24 h", c.audit_24h, "Événements", ""],
      ["Comptes en attente", c.users_pending, "Activation", "amber"],
    ];
    $("#admin-counters").innerHTML = items.map(([label, value, meta, tone]) => `
      <div class="card kpi-box ${tone}">
        <span class="kpi-title">${esc(label)}</span>
        <span class="kpi-num">${esc(value)}</span>
        <span class="kpi-meta">${esc(meta)}</span>
      </div>`).join("");
  } catch (err) {
    $("#admin-counters").innerHTML = `<div class="card card-body" style="grid-column:1/-1;">${emptyState(err.message, "⚠️")}</div>`;
  }
}

/* --------------------------------- Tokens -------------------------------- */
async function loadTokens() {
  try {
    const rows = await api("/admin/api-tokens");
    const tbody = $("#tokens-tbody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8">${emptyState("Aucune clé d'API.", "🔑")}</td></tr>`;
      return;
    }
    tbody.innerHTML = rows.map((token) => {
      const revoked = Boolean(token.revoked_at);
      const expired = token.expires_at && new Date(token.expires_at) < new Date();
      const status = revoked
        ? badge("Révoquée", "red")
        : expired ? badge("Expirée", "amber") : badge("Active", "green");
      const scopes = token.scopes || [];
      return `
        <tr>
          <td><div class="cell-main">${esc(token.label)}</div><div class="cell-sub">${esc(token.created_by_email || "")}</div></td>
          <td><code>${esc(token.token_prefix)}…</code></td>
          <td>${esc(token.client_name || "Tous les clients")}${token.client_code ? `<div class="cell-sub">${esc(token.client_code)}</div>` : ""}</td>
          <td><div class="pill-list">${scopes.map((scope) => badge(scope, scope === "write" ? "indigo" : "blue")).join("")}</div></td>
          <td>${esc(fmtDateTime(token.created_at))}</td>
          <td>${esc(fmtDateTime(token.last_used_at))}</td>
          <td>${status}</td>
          <td class="actions">
            ${!revoked ? `<button class="btn btn-danger-soft btn-sm" data-token-revoke="${esc(token.id)}">Révoquer</button>` : "—"}
          </td>
        </tr>`;
    }).join("");
    $$("[data-token-revoke]").forEach((button) => {
      button.addEventListener("click", () => revokeToken(button.dataset.tokenRevoke));
    });
  } catch (err) {
    $("#tokens-tbody").innerHTML = `<tr><td colspan="8">${emptyState(err.message, "⚠️")}</td></tr>`;
  }
}

function openTokenForm() {
  openModal({
    title: "Générer une clé d'API",
    body: `
      <form id="token-form">
        <div class="form-grid">
          <div class="form-col span-2"><label>Libellé *</label><input class="input" name="label" required placeholder="Connecteur RMM production"></div>
          <div class="form-col"><label>Client</label><select class="select" name="client_id"><option value="">Tous les clients</option>${state.clients.map((client) => `<option value="${esc(client.id)}">${esc(client.name)} (${esc(client.code)})</option>`).join("")}</select></div>
          <div class="form-col"><label>Expiration</label><input class="input" type="date" name="expires_at"></div>
          <div class="form-col span-2">
            <label>Scopes *</label>
            <div class="check-row">
              <label class="check-item"><input type="checkbox" name="scopes" value="read" checked> Lecture</label>
              <label class="check-item"><input type="checkbox" name="scopes" value="write"> Écriture</label>
            </div>
            <span class="hint">La clé complète ne sera affichée qu'une seule fois après création.</span>
          </div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="token-save">Générer la clé</button>`,
  });

  const save = $("#token-save");
  save.addEventListener("click", async () => {
    const form = $("#token-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const scopes = data.getAll("scopes");
    if (!scopes.length) { toast("Sélectionnez au moins un scope.", "error"); return; }
    const expires = data.get("expires_at");
    const payload = {
      label: String(data.get("label")).trim(),
      client_id: data.get("client_id") || null,
      scopes,
      expires_at: expires ? `${expires}T23:59:59` : null,
    };
    setBusy(save, true);
    try {
      const result = await api("/admin/api-tokens", { method: "POST", body: payload });
      toast("Clé d'API générée.");
      openTokenResult(result);
      await loadTokens();
      await loadOverview();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

function openTokenResult(result) {
  openModal({
    title: "Clé d'API générée",
    size: "sm",
    body: `
      <p style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px;">
        ${esc(result.warning || "Cette clé ne sera plus affichée.")}
      </p>
      <div class="api-token-box">
        <strong>${esc(result.label)}</strong>
        <code id="new-token-value">${esc(result.token)}</code>
      </div>
      <p class="card-note" style="margin-top:10px;">Scopes : ${(result.scopes || []).map((s) => badge(s, "indigo")).join(" ")}</p>`,
    footer: `<button class="btn btn-secondary" id="copy-token">Copier la clé</button><button class="btn btn-primary" data-close-modal>Fermer</button>`,
  });
  $("#copy-token")?.addEventListener("click", () => copyText(result.token));
}

function revokeToken(tokenId) {
  if (!window.confirm("Révoquer définitivement cette clé d'API ? Les connecteurs qui l'utilisent seront bloqués.")) return;
  api(`/admin/api-tokens/${tokenId}`, { method: "DELETE" })
    .then(() => { toast("Clé d'API révoquée."); return Promise.all([loadTokens(), loadOverview()]); })
    .catch((err) => toast(err.message, "error"));
}

/* --------------------------------- Audit --------------------------------- */
async function loadAudit() {
  try {
    const data = await api(`/admin/audit${qs({
      client_id: state.clientFilter,
      action: auditFilters.action,
      actor_type: auditFilters.actor,
      search: auditFilters.search,
      limit: 200,
    })}`);
    auditRows = data.items || [];
    $("#audit-count").textContent = data.total ?? auditRows.length;
    const tbody = $("#audit-tbody");
    if (!auditRows.length) {
      tbody.innerHTML = `<tr><td colspan="7">${emptyState("Aucune entrée d'audit pour ces filtres.", "📋")}</td></tr>`;
      return;
    }
    tbody.innerHTML = auditRows.map((row, index) => {
      const details = row.details && typeof row.details === "object" ? JSON.stringify(row.details) : String(row.details || "");
      return `
        <tr>
          <td style="white-space:nowrap;">${esc(fmtDateTime(row.occurred_at))}</td>
          <td><div>${actorBadge(row.actor_type)}</div><div class="cell-sub">${esc(row.actor_email || "—")}</div></td>
          <td><code>${esc(row.action)}</code></td>
          <td>${esc(row.resource_type || "—")}<div class="cell-sub"><code>${esc(row.resource_id || "")}</code></div></td>
          <td>${esc(row.client_name || "—")}</td>
          <td><code>${esc(row.ip || "—")}</code></td>
          <td>
            <span class="card-note" style="display:inline-block;max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle;">${esc(details || "—")}</span>
            ${details ? `<button class="link-btn" data-audit-detail="${index}" style="margin-left:6px;">Voir</button>` : ""}
          </td>
        </tr>`;
    }).join("");
    $$("[data-audit-detail]").forEach((button) => {
      button.addEventListener("click", () => openAuditDetail(auditRows[Number(button.dataset.auditDetail)]));
    });
  } catch (err) {
    $("#audit-tbody").innerHTML = `<tr><td colspan="7">${emptyState(err.message, "⚠️")}</td></tr>`;
  }
}

function openAuditDetail(row) {
  const details = row?.details && typeof row.details === "object"
    ? JSON.stringify(row.details, null, 2)
    : String(row?.details || "{}");
  openModal({
    title: "Détail de l'événement d'audit",
    size: "lg",
    body: `
      <div class="detail-grid" style="margin-bottom:14px;">
        <div class="detail-item"><div class="detail-label">Action</div><div class="detail-value"><code>${esc(row?.action || "—")}</code></div></div>
        <div class="detail-item"><div class="detail-label">Acteur</div><div class="detail-value">${actorBadge(row?.actor_type)} ${esc(row?.actor_email || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Ressource</div><div class="detail-value">${esc(row?.resource_type || "—")} <code>${esc(row?.resource_id || "")}</code></div></div>
        <div class="detail-item"><div class="detail-label">Client</div><div class="detail-value">${esc(row?.client_name || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Date serveur</div><div class="detail-value">${esc(fmtDateTime(row?.occurred_at))}</div></div>
        <div class="detail-item"><div class="detail-label">Adresse IP</div><div class="detail-value"><code>${esc(row?.ip || "—")}</code></div></div>
      </div>
      <div class="json-box"><pre>${esc(details)}</pre></div>`,
    footer: `<button class="btn btn-primary" data-close-modal>Fermer</button>`,
  });
}

/* -------------------------------- Webhooks ------------------------------- */
async function loadWebhooks() {
  try {
    const [endpoints, deliveries, received] = await Promise.all([
      api("/admin/webhook-endpoints"),
      api("/admin/webhook-deliveries?limit=100"),
      api("/admin/webhook-received?limit=20"),
    ]);

    const endpointsBody = $("#webhook-endpoints-tbody");
    endpointsBody.innerHTML = endpoints.length ? endpoints.map((endpoint) => `
      <tr>
        <td><div class="cell-main">${esc(endpoint.label)}</div></td>
        <td><code style="font-size:11px;word-break:break-all;">${esc(endpoint.url)}</code></td>
        <td>${esc(endpoint.client_name || "Tous les clients")}</td>
        <td>${badge(String(endpoint.deliveries || 0), "blue")}</td>
        <td>${endpoint.is_active ? badge("Actif", "green") : badge("Inactif", "slate")}</td>
        <td>${esc(fmtDateTime(endpoint.created_at))}</td>
      </tr>`).join("") : `<tr><td colspan="6">${emptyState("Aucun endpoint webhook.", "🔌")}</td></tr>`;

    const deliveriesBody = $("#webhook-deliveries-tbody");
    deliveriesBody.innerHTML = deliveries.length ? deliveries.map((delivery) => `
      <tr>
        <td>${esc(delivery.id)}</td>
        <td><div class="cell-main">${esc(delivery.endpoint_label)}</div><div class="cell-sub">${esc(delivery.url || "")}</div></td>
        <td><code>${esc(delivery.request_ref || "—")}</code></td>
        <td>${deliveryBadge(delivery.status)}</td>
        <td>${esc(delivery.attempts)}</td>
        <td>${esc(delivery.response_code || "—")}</td>
        <td>${esc(fmtDateTime(delivery.sent_at))}</td>
        <td><span class="card-note">${esc(delivery.last_error || "—")}</span></td>
      </tr>`).join("") : `<tr><td colspan="8">${emptyState("Aucune livraison pour le moment.", "📨")}</td></tr>`;

    const receivedBox = $("#webhook-received-list");
    receivedBox.innerHTML = received.length ? received.map((item) => `
      <div class="progress-card">
        <div class="pc-head">
          <div class="pc-title">Payload #${esc(item.id)}</div>
          <div class="card-note">${esc(fmtDateTime(item.received_at))}</div>
        </div>
        <div class="card-note" style="margin-bottom:6px;">Signature HMAC : <code>${esc(item.signature || "—")}</code></div>
        <div class="json-box" style="max-height:220px;"><pre>${esc(JSON.stringify(item.payload, null, 2))}</pre></div>
      </div>`).join("") : emptyState("Aucun payload reçu par le simulateur PSA.", "📥");
  } catch (err) {
    $("#webhook-endpoints-tbody").innerHTML = `<tr><td colspan="6">${emptyState(err.message, "⚠️")}</td></tr>`;
    $("#webhook-deliveries-tbody").innerHTML = `<tr><td colspan="8">${emptyState("Chargement impossible.", "⚠️")}</td></tr>`;
    $("#webhook-received-list").innerHTML = emptyState("Chargement impossible.", "⚠️");
  }
}

function openWebhookForm() {
  openModal({
    title: "Ajouter un endpoint webhook",
    body: `
      <form id="webhook-form">
        <div class="form-grid">
          <div class="form-col span-2"><label>Libellé *</label><input class="input" name="label" required placeholder="PSA — Production"></div>
          <div class="form-col span-2"><label>URL cible *</label><input class="input" type="url" name="url" required placeholder="http://127.0.0.1:8000/api/v1/dev/webhook-sink"></div>
          <div class="form-col"><label>Client</label><select class="select" name="client_id"><option value="">Tous les clients</option>${state.clients.map((client) => `<option value="${esc(client.id)}">${esc(client.name)} (${esc(client.code)})</option>`).join("")}</select></div>
          <div class="form-col"><label>Secret HMAC *</label><input class="input" name="secret" required minlength="8" placeholder="secret-partage"></div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="webhook-save">Créer l'endpoint</button>`,
  });

  const save = $("#webhook-save");
  save.addEventListener("click", async () => {
    const form = $("#webhook-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      label: String(data.get("label")).trim(),
      url: String(data.get("url")).trim(),
      secret: String(data.get("secret")),
      client_id: data.get("client_id") || null,
    };
    setBusy(save, true);
    try {
      await api("/admin/webhook-endpoints", { method: "POST", body: payload });
      toast("Endpoint webhook créé.");
      closeModal();
      await loadWebhooks();
      await loadOverview();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

/* ------------------------------ Synchronisation -------------------------- */
async function loadSync() {
  try {
    const rows = await api("/admin/sync-logs?limit=100");
    const tbody = $("#sync-tbody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="6">${emptyState("Aucun appel d'API d'ingestion enregistré.", "🔄")}</td></tr>`;
      return;
    }
    tbody.innerHTML = rows.map((row) => {
      const details = row.details && typeof row.details === "object" ? JSON.stringify(row.details) : String(row.details || "");
      return `
        <tr>
          <td style="white-space:nowrap;">${esc(fmtDateTime(row.occurred_at))}</td>
          <td><code>${esc(row.action)}</code></td>
          <td>${esc(row.resource_type || "—")}<div class="cell-sub"><code>${esc(row.resource_id || "")}</code></div></td>
          <td>${esc(row.client_name || "—")}</td>
          <td><code>${esc(row.actor_email || "—")}</code></td>
          <td><span class="card-note">${esc(details || "—")}</span></td>
        </tr>`;
    }).join("");
  } catch (err) {
    $("#sync-tbody").innerHTML = `<tr><td colspan="6">${emptyState(err.message, "⚠️")}</td></tr>`;
  }
}

/* ------------------------------ Branding ------------------------------ */
async function loadPortalSettings() {
  await loadBranding();
  const settings = getBranding();
  $("#brand-name").value = settings.brand_name || "";
  $("#brand-logo-path").value = settings.logo_path || "";
}

async function savePortalSettings() {
  const button = $("#brand-save");
  const payload = { brand_name: String($("#brand-name").value || "").trim(), logo_path: String($("#brand-logo-path").value || "").trim() };
  if (!payload.brand_name) { toast("Le nom du portail est obligatoire.", "error"); return; }
  setBusy(button, true);
  try {
    const data = await api("/admin/portal-settings", { method: "PUT", body: payload });
    applyBranding({ brand_name: data.brand_name, logo_path: data.logo_path });
    toast("Branding du portail mis à jour.");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setBusy(button, false);
  }
}

/* ------------------------------ Maintenance ----------------------------- */
function confirmResetData() {
  openModal({
    title: "Réinitialiser les données ?",
    body: `
      <p class="detail-value" style="margin-bottom:10px;">
        Cette action supprime <strong>toutes</strong> les données et recharge le jeu de démonstration.
      </p>
      <p class="card-note">
        Les sessions en cours et les jetons API personnalisés seront invalidés. Les comptes de démonstration
        (mot de passe <strong>Demo!2026</strong>) seront recréés.
      </p>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-danger-soft" id="reset-data-confirm">Confirmer la réinitialisation</button>`,
  });
  $("#reset-data-confirm")?.addEventListener("click", runResetData);
}

async function runResetData() {
  const button = $("#reset-data-confirm");
  setBusy(button, true, "Réinitialisation…");
  try {
    await api("/admin/reset-data", { method: "POST" });
    clearSession();
    closeModal();
    closeDrawer();
    showLogin();
    toast("Données de démonstration réinitialisées. Reconnectez-vous.");
  } catch (err) {
    toast(err.message, "error");
    setBusy(button, false);
  }
}

/* ------------------------------ Mode démo -------------------------------- */
function setDemoModeUI(enabled) {
  demoModeEnabled = Boolean(enabled);
  applyDemoMode(demoModeEnabled);
  const badgeEl = $("#demo-mode-badge");
  if (badgeEl) {
    badgeEl.textContent = demoModeEnabled ? "Activé" : "Désactivé";
    badgeEl.className = `badge ${demoModeEnabled ? "badge-green" : "badge-slate"}`;
  }
  const button = $("#demo-mode-toggle");
  if (button) button.textContent = demoModeEnabled ? "Désactiver le mode démo" : "Activer le mode démo";
}

async function loadDemoMode() {
  try {
    const data = await api("/admin/demo-mode");
    setDemoModeUI(data.enabled);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function toggleDemoMode() {
  const button = $("#demo-mode-toggle");
  setBusy(button, true, "Traitement…");
  try {
    const data = await api("/admin/demo-mode", { method: "PUT", body: { enabled: !demoModeEnabled } });
    setBusy(button, false);
    setDemoModeUI(data.enabled);
    toast(data.enabled ? "Mode démonstration activé." : "Mode démonstration désactivé.");
  } catch (err) {
    setBusy(button, false);
    toast(err.message, "error");
  }
}

/* ------------------------------- Sauvegardes ----------------------------- */
function fmtBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} o`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} Ko`;
  return `${(value / (1024 * 1024)).toFixed(1)} Mo`;
}

async function loadBackups() {
  const tbody = $("#backups-tbody");
  if (!tbody) return;
  try {
    const data = await api("/admin/backups");
    backups = data.items || [];
    renderBackups();
  } catch (err) {
    backups = [];
    tbody.innerHTML = `<tr><td colspan="4">${emptyState(err.message, "⚠️")}</td></tr>`;
  }
}

function renderBackups() {
  const tbody = $("#backups-tbody");
  if (!tbody) return;
  if (!backups.length) {
    tbody.innerHTML = `<tr><td colspan="4">${emptyState("Aucune sauvegarde pour le moment.", "💾")}</td></tr>`;
    return;
  }
  tbody.innerHTML = backups.map((item) => `
    <tr>
      <td><span class="cell-main">${esc(item.name)}</span></td>
      <td>${esc(fmtBytes(item.size))}</td>
      <td>${esc(fmtDateTime(item.modified_at))}</td>
      <td>
        <div class="header-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-backup-download>Télécharger</button>
          <button type="button" class="btn btn-danger-soft btn-sm" data-backup-restore>Restaurer</button>
        </div>
      </td>
    </tr>`).join("");

  tbody.querySelectorAll("tr").forEach((row, index) => {
    const item = backups[index];
    if (!item) return;
    row.querySelector("[data-backup-download]")?.addEventListener("click", () => downloadBackup(item.name));
    row.querySelector("[data-backup-restore]")?.addEventListener("click", () => confirmRestore(item.name));
  });
}

async function createBackup() {
  const button = $("#backup-create");
  setBusy(button, true, "Sauvegarde…");
  try {
    const info = await api("/admin/backups", { method: "POST" });
    toast(`Sauvegarde ${info.name} créée (${info.tables} tables).`);
    await loadBackups();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setBusy(button, false);
  }
}

async function downloadBackup(name) {
  try {
    await download(`/admin/backups/${encodeURIComponent(name)}`, name);
  } catch (err) {
    toast(err.message, "error");
  }
}

function confirmRestore(name) {
  openModal({
    title: "Restaurer cette sauvegarde ?",
    body: `
      <p class="detail-value" style="margin-bottom:10px;">
        La sauvegarde <strong>${esc(name)}</strong> va remplacer <strong>toutes</strong> les données actuelles.
      </p>
      <p class="card-note">
        Les sessions en cours seront invalidées : vous devrez vous reconnecter après la restauration.
        Action réservée au profil <strong>Admin ESN</strong> et journalisée dans l'audit.
      </p>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-danger-soft" id="restore-confirm">Restaurer la sauvegarde</button>`,
  });
  $("#restore-confirm")?.addEventListener("click", () => runRestore(name));
}

async function runRestore(name) {
  const button = $("#restore-confirm");
  setBusy(button, true, "Restauration…");
  try {
    const info = await api("/admin/restore", { method: "POST", body: { name } });
    clearSession();
    closeModal();
    closeDrawer();
    showLogin();
    toast(`Sauvegarde restaurée (${info.rows} lignes). Reconnectez-vous.`);
  } catch (err) {
    toast(err.message, "error");
    setBusy(button, false);
  }
}

async function loadMaintenance() {
  await Promise.all([loadDemoMode(), loadBackups()]);
}

/* --------------------------------- Panneaux ------------------------------ */
async function loadPanel(panel = activePanel) {
  if (panel === "tokens") await loadTokens();
  if (panel === "branding") await loadPortalSettings();
  if (panel === "audit") await loadAudit();
  if (panel === "webhooks") await loadWebhooks();
  if (panel === "sync") await loadSync();
  if (panel === "maintenance") await loadMaintenance();
}

function switchPanel(panel) {
  activePanel = panel;
  $$("#admin-tabs .tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.adminTab === panel));
  $$(".admin-panel").forEach((element) => element.classList.toggle("hidden", element.id !== `admin-panel-${panel}`));
  loadPanel(panel).catch((err) => toast(err.message, "error"));
}

export function initAdmin() {
  if (initialized) return;
  initialized = true;

  $$("#admin-tabs .tab").forEach((tab) => {
    tab.addEventListener("click", () => switchPanel(tab.dataset.adminTab));
  });
  $("#token-add")?.addEventListener("click", openTokenForm);
  $("#webhook-add")?.addEventListener("click", openWebhookForm);
  $("#brand-save")?.addEventListener("click", savePortalSettings);
  $("#reset-data")?.addEventListener("click", confirmResetData);
  $("#backup-create")?.addEventListener("click", createBackup);
  $("#demo-mode-toggle")?.addEventListener("click", toggleDemoMode);

  $("#audit-search")?.addEventListener("input", debounce((event) => {
    auditFilters.search = event.target.value.trim();
    loadAudit();
  }, 300));
  $("#audit-action")?.addEventListener("input", debounce((event) => {
    auditFilters.action = event.target.value.trim();
    loadAudit();
  }, 300));
  $("#audit-actor")?.addEventListener("change", (event) => {
    auditFilters.actor = event.target.value;
    loadAudit();
  });
}

registerView("admin", async () => {
  initAdmin();
  await loadOverview();
  await loadPanel();
});

registerView("doc-esn", async () => {
  /* Contenu statique : aucun chargement réseau nécessaire. */
});
