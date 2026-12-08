/* ==========================================================================
   VUE — FORMULAIRES & DEMANDES
   ========================================================================== */
import {
  $, $$, api, badge, closeDrawer, closeModal, download, emptyState, esc,
  fmtDate, fmtDateTime, openDrawer, openModal, priorityBadge, qs, registerView,
  requestStatusLabel, requestTypeBadge, setBusy, state, statusBadge, toast, todayISO,
} from "./core.js";

const TRANSITIONS = {
  submitted: ["in_progress", "waiting_client", "cancelled"],
  in_progress: ["waiting_client", "closed", "cancelled"],
  waiting_client: ["in_progress", "closed", "cancelled"],
  closed: ["in_progress"],
  cancelled: ["submitted", "in_progress"],
};

const PAYLOAD_LABELS = {
  full_name: "Collaborateur",
  arrival_date: "Date d'arrivée",
  effective_date: "Date effective de départ",
  job_title: "Poste",
  department: "Service / département",
  email: "E-mail professionnel",
  equipment: "Équipement souhaité",
  license: "Licence / accès",
  notes: "Remarques",
  due_date: "Échéance souhaitée",
  priority: "Priorité",
  restitution: "Restitution du matériel",
  transfer_to: "Transfert des données vers",
  assigned_assets: "Matériel affecté",
  active_licenses: "Licences actives",
  asset_label: "Équipement concerné",
  psa_ticket: "Ticket PSA",
};

let activeTab = "onboarding";
let requestStatusFilter = "ALL";
let initialized = false;
let requestRows = [];

function fileSize(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} o`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} Ko`;
  return `${(n / (1024 * 1024)).toFixed(1)} Mo`;
}

function clientOptions(selected) {
  return state.clients.map((client) => `
    <option value="${esc(client.id)}" ${client.id === selected ? "selected" : ""}>
      ${esc(client.name)} (${esc(client.code)})
    </option>`).join("");
}

function preferredClientId() {
  if (state.clientFilter && state.clientFilter !== "ALL") return state.clientFilter;
  return state.clients[0]?.id || "";
}

/* --------------------------- Gestion des formulaires --------------------- */
function applyFormMode() {
  if (!state.user) return;
  const role = state.user.role;
  const viewer = role === "viewer";
  const user = role === "user";

  $("#form-readonly")?.classList.toggle("hidden", !viewer);
  $("#forms-column")?.classList.toggle("hidden", viewer);
  $("#form-tabs")?.classList.toggle("hidden", viewer);
  const layout = $("#forms-layout");
  if (layout) layout.style.gridTemplateColumns = viewer ? "1fr" : "";

  $$(".tab[data-form-tab]").forEach((tab) => {
    tab.classList.toggle("hidden", user && tab.dataset.formTab !== "specific");
  });

  if (user) activeTab = "specific";
  if (!["onboarding", "specific", "offboarding"].includes(activeTab)) activeTab = "onboarding";

  $$(".tab[data-form-tab]").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.formTab === activeTab);
  });
  $$(".form-panel").forEach((panel) => {
    panel.classList.toggle("hidden", viewer || panel.id !== `form-${activeTab}`);
  });
  $("#form-no-create")?.classList.add("hidden");
}

export function setFormTab(tab) {
  ensureInit();
  if (state.user?.role === "user") tab = "specific";
  if (state.user?.role === "viewer") return;
  activeTab = tab;
  applyFormMode();
}

async function fillClientSelects() {
  const preferred = preferredClientId();
  ["onb-client", "spec-client", "off-client"].forEach((id) => {
    const select = document.getElementById(id);
    if (!select) return;
    const previous = select.value;
    select.innerHTML = clientOptions(previous || preferred);
    select.disabled = state.user?.role === "user";
  });

  const offClient = $("#off-client");
  await loadClientUsers(offClient?.value, $("#off-user"), "— Sélectionner —");
  await loadClientUsers($("#spec-client")?.value, $("#spec-target"), "— Aucun —");
}

async function loadClientUsers(clientId, select, placeholder) {
  if (!select) return;
  const previous = select.value;
  select.innerHTML = `<option value="">${esc(placeholder)}</option>`;
  if (!clientId) return;
  try {
    const data = await api(`/users${qs({ client_id: clientId, page: 1, page_size: 200 })}`);
    const users = (data.items || []).filter((user) => user.role !== "admin" && user.status !== "archived");
    select.insertAdjacentHTML("beforeend", users.map((user) => `
      <option value="${esc(user.id)}" ${user.id === previous ? "selected" : ""}>
        ${esc(user.full_name)}${user.job_title ? ` — ${esc(user.job_title)}` : ""}
      </option>`).join(""));
  } catch (_) {
    /* liste optionnelle */
  }
}

async function updateOffboardingPrefill() {
  const panel = $("#off-prefill");
  const userId = $("#off-user")?.value;
  if (!panel) return;
  if (!userId) {
    panel.innerHTML = "Sélectionnez un utilisateur pour pré-remplir son poste, son matériel et ses licences.";
    return;
  }
  panel.innerHTML = `<span class="spinner" style="border-color:#cbd5e1;border-top-color:#2563eb;"></span> Chargement du profil…`;
  try {
    const profile = await api(`/users/${userId}/profile`);
    const user = profile.user;
    const assets = profile.assets || [];
    const licenses = profile.licenses || [];
    panel.innerHTML = `
      <strong>${esc(user.full_name)}</strong> — ${esc(user.job_title || "Poste non renseigné")} · ${esc(user.department || "Service non renseigné")}<br>
      <span class="card-note">${esc(user.email)}</span>
      <div style="margin-top:8px;">
        <strong>Matériel :</strong> ${assets.length
          ? esc(assets.map((a) => `${a.hostname || a.serial_number} (${a.model || "—"})`).join(", "))
          : "aucun équipement affecté"}
      </div>
      <div style="margin-top:4px;"><strong>Licences :</strong> ${licenses.length
        ? esc(licenses.map((l) => l.label).join(", "))
        : "aucune licence active"}</div>`;
  } catch (err) {
    panel.innerHTML = `<span style="color:var(--danger);">${esc(err.message)}</span>`;
  }
}

/* ------------------------------ Soumissions ------------------------------ */
async function submitRequest(form, type, button) {
  if (!form.reportValidity()) return;
  const data = new FormData(form);
  const clientId = data.get("client_id");
  let payload = null;

  if (type === "onboarding") {
    const fullName = String(data.get("full_name") || "").trim();
    if (!fullName) { toast("Le prénom et le nom sont obligatoires.", "error"); return; }
    payload = {
      type,
      client_id: clientId,
      priority: "normal",
      payload: {
        full_name: fullName,
        arrival_date: data.get("arrival_date"),
        job_title: String(data.get("job_title") || "").trim(),
        department: String(data.get("department") || "").trim(),
        email: String(data.get("email") || "").trim(),
        equipment: data.get("equipment"),
        license: data.get("license"),
        notes: String(data.get("notes") || "").trim(),
      },
    };
  } else if (type === "specific") {
    const subject = String(data.get("subject") || "").trim();
    const description = String(data.get("description") || "").trim();
    if (!subject || !description) {
      toast("L'objet et la description sont obligatoires.", "error");
      return;
    }
    const target = data.get("target_user_id") || null;
    payload = {
      type,
      client_id: clientId,
      priority: data.get("priority") || "normal",
      subject,
      description,
      target_user_id: target,
      payload: {
        object: subject,
        description,
        due_date: data.get("due_date") || null,
      },
    };
  } else {
    const target = data.get("target_user_id");
    if (!target) { toast("Sélectionnez l'utilisateur à offboarder.", "error"); return; }
    payload = {
      type,
      client_id: clientId,
      priority: "normal",
      target_user_id: target,
      payload: {
        effective_date: data.get("effective_date"),
        restitution: data.get("restitution"),
        transfer_to: String(data.get("transfer_to") || "").trim(),
        notes: String(data.get("notes") || "").trim(),
      },
    };
  }

  setBusy(button, true, "Enregistrement…");
  try {
    const created = await api("/requests", { method: "POST", body: payload });
    const hooks = created.webhook_deliveries ?? 0;
    toast(`Demande ${created.ref} créée${hooks ? ` · ${hooks} webhook(s) programmé(s)` : ""}.`);
    form.reset();
    if (type === "onboarding") $("#onb-date").value = todayISO(7);
    if (type === "offboarding") {
      $("#off-date").value = todayISO(30);
      $("#off-prefill").innerHTML = "Sélectionnez un utilisateur pour pré-remplir son poste, son matériel et ses licences.";
    }
    await loadRequests();
    openRequestDrawer(created.id);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setBusy(button, false);
  }
}

/* ------------------------------ Liste demandes --------------------------- */
function renderRequests(data) {
  requestRows = data.items || [];
  const tbody = $("#requests-tbody");
  const navCount = $("#nav-req-count");
  if (navCount) navCount.textContent = data.total ?? requestRows.length;

  if (!requestRows.length) {
    tbody.innerHTML = `<tr><td colspan="4">${emptyState("Aucune demande pour ce filtre.", "🗂️")}</td></tr>`;
  } else {
    tbody.innerHTML = requestRows.map((row) => `
      <tr data-request-open="${esc(row.id)}" style="cursor:pointer;">
        <td><span class="cell-main">${esc(row.ref)}</span></td>
        <td>${requestTypeBadge(row.type)}</td>
        <td>
          <div class="cell-main">${esc(row.subject || "—")}</div>
          <div class="cell-sub">${esc(row.client_name || "")} · ${priorityBadge(row.priority)}</div>
        </td>
        <td>${statusBadge(row.status)}</td>
      </tr>`).join("");
  }

  $("#requests-footer").innerHTML = `
    <span>${esc(String(data.total ?? requestRows.length))} demande(s)</span>
    <span>${requestRows.length} affichée(s)</span>`;

  tbody.querySelectorAll("[data-request-open]").forEach((row) => {
    row.addEventListener("click", () => openRequestDrawer(row.dataset.requestOpen));
  });
}

async function loadRequests() {
  try {
    const data = await api(`/requests${qs({
      client_id: state.clientFilter,
      status: requestStatusFilter,
      page: 1,
      page_size: 100,
    })}`);
    renderRequests(data);
  } catch (err) {
    $("#requests-tbody").innerHTML = `<tr><td colspan="4">${emptyState(err.message, "⚠️")}</td></tr>`;
    toast(err.message, "error");
  }
}

/* ------------------------------ Tiroir demande --------------------------- */
function renderPayload(payload) {
  if (!payload || typeof payload !== "object") return "";
  const skip = new Set(["description", "object", "user_id", "asset_id", "priority"]);
  const entries = [];
  const seen = new Set();

  Object.keys(PAYLOAD_LABELS).forEach((key) => {
    if (!(key in payload)) return;
    seen.add(key);
    let value = payload[key];
    if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) return;
    if (key === "assigned_assets" && Array.isArray(value)) {
      value = value.map((asset) => `${asset.hostname || asset.serial_number}${asset.model ? ` (${asset.model})` : ""}`).join(", ");
    } else if (Array.isArray(value)) {
      value = value.join(", ");
    } else if (typeof value === "object") {
      value = JSON.stringify(value);
    }
    const label = PAYLOAD_LABELS[key];
    const display = ["arrival_date", "effective_date", "due_date"].includes(key) ? fmtDate(value) : value;
    entries.push(`<tr><td>${esc(label)}</td><td>${esc(display)}</td></tr>`);
  });

  Object.entries(payload).forEach(([key, value]) => {
    if (seen.has(key) || skip.has(key) || value === null || value === "" || value === undefined) return;
    if (Array.isArray(value) && !value.length) return;
    let display = value;
    if (Array.isArray(value)) display = value.map((v) => typeof v === "object" ? JSON.stringify(v) : v).join(", ");
    else if (typeof value === "object") display = JSON.stringify(value);
    entries.push(`<tr><td>${esc(key)}</td><td>${esc(display)}</td></tr>`);
  });

  return entries.length ? `<table class="kv-table">${entries.join("")}</table>` : emptyState("Aucune donnée complémentaire.", "📋");
}

function renderRequestDrawer(detail) {
  const role = state.user?.role;
  const isAdmin = role === "admin";
  const canComment = role !== "viewer";
  const canManage = ["admin", "manager"].includes(role);
  const transitions = canManage ? (TRANSITIONS[detail.status] || []) : [];

  const attachments = detail.attachments || [];
  const attachmentHtml = attachments.length
    ? `<div class="stack">${attachments.map((att) => `
        <div class="info-row">
          <span>${esc(att.filename)} <span class="card-note">· ${esc(fileSize(att.size_bytes))} · ${esc(fmtDateTime(att.created_at))}</span></span>
          <button class="btn btn-secondary btn-sm" data-attachment-download="${esc(att.id)}">Télécharger</button>
        </div>`).join("")}</div>`
    : emptyState("Aucune pièce jointe.", "📎");

  const events = detail.events || [];
  const timeline = events.length
    ? `<div class="timeline">${events.map((event) => {
        const isComment = event.status_from === event.status_to || (!event.status_from && !event.status_to);
        const title = event.status_from && event.status_to && event.status_from !== event.status_to
          ? `${requestStatusLabel(event.status_from)} → ${requestStatusLabel(event.status_to)}`
          : isComment ? "Commentaire" : requestStatusLabel(event.status_to);
        return `
          <div class="timeline-item">
            <div class="timeline-title">${esc(title)}</div>
            <div class="timeline-meta">${esc(event.actor_name || event.actor_email || "Système")} · ${esc(fmtDateTime(event.created_at))}</div>
            ${event.comment ? `<div class="timeline-comment">${esc(event.comment)}</div>` : ""}
          </div>`;
      }).join("")}</div>`
    : emptyState("Aucun événement.", "🕓");

  openDrawer({
    title: `
      <div class="modal-title">${esc(detail.ref)} ${statusBadge(detail.status)}</div>
      <div class="card-note">${esc(detail.subject || "")}</div>`,
    body: `
      ${isAdmin ? `<div class="header-actions" style="margin-bottom:12px;"><button class="btn btn-secondary btn-sm" id="req-admin-edit">Modifier la demande</button></div>` : ""}
      <div class="detail-grid">
        <div class="detail-item"><div class="detail-label">Type</div><div class="detail-value">${requestTypeBadge(detail.type, detail.type_label)}</div></div>
        <div class="detail-item"><div class="detail-label">Priorité</div><div class="detail-value">${priorityBadge(detail.priority)}</div></div>
        <div class="detail-item"><div class="detail-label">Client</div><div class="detail-value">${esc(detail.client_name || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Créée par</div><div class="detail-value">${esc(detail.created_by_name || detail.created_by_email || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Créée le</div><div class="detail-value">${esc(fmtDateTime(detail.created_at))}</div></div>
        <div class="detail-item"><div class="detail-label">Clôturée le</div><div class="detail-value">${esc(fmtDateTime(detail.closed_at))}</div></div>
        ${detail.psa_ticket_ref ? `<div class="detail-item"><div class="detail-label">Ticket PSA</div><div class="detail-value"><code>${esc(detail.psa_ticket_ref)}</code></div></div>` : ""}
        ${detail.target_user ? `<div class="detail-item"><div class="detail-label">Utilisateur concerné</div><div class="detail-value">${esc(detail.target_user.full_name)}<div class="card-note">${esc(detail.target_user.email)}</div></div></div>` : ""}
      </div>
      <div class="divider"></div>
      <h3 class="card-title" style="margin-bottom:6px;">Description</h3>
      <p class="detail-value pre" style="margin-bottom:14px;">${esc(detail.description || "Aucune description.")}</p>
      <h3 class="card-title" style="margin-bottom:6px;">Données du formulaire</h3>
      ${renderPayload(detail.payload)}
      <div class="divider"></div>
      <div class="card-head" style="padding:0 0 8px;border:none;">
        <h3 class="card-title">Pièces jointes</h3>
      </div>
      ${attachmentHtml}
      ${canComment ? `
        <div class="copy-row" style="margin-top:10px;">
          <input type="file" class="input" id="req-attachment-file">
          <button class="btn btn-secondary btn-sm" id="req-attachment-upload">Ajouter</button>
        </div>` : ""}
      <div class="divider"></div>
      <h3 class="card-title" style="margin-bottom:8px;">Fil de la demande</h3>
      ${timeline}
      ${canComment ? `
        <div class="form-col" style="margin-top:14px;">
          <label for="req-comment">Ajouter un commentaire</label>
          <textarea class="textarea" id="req-comment" rows="2" placeholder="Information complémentaire, échange avec le client…"></textarea>
          <div class="form-actions"><button class="btn btn-primary btn-sm" id="req-comment-save">Publier le commentaire</button></div>
        </div>` : ""}
      ${canManage ? `
        <div class="divider"></div>
        <div class="header-actions">
          ${transitions.length
            ? `<button class="btn btn-primary" id="req-status-open">Faire évoluer le statut</button>`
            : `<span class="card-note">Aucune transition disponible depuis le statut « ${esc(requestStatusLabel(detail.status))} ».</span>`}
        </div>` : ""}`,
  });

  $$("[data-attachment-download]").forEach((button) => {
    button.addEventListener("click", () => {
      download(`/requests/${detail.id}/attachments/${button.dataset.attachmentDownload}`, "piece-jointe")
        .catch((err) => toast(err.message, "error"));
    });
  });

  $("#req-comment-save")?.addEventListener("click", async () => {
    const text = $("#req-comment").value.trim();
    if (!text) { toast("Le commentaire est vide.", "error"); return; }
    const button = $("#req-comment-save");
    setBusy(button, true, "Publication…");
    try {
      await api(`/requests/${detail.id}/comments`, { method: "POST", body: { comment: text } });
      toast("Commentaire ajouté.");
      openRequestDrawer(detail.id);
      await loadRequests();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(button, false);
    }
  });

  $("#req-attachment-upload")?.addEventListener("click", async () => {
    const input = $("#req-attachment-file");
    if (!input.files.length) { toast("Sélectionnez un fichier.", "error"); return; }
    const formData = new FormData();
    formData.append("file", input.files[0]);
    const button = $("#req-attachment-upload");
    setBusy(button, true, "Envoi…");
    try {
      await api(`/requests/${detail.id}/attachments`, { method: "POST", body: formData });
      toast("Pièce jointe ajoutée.");
      openRequestDrawer(detail.id);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(button, false);
    }
  });

  $("#req-status-open")?.addEventListener("click", () => openStatusModal(detail, transitions));
  $("#req-admin-edit")?.addEventListener("click", () => openRequestEditModal(detail));
}

export async function openRequestDrawer(requestId) {
  try {
    const detail = await api(`/requests/${requestId}`);
    renderRequestDrawer(detail);
  } catch (err) {
    toast(err.message, "error");
  }
}

function openRequestEditModal(detail) {
  const priorities = [["low", "Basse"], ["normal", "Normale"], ["high", "Haute"]];
  openModal({
    title: `Modifier ${detail.ref}`,
    size: "lg",
    body: `
      <form id="request-edit-form">
        <div class="form-grid">
          <div class="form-col span-2"><label>Sujet *</label><input class="input" name="subject" required maxlength="200" value="${esc(detail.subject || "")}"></div>
          <div class="form-col"><label>Priorité</label><select class="select" name="priority">${priorities.map(([value, label]) => `<option value="${value}" ${detail.priority === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        </div>
        <div class="form-col" style="margin-top:12px;">
          <label>Description</label>
          <textarea class="textarea" name="description" rows="5">${esc(detail.description || "")}</textarea>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="request-edit-save">Enregistrer</button>`,
  });

  const save = $("#request-edit-save");
  save.addEventListener("click", async () => {
    const form = $("#request-edit-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      subject: String(data.get("subject")).trim(),
      priority: data.get("priority"),
      description: String(data.get("description") || "").trim() || null,
    };
    setBusy(save, true);
    try {
      await api(`/requests/${detail.id}`, { method: "PATCH", body: payload });
      toast("Demande mise à jour.");
      closeModal();
      await loadRequests();
      openRequestDrawer(detail.id);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

function openStatusModal(detail, transitions) {
  openModal({
    title: `Faire évoluer ${detail.ref}`,
    body: `
      <form id="status-form">
        <div class="form-grid">
          <div class="form-col span-2"><label>Nouveau statut *</label>
            <select class="select" name="status" required>
              ${transitions.map((status) => `<option value="${status}">${esc(requestStatusLabel(status))}</option>`).join("")}
            </select>
          </div>
          <div class="form-col span-2"><label>Commentaire (facultatif)</label>
            <textarea class="textarea" name="comment" rows="3" placeholder="Précisez l'action réalisée ou l'information transmise…"></textarea>
          </div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="status-save">Mettre à jour le statut</button>`,
  });

  $("#status-save").addEventListener("click", async () => {
    const form = $("#status-form");
    const data = new FormData(form);
    const status = data.get("status");
    if (!status) return;
    const button = $("#status-save");
    setBusy(button, true);
    try {
      await api(`/requests/${detail.id}/status`, {
        method: "PATCH",
        body: { status, comment: String(data.get("comment") || "").trim() || null },
      });
      toast(`Statut mis à jour : ${requestStatusLabel(status)}.`);
      closeModal();
      await loadRequests();
      openRequestDrawer(detail.id);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(button, false);
    }
  });
}

/* -------------------------------- Init ----------------------------------- */
export function initRequests() { ensureInit(); }

function ensureInit() {
  if (initialized) return;
  initialized = true;

  $("#onb-date").value = todayISO(7);
  $("#spec-due").value = todayISO(14);
  $("#off-date").value = todayISO(30);

  $("#off-client")?.addEventListener("change", (event) => {
    loadClientUsers(event.target.value, $("#off-user"), "— Sélectionner —");
    $("#off-prefill").innerHTML = "Sélectionnez un utilisateur pour pré-remplir son poste, son matériel et ses licences.";
  });
  $("#spec-client")?.addEventListener("change", (event) => {
    loadClientUsers(event.target.value, $("#spec-target"), "— Aucun —");
  });
  $("#off-user")?.addEventListener("change", updateOffboardingPrefill);

  $("#form-onboarding")?.addEventListener("submit", (event) => {
    event.preventDefault();
    submitRequest(event.currentTarget, "onboarding", event.currentTarget.querySelector("button[type=submit]"));
  });
  $("#form-specific")?.addEventListener("submit", (event) => {
    event.preventDefault();
    submitRequest(event.currentTarget, "specific", event.currentTarget.querySelector("button[type=submit]"));
  });
  $("#form-offboarding")?.addEventListener("submit", (event) => {
    event.preventDefault();
    submitRequest(event.currentTarget, "offboarding", event.currentTarget.querySelector("button[type=submit]"));
  });

  $("#req-status-filter")?.addEventListener("change", (event) => {
    requestStatusFilter = event.target.value;
    loadRequests();
  });

  $("#form-tabs")?.addEventListener("click", (event) => {
    const tab = event.target.closest("[data-form-tab]");
    if (tab) setFormTab(tab.dataset.formTab);
  });
}

registerView("formulaires", async () => {
  ensureInit();
  try {
    await fillClientSelects();
    applyFormMode();
    await loadRequests();
  } catch (err) {
    toast(err.message, "error");
  }
});
