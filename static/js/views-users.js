/* ==========================================================================
   VUE — UTILISATEURS & RBAC
   ========================================================================== */
import {
  $, $$, api, badge, closeModal, copyText, debounce, emptyState, esc, fmtDate,
  fmtDateTime, openDrawer, openModal, qs, registerView, roleBadge, setBusy,
  state, statusBadge, toast,
} from "./core.js";
import { openRequestDrawer } from "./views-requests.js";

const filters = { client: "ALL", role: "ALL", status: "ALL", search: "" };
let currentUsers = [];
let initialized = false;

const ROLE_VALUES = ["admin", "manager", "viewer", "user"];
const STATUS_VALUES = [["active", "Actif"], ["pending", "En attente"], ["suspended", "Suspendu"], ["archived", "Archivé"]];

function canManage() {
  return ["admin", "manager"].includes(state.user?.role);
}

function clientOptions(selected, allowEmpty = false) {
  const empty = allowEmpty ? `<option value="">— Aucun —</option>` : "";
  return empty + state.clients.map((client) => `
    <option value="${esc(client.id)}" ${client.id === selected ? "selected" : ""}>
      ${esc(client.name)} (${esc(client.code)})
    </option>`).join("");
}

function populateClientFilter() {
  const select = $("#users-client");
  if (!select) return;
  select.innerHTML = `<option value="ALL">Tous les clients</option>` +
    state.clients.map((client) => `<option value="${esc(client.id)}">${esc(client.name)}</option>`).join("");
  select.value = filters.client;
}

function renderUsers(data) {
  currentUsers = data.items || [];
  const roleCounts = data.role_counts || {};
  $("#users-count").textContent = data.total ?? currentUsers.length;
  $("#users-summary").textContent = Object.entries(roleCounts)
    .map(([role, count]) => `${roleBadge(role)} ${count}`).join(" · ") || "Périmètre filtré";

  const tbody = $("#users-tbody");
  if (!currentUsers.length) {
    tbody.innerHTML = `<tr><td colspan="6">${emptyState("Aucun utilisateur ne correspond aux filtres.", "👤")}</td></tr>`;
    $("#users-footer").innerHTML = "";
    return;
  }

  const staff = canManage();
  tbody.innerHTML = currentUsers.map((user) => {
    const clientNames = (user.client_names || []).join(", ") || "—";
    const targetIsAdmin = user.role === "admin";
    const editable = staff && !(state.user.role === "manager" && targetIsAdmin);
    const canArchive = staff && user.id !== state.user.id && !(state.user.role === "manager" && targetIsAdmin);
    return `
      <tr>
        <td>
          <div class="cell-main">${esc(user.full_name)}</div>
          <div class="cell-sub">${esc(user.email)}${user.matricule ? ` · ${esc(user.matricule)}` : ""}</div>
          <div class="cell-sub">${esc(user.job_title || "—")}${user.department ? ` · ${esc(user.department)}` : ""}</div>
        </td>
        <td>${esc(clientNames)}</td>
        <td>${roleBadge(user.role)}</td>
        <td>${statusBadge(user.status)}</td>
        <td>${badge(String(user.assets_count || 0), user.assets_count ? "blue" : "slate")}</td>
        <td class="actions">
          <button class="btn btn-secondary btn-sm" data-user-profile="${esc(user.id)}">Profil</button>
          ${editable ? `<button class="btn btn-ghost btn-sm" data-user-edit="${esc(user.id)}">Modifier</button>` : ""}
          ${editable ? `<button class="btn btn-ghost btn-sm" data-user-reset="${esc(user.id)}" title="Réinitialiser le mot de passe">Mot de passe</button>` : ""}
          ${canArchive ? `<button class="btn btn-danger-soft btn-sm" data-user-archive="${esc(user.id)}">Archiver</button>` : ""}
        </td>
      </tr>`;
  }).join("");

  tbody.querySelectorAll("[data-user-profile]").forEach((button) => {
    button.addEventListener("click", () => openUserProfile(button.dataset.userProfile));
  });
  tbody.querySelectorAll("[data-user-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const user = currentUsers.find((item) => item.id === button.dataset.userEdit);
      if (user) openUserForm(user);
    });
  });
  tbody.querySelectorAll("[data-user-reset]").forEach((button) => {
    button.addEventListener("click", () => resetPassword(button.dataset.userReset));
  });
  tbody.querySelectorAll("[data-user-archive]").forEach((button) => {
    button.addEventListener("click", () => archiveUser(button.dataset.userArchive));
  });

  $("#users-footer").innerHTML = `
    <span>${esc(String(data.total ?? currentUsers.length))} compte(s) dans le périmètre</span>
    <span>Page ${esc(String(data.page || 1))} · ${currentUsers.length} affiché(s)</span>`;
}

async function loadUsers() {
  try {
    const data = await api(`/users${qs({
      client_id: filters.client,
      role: filters.role,
      status: filters.status,
      search: filters.search,
      page: 1,
      page_size: 200,
    })}`);
    renderUsers(data);
  } catch (err) {
    $("#users-tbody").innerHTML = `<tr><td colspan="6">${emptyState(err.message, "⚠️")}</td></tr>`;
    toast(err.message, "error");
  }
}

/* ------------------------------ Formulaire ------------------------------- */
function clientCheckboxes(selectedIds) {
  return state.clients.map((client) => `
    <label class="check-item">
      <input type="checkbox" name="client_ids" value="${esc(client.id)}" ${selectedIds.includes(client.id) ? "checked" : ""}>
      ${esc(client.name)}
    </label>`).join("");
}

function openUserForm(user = null) {
  const editing = Boolean(user);
  const allowedRoles = ROLE_VALUES.filter((role) => state.user.role === "admin" || role !== "admin");
  const selectedClients = user?.client_ids || (user?.primary_client_id ? [user.primary_client_id] : []);
  const primary = user?.primary_client_id || (state.clientFilter !== "ALL" ? state.clientFilter : "");
  const requireClient = (user?.role || "user") !== "admin";

  openModal({
    title: editing ? `Modifier ${user.full_name}` : "Ajouter un utilisateur",
    size: "lg",
    body: `
      <form id="user-form">
        <div class="form-grid">
          <div class="form-col"><label>Nom complet *</label><input class="input" name="full_name" required value="${esc(user?.full_name || "")}" maxlength="160"></div>
          <div class="form-col"><label>Adresse e-mail *</label><input class="input" type="email" name="email" required value="${esc(user?.email || "")}" placeholder="prenom.nom@client.fr"></div>
          <div class="form-col"><label>Profil *</label><select class="select" name="role" id="user-role">${allowedRoles.map((role) => `<option value="${role}" ${user?.role === role ? "selected" : ""}>${esc({ admin: "Admin ESN", manager: "Gestionnaire", viewer: "Gestionnaire lecture seule", user: "User" }[role])}</option>`).join("")}</select></div>
          <div class="form-col"><label>Statut</label><select class="select" name="status">${STATUS_VALUES.map(([value, label]) => `<option value="${value}" ${user?.status === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
          <div class="form-col"><label>Client principal ${requireClient ? "*" : ""}</label><select class="select" name="primary_client_id" id="user-primary-client">${clientOptions(primary, true)}</select></div>
          <div class="form-col"><label>Matricule</label><input class="input" name="matricule" value="${esc(user?.matricule || "")}"></div>
          <div class="form-col"><label>Poste</label><input class="input" name="job_title" value="${esc(user?.job_title || "")}"></div>
          <div class="form-col"><label>Service / département</label><input class="input" name="department" value="${esc(user?.department || "")}"></div>
          <div class="form-col"><label>Responsable</label><input class="input" name="manager_name" value="${esc(user?.manager_name || "")}"></div>
          <div class="form-col"><label>Téléphone</label><input class="input" name="phone" value="${esc(user?.phone || "")}"></div>
          <div class="form-col span-2">
            <label>Clients rattachés (accès multi-clients)</label>
            <div class="check-row" id="user-clients">${clientCheckboxes(selectedClients)}</div>
            <span class="hint">Le client principal est automatiquement rattaché. Le profil User reste limité à sa propre fiche.</span>
          </div>
          ${editing ? "" : `<div class="form-col span-2"><label>Mot de passe initial (facultatif)</label><input class="input" type="password" name="password" minlength="10" autocomplete="new-password" placeholder="Laisser vide pour générer un mot de passe temporaire"><span class="hint">10 caractères minimum, majuscule, minuscule, chiffre et caractère spécial.</span></div>`}
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="user-save">${editing ? "Enregistrer" : "Créer l'utilisateur"}</button>`,
  });

  $("#user-primary-client")?.addEventListener("change", (event) => {
    const box = $("#user-clients");
    const id = event.target.value;
    if (!id) return;
    const checkbox = box?.querySelector(`input[value="${CSS.escape(id)}"]`);
    if (checkbox) checkbox.checked = true;
  });

  const save = $("#user-save");
  save.addEventListener("click", async () => {
    const form = $("#user-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      full_name: String(data.get("full_name")).trim(),
      email: String(data.get("email")).trim(),
      role: data.get("role"),
      status: data.get("status"),
      primary_client_id: data.get("primary_client_id") || null,
      job_title: String(data.get("job_title") || "").trim() || null,
      department: String(data.get("department") || "").trim() || null,
      manager_name: String(data.get("manager_name") || "").trim() || null,
      phone: String(data.get("phone") || "").trim() || null,
      matricule: String(data.get("matricule") || "").trim() || null,
      client_ids: data.getAll("client_ids"),
    };
    if (payload.primary_client_id && !payload.client_ids.includes(payload.primary_client_id)) {
      payload.client_ids.push(payload.primary_client_id);
    }
    if (payload.role !== "admin" && !payload.primary_client_id) {
      toast("Un profil non Admin doit être rattaché à un client principal.", "error");
      return;
    }
    if (!editing) {
      const password = String(data.get("password") || "");
      if (password) payload.password = password;
    }

    setBusy(save, true);
    try {
      let result;
      if (editing) {
        result = await api(`/users/${user.id}`, { method: "PATCH", body: payload });
        toast("Utilisateur mis à jour.");
        closeModal();
        await loadUsers();
      } else {
        result = await api("/users", { method: "POST", body: payload });
        toast("Utilisateur créé.");
        closeModal();
        await loadUsers();
        if (result.temporary_password) showTemporaryPassword(result.full_name, result.temporary_password);
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

function showTemporaryPassword(name, password) {
  openModal({
    title: "Mot de passe temporaire généré",
    size: "sm",
    body: `
      <p style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px;">
        Communiquez ce mot de passe à <strong>${esc(name)}</strong>. Il ne sera plus affiché.
      </p>
      <div class="api-token-box"><strong>Mot de passe temporaire</strong><code>${esc(password)}</code></div>
      <p class="card-note" style="margin-top:10px;">Le compte est créé en statut « en attente » jusqu'à la première connexion.</p>`,
    footer: `<button type="button" class="btn btn-secondary" id="copy-temp-password">Copier</button><button type="button" class="btn btn-primary" data-close-modal>Fermer</button>`,
  });
  $("#copy-temp-password")?.addEventListener("click", () => copyText(password));
}

/* -------------------------------- Profil --------------------------------- */
async function openUserProfile(userId) {
  try {
    const profile = await api(`/users/${userId}/profile`);
    const user = profile.user;
    const assets = profile.assets || [];
    const licenses = profile.licenses || [];
    const requests = profile.requests || [];
    const edit = canManage() && !(state.user.role === "manager" && user.role === "admin");

    openDrawer({
      title: `
        <div class="modal-title">${esc(user.full_name)} ${roleBadge(user.role)}</div>
        <div class="card-note">${esc(user.email)} · ${statusBadge(user.status)}</div>`,
      body: `
        <div class="header-actions" style="margin-bottom:16px;">
          ${edit ? `<button class="btn btn-primary btn-sm" id="user-profile-edit">Modifier la fiche</button>` : ""}
        </div>
        <div class="detail-grid">
          <div class="detail-item"><div class="detail-label">Matricule</div><div class="detail-value">${esc(user.matricule || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Poste</div><div class="detail-value">${esc(user.job_title || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Service</div><div class="detail-value">${esc(user.department || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Responsable</div><div class="detail-value">${esc(user.manager_name || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Téléphone</div><div class="detail-value">${esc(user.phone || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Clients</div><div class="detail-value">${esc((user.client_names || []).join(", ") || "—")}</div></div>
          <div class="detail-item"><div class="detail-label">Dernière connexion</div><div class="detail-value">${esc(fmtDateTime(user.last_login_at))}</div></div>
          <div class="detail-item"><div class="detail-label">MFA</div><div class="detail-value">${badge(user.mfa_enabled ? "Activée" : "Désactivée", user.mfa_enabled ? "green" : "slate")}</div></div>
        </div>
        <div class="divider"></div>
        <h3 class="card-title" style="margin-bottom:8px;">Matériel affecté</h3>
        ${assets.length ? `
          <div class="stack">${assets.map((asset) => `
            <div class="info-row">
              <span><strong>${esc(asset.hostname || asset.serial_number)}</strong><div class="card-note">${esc(asset.model || "—")} · ${esc(asset.serial_number)}</div></span>
              <span>${statusBadge(asset.status)}<div class="card-note" style="text-align:right;margin-top:4px;">Garantie ${esc(fmtDate(asset.warranty_end))}</div></span>
            </div>`).join("")}</div>`
        : emptyState("Aucun équipement affecté.", "💻")}
        <div class="divider"></div>
        <h3 class="card-title" style="margin-bottom:8px;">Licences actives</h3>
        ${licenses.length
          ? `<div class="pill-list">${licenses.map((license) => badge(license.label, "indigo")).join("")}</div>`
          : emptyState("Aucune licence affectée.", "🔑")}
        <div class="divider"></div>
        <h3 class="card-title" style="margin-bottom:8px;">Demandes récentes</h3>
        ${requests.length ? `
          <div class="stack">${requests.map((request) => `
            <button class="link-btn" data-profile-request="${esc(request.id)}" style="text-align:left;">
              ${esc(request.ref)} · ${esc(request.subject || "—")}
              <span class="card-note" style="display:block;">${esc(fmtDate(request.created_at))} · ${statusBadge(request.status)}</span>
            </button>`).join("")}</div>`
        : emptyState("Aucune demande.", "🗂️")}`,
    });

    $("#user-profile-edit")?.addEventListener("click", () => openUserForm(user));
    $$("[data-profile-request]").forEach((button) => {
      button.addEventListener("click", () => openRequestDrawer(button.dataset.profileRequest));
    });
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ------------------------------- Actions --------------------------------- */
function resetPassword(userId) {
  const user = currentUsers.find((item) => item.id === userId);
  if (!user) return;
  if (!window.confirm(`Réinitialiser le mot de passe de ${user.full_name} ? Le compte repassera en attente.`)) return;
  api(`/users/${userId}/reset-password`, { method: "POST" })
    .then((result) => showTemporaryPassword(user.full_name, result.temporary_password))
    .then(loadUsers)
    .catch((err) => toast(err.message, "error"));
}

function archiveUser(userId) {
  const user = currentUsers.find((item) => item.id === userId);
  if (!user) return;
  if (!window.confirm(`Archiver le compte de ${user.full_name} ? Ses équipements seront remis en stock.`)) return;
  api(`/users/${userId}`, { method: "DELETE" })
    .then(() => { toast("Utilisateur archivé."); return loadUsers(); })
    .catch((err) => toast(err.message, "error"));
}

/* -------------------------------- Init ----------------------------------- */
export function initUsers() {
  if (initialized) return;
  initialized = true;
  populateClientFilter();
  $("#users-client")?.addEventListener("change", (event) => { filters.client = event.target.value; loadUsers(); });
  $("#users-role")?.addEventListener("change", (event) => { filters.role = event.target.value; loadUsers(); });
  $("#users-status")?.addEventListener("change", (event) => { filters.status = event.target.value; loadUsers(); });
  $("#users-search")?.addEventListener("input", debounce((event) => {
    filters.search = event.target.value.trim();
    loadUsers();
  }, 300));
  $("#users-add")?.addEventListener("click", () => openUserForm());
}

registerView("utilisateurs", async () => {
  initUsers();
  populateClientFilter();
  await loadUsers();
});
