/* ==========================================================================
   VUE — PARC INFORMATIQUE
   ========================================================================== */
import {
  $, api, assetTypeLabel, badge, closeModal, debounce, download, emptyState, esc,
  fmtDate, fmtDateTime, fmtQty, openDrawer, openModal, qs, registerView, setBusy,
  state, statusBadge, toast, warrantyBadge,
} from "./core.js";

const filters = { search: "", type: "ALL", status: "ALL" };
let optionsLoaded = false;
let currentRows = [];

const MOVEMENT_LABELS = {
  created: "Création",
  assigned: "Affectation",
  unassigned: "Désaffectation",
  status_changed: "Changement de statut",
  updated: "Mise à jour",
};

function clientOptions(selected) {
  return state.clients.map((client) => `
    <option value="${esc(client.id)}" ${client.id === selected ? "selected" : ""}>
      ${esc(client.name)} (${esc(client.code)})
    </option>`).join("");
}

function defaultClientId() {
  if (state.clientFilter && state.clientFilter !== "ALL") return state.clientFilter;
  return state.clients[0]?.id || "";
}

function assetQuery() {
  return qs({
    client_id: state.clientFilter,
    search: filters.search,
    type: filters.type,
    status: filters.status,
    page: 1,
    page_size: 500,
  });
}

async function ensureOptions() {
  if (optionsLoaded) return;
  const data = await api("/assets/options");
  const typeSelect = $("#parc-type");
  const statusSelect = $("#parc-status");
  data.types.forEach((item) => {
    typeSelect.insertAdjacentHTML("beforeend", `<option value="${esc(item.value)}">${esc(item.label)}</option>`);
  });
  data.statuses.forEach((item) => {
    statusSelect.insertAdjacentHTML("beforeend", `<option value="${esc(item.value)}">${esc(item.label)}</option>`);
  });
  typeSelect.value = filters.type;
  statusSelect.value = filters.status;
  optionsLoaded = true;
}

function renderAssets(data) {
  currentRows = data.items || [];
  const tbody = $("#parc-tbody");
  $("#parc-count").textContent = data.total ?? currentRows.length;
  const navCount = $("#nav-parc-count");
  if (navCount) navCount.textContent = data.total ?? currentRows.length;
  $("#parc-summary").textContent = `${currentRows.length} ligne(s) affichée(s) · source PostgreSQL`;
  $("#parc-footer").innerHTML = `
    <span>${esc(String(data.total ?? currentRows.length))} équipement(s) dans le périmètre</span>
    <span>Filtres actifs : ${esc([filters.search && `« ${filters.search} »`, filters.type !== "ALL" && filters.type, filters.status !== "ALL" && filters.status].filter(Boolean).join(" · ") || "aucun")}</span>`;

  if (!currentRows.length) {
    tbody.innerHTML = `<tr><td colspan="8">${emptyState("Aucun équipement ne correspond aux filtres.", "💻")}</td></tr>`;
    return;
  }

  tbody.innerHTML = currentRows.map((asset) => `
    <tr>
      <td>
        <button type="button" class="link-btn" data-asset-open="${esc(asset.id)}">${esc(asset.hostname || "Sans nom")}</button>
        <div class="cell-sub">${esc([asset.brand, asset.model].filter(Boolean).join(" ") || "—")}</div>
      </td>
      <td><div class="cell-main">${esc(asset.client_name || "—")}</div><div class="cell-sub">${esc(asset.client_code || "")}</div></td>
      <td>${esc(asset.type_label || assetTypeLabel(asset.type))}</td>
      <td><code>${esc(asset.serial_number || "—")}</code></td>
      <td>
        <div class="cell-main">${esc(asset.assigned_user_name || "Non affecté")}</div>
        <div class="cell-sub">${esc(asset.assigned_user_email || "")}</div>
      </td>
      <td>${warrantyBadge(asset)}</td>
      <td>${statusBadge(asset.status)}</td>
      <td class="actions">
        <button type="button" class="btn btn-secondary btn-sm" data-asset-open="${esc(asset.id)}">Fiche</button>
        ${["admin", "manager"].includes(state.user?.role) ? `<button type="button" class="btn btn-ghost btn-sm" data-asset-edit="${esc(asset.id)}">Modifier</button>` : ""}
      </td>
    </tr>`).join("");

  tbody.querySelectorAll("[data-asset-open]").forEach((button) => {
    button.addEventListener("click", () => openAssetDrawer(button.dataset.assetOpen));
  });
  tbody.querySelectorAll("[data-asset-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const asset = currentRows.find((item) => item.id === button.dataset.assetEdit);
      if (asset) openAssetForm(asset);
    });
  });
}

async function loadAssets() {
  const data = await api(`/assets${assetQuery()}`);
  renderAssets(data);
}

async function refreshAll() {
  try {
    await loadAssets();
    const nav = $("#nav-parc-count");
    if (nav) nav.textContent = $("#parc-count").textContent;
  } catch (err) {
    $("#parc-tbody").innerHTML = `<tr><td colspan="8">${emptyState(err.message, "⚠️")}</td></tr>`;
    toast(err.message, "error");
  }
}

/* ------------------------------ Formulaire ------------------------------- */
async function fillAssignees(clientId, selectedId = "") {
  const select = $("#asset-assigned");
  if (!select || !clientId) return;
  select.innerHTML = `<option value="">— Non affecté —</option>`;
  try {
    const data = await api(`/users${qs({ client_id: clientId, page: 1, page_size: 200 })}`);
    const users = (data.items || []).filter((user) => user.role !== "admin");
    select.insertAdjacentHTML("beforeend", users.map((user) => `
      <option value="${esc(user.id)}" ${user.id === selectedId ? "selected" : ""}>
        ${esc(user.full_name)} — ${esc(user.email)}
      </option>`).join(""));
    if (selectedId) select.value = selectedId;
  } catch (_) {
    /* silencieux : l'affectation reste optionnelle */
  }
}

function openAssetForm(asset = null) {
  const editing = Boolean(asset);
  const manager = state.user?.role === "manager";
  const restricted = editing && manager;
  const selectedClient = asset?.client_id || defaultClientId();
  const statuses = [
    ["in_service", "En service"], ["in_stock", "En stock"],
    ["in_repair", "En réparation"], ["returned", "Restitué"],
  ];
  const types = [
    ["laptop", "PC Portable"], ["desktop", "PC Fixe"], ["mac", "Mac"],
    ["mobile", "Mobile"], ["other", "Autre"],
  ];

  const body = `
    <form id="asset-form">
      <div class="form-grid">
        ${editing && restricted
          ? `<div class="form-col span-2"><label>Client</label><input class="input" value="${esc(asset.client_name || "")}" disabled><span class="hint">Le profil Gestionnaire ne peut modifier que le statut et l'affectation.</span></div>`
          : `<div class="form-col"><label>Client *</label><select class="select" name="client_id" id="asset-client" ${editing ? "disabled" : ""} required>${clientOptions(selectedClient)}</select></div>`}
        <div class="form-col"><label>Numéro de série *</label><input class="input" name="serial_number" value="${esc(asset?.serial_number || "")}" ${restricted ? "disabled" : ""} required maxlength="120" placeholder="SN-…"></div>
        <div class="form-col"><label>Nom d'hôte</label><input class="input" name="hostname" value="${esc(asset?.hostname || "")}" ${restricted ? "disabled" : ""} placeholder="PC-ACME-01"></div>
        <div class="form-col"><label>Type</label><select class="select" name="type" ${restricted ? "disabled" : ""}>${types.map(([value, label]) => `<option value="${value}" ${asset?.type === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        <div class="form-col"><label>Marque</label><input class="input" name="brand" value="${esc(asset?.brand || "")}" ${restricted ? "disabled" : ""} placeholder="Dell"></div>
        <div class="form-col"><label>Modèle</label><input class="input" name="model" value="${esc(asset?.model || "")}" ${restricted ? "disabled" : ""} placeholder="Latitude 5440"></div>
        <div class="form-col"><label>Système d'exploitation</label><input class="input" name="os" value="${esc(asset?.os || "")}" ${restricted ? "disabled" : ""} placeholder="Windows 11 Pro"></div>
        <div class="form-col"><label>Date d'achat</label><input type="date" class="input" name="purchase_date" value="${esc(asset?.purchase_date?.slice(0, 10) || "")}" ${restricted ? "disabled" : ""}></div>
        <div class="form-col"><label>Fin de garantie</label><input type="date" class="input" name="warranty_end" value="${esc(asset?.warranty_end?.slice(0, 10) || "")}" ${restricted ? "disabled" : ""}></div>
        <div class="form-col"><label>Statut</label><select class="select" name="status">${statuses.map(([value, label]) => `<option value="${value}" ${asset?.status === value ? "selected" : (!asset && value === "in_stock" ? "selected" : "")}>${label}</option>`).join("")}</select></div>
        <div class="form-col span-2"><label>Utilisateur affecté</label><select class="select" name="assigned_user_id" id="asset-assigned"><option value="">— Non affecté —</option></select><span class="hint">L'utilisateur doit appartenir au même client que l'équipement.</span></div>
      </div>
    </form>`;

  openModal({
    title: editing ? "Modifier l'équipement" : "Ajouter un équipement",
    body,
    size: "lg",
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="asset-save">${editing ? "Enregistrer" : "Créer l'équipement"}</button>`,
  });

  if (!restricted) {
    $("#asset-client")?.addEventListener("change", (event) => fillAssignees(event.target.value));
  }
  fillAssignees(selectedClient, asset?.assigned_user_id || "");

  const save = $("#asset-save");
  save.addEventListener("click", async () => {
    const form = $("#asset-form");
    const data = new FormData(form);
    const payload = {};
    const fields = restricted
      ? ["status", "assigned_user_id"]
      : ["serial_number", "hostname", "type", "brand", "model", "os", "purchase_date", "warranty_end", "status", "assigned_user_id"];

    fields.forEach((field) => {
      const value = data.get(field);
      if (value === null) return;
      if (["purchase_date", "warranty_end", "assigned_user_id"].includes(field)) {
        payload[field] = value ? String(value) : null;
      } else if (["serial_number"].includes(field)) {
        payload[field] = String(value).trim();
      } else {
        payload[field] = String(value).trim() || null;
      }
    });

    if (!restricted) {
      if (!payload.serial_number) { toast("Le numéro de série est obligatoire.", "error"); return; }
    }
    if (!editing) payload.client_id = String(data.get("client_id") || selectedClient);

    setBusy(save, true, editing ? "Enregistrement…" : "Création…");
    try {
      if (editing) {
        await api(`/assets/${asset.id}`, { method: "PATCH", body: payload });
        toast("Équipement mis à jour.");
      } else {
        await api("/assets", { method: "POST", body: payload });
        toast("Équipement créé.");
      }
      closeModal();
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

/* -------------------------------- Tiroir -------------------------------- */
async function openAssetDrawer(assetId) {
  let asset;
  let movements = [];
  try {
    [asset, movements] = await Promise.all([
      api(`/assets/${assetId}`),
      api(`/assets/${assetId}/movements`).catch(() => []),
    ]);
  } catch (err) {
    toast(err.message, "error");
    return;
  }

  const canWrite = ["admin", "manager"].includes(state.user?.role);
  const canDelete = state.user?.role === "admin";
  const movementHtml = movements.length
    ? `<div class="timeline">${movements.map((movement) => `
        <div class="timeline-item">
          <div class="timeline-title">${esc(MOVEMENT_LABELS[movement.action] || movement.action)}</div>
          <div class="timeline-meta">${esc(fmtDateTime(movement.occurred_at))} · ${esc(movement.actor_email || "système")}</div>
          ${movement.note ? `<div class="timeline-comment">${esc(movement.note)}</div>` : ""}
        </div>`).join("")}</div>`
    : emptyState("Aucun mouvement enregistré.", "🕓");

  openDrawer({
    title: `
      <div class="modal-title">${esc(asset.hostname || asset.serial_number)}</div>
      <div class="card-note">${esc(asset.serial_number)} · ${esc(asset.client_name)} ${statusBadge(asset.status)}</div>`,
    body: `
      <div class="header-actions" style="margin-bottom:16px;">
        ${canWrite ? `<button class="btn btn-primary btn-sm" id="asset-drawer-edit">Modifier</button>` : ""}
        ${canDelete ? `<button class="btn btn-danger-soft btn-sm" id="asset-drawer-delete">Supprimer</button>` : ""}
      </div>
      <div class="detail-grid">
        <div class="detail-item"><div class="detail-label">Client</div><div class="detail-value">${esc(asset.client_name || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Type</div><div class="detail-value">${esc(asset.type_label || assetTypeLabel(asset.type))}</div></div>
        <div class="detail-item"><div class="detail-label">Marque / modèle</div><div class="detail-value">${esc([asset.brand, asset.model].filter(Boolean).join(" ") || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Système</div><div class="detail-value">${esc(asset.os || "—")}</div></div>
        <div class="detail-item"><div class="detail-label">Utilisateur</div><div class="detail-value">${esc(asset.assigned_user_name || "Non affecté")}${asset.assigned_user_email ? `<div class="card-note">${esc(asset.assigned_user_email)}</div>` : ""}</div></div>
        <div class="detail-item"><div class="detail-label">Garantie</div><div class="detail-value">${warrantyBadge(asset)}</div></div>
        <div class="detail-item"><div class="detail-label">Date d'achat</div><div class="detail-value">${esc(fmtDate(asset.purchase_date))}</div></div>
        <div class="detail-item"><div class="detail-label">Dernier check-in</div><div class="detail-value">${esc(fmtDateTime(asset.last_checkin_at))}</div></div>
      </div>
      <div class="divider"></div>
      <h3 class="card-title" style="margin-bottom:10px;">Historique des mouvements</h3>
      ${movementHtml}`,
  });

  $("#asset-drawer-edit")?.addEventListener("click", () => openAssetForm(asset));
  $("#asset-drawer-delete")?.addEventListener("click", async () => {
    if (!window.confirm(`Supprimer définitivement l'équipement ${asset.hostname || asset.serial_number} ?`)) return;
    try {
      await api(`/assets/${asset.id}`, { method: "DELETE" });
      toast("Équipement supprimé.");
      closeDrawer();
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

/* ------------------------------- Événements ------------------------------ */
$("#parc-search")?.addEventListener("input", debounce((event) => {
  filters.search = event.target.value.trim();
  refreshAll();
}, 300));
$("#parc-type")?.addEventListener("change", (event) => { filters.type = event.target.value; refreshAll(); });
$("#parc-status")?.addEventListener("change", (event) => { filters.status = event.target.value; refreshAll(); });
$("#parc-reset")?.addEventListener("click", () => {
  filters.search = "";
  filters.type = "ALL";
  filters.status = "ALL";
  $("#parc-search").value = "";
  $("#parc-type").value = "ALL";
  $("#parc-status").value = "ALL";
  refreshAll();
});
$("#parc-add")?.addEventListener("click", () => openAssetForm(null));

function exportAssets(kind) {
  const path = `/assets/export.${kind}${assetQuery()}`;
  download(path, kind === "csv" ? "parc_informatique.csv" : "parc_informatique.xlsx")
    .catch((err) => toast(err.message, "error"));
}
$("#parc-export-csv")?.addEventListener("click", () => exportAssets("csv"));
$("#parc-export-xlsx")?.addEventListener("click", () => exportAssets("xlsx"));

registerView("parc", async () => {
  try {
    await ensureOptions();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
});
