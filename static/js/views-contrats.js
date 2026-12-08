/* ==========================================================================
   VUE — ABONNEMENTS & CONTRATS
   ========================================================================== */
import {
  $, $$, api, badge, closeModal, contractTypeLabel, emptyState, esc, fmtDate, fmtQty,
  openModal, registerView, setBusy, state, statusBadge, toast, toneForPct,
} from "./core.js";

let subscriptions = [];
let contracts = [];
let services = [];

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

const STATUS_OPTIONS = [["active", "Actif"], ["expiring", "Échéance proche"], ["ended", "Terminé"]];

function renderSubscriptions() {
  const grid = $("#subscriptions-grid");
  if (!subscriptions.length) {
    grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${emptyState("Aucun abonnement pour ce périmètre.", "🧾")}</div>`;
    return;
  }
  const isAdmin = state.user?.role === "admin";
  grid.innerHTML = subscriptions.map((sub) => {
    const pct = Number(sub.usage_pct || 0);
    const width = Math.min(100, Math.max(0, pct));
    return `
      <div class="progress-card">
        <div class="pc-head">
          <div style="min-width:0;">
            <div class="pc-title">${esc(sub.label)}</div>
            <div class="card-note">${esc(sub.vendor)} · ${esc(sub.client_name)}</div>
          </div>
          ${statusBadge(sub.status)}
        </div>
        <div class="meter-bar"><div class="meter-fill ${toneForPct(pct)}" style="width:${width}%"></div></div>
        <div class="meter-row">
          <span>${esc(fmtQty(sub.quantity_assigned))} affectées</span>
          <span>${esc(fmtQty(sub.quantity_subscribed))} souscrites</span>
        </div>
        <div class="info-row" style="margin-top:8px;"><span>Renouvellement</span><span>${esc(fmtDate(sub.renewal_date))}</span></div>
        <div class="info-row"><span>Taux d'usage</span><span>${badge(`${pct} %`, toneForPct(pct))}</span></div>
        ${isAdmin ? `<div class="form-actions" style="margin-top:10px;"><button class="btn btn-secondary btn-sm" data-sub-edit="${esc(sub.id)}">Modifier</button></div>` : ""}
      </div>`;
  }).join("");
  grid.querySelectorAll("[data-sub-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const sub = subscriptions.find((item) => item.id === button.dataset.subEdit);
      if (sub) openSubscriptionForm(sub);
    });
  });
}

function renderContracts() {
  const box = $("#contracts-list");
  if (!contracts.length) {
    box.innerHTML = emptyState("Aucun contrat de support pour ce périmètre.", "📄");
    return;
  }
  const isAdmin = state.user?.role === "admin";
  box.innerHTML = contracts.map((contract) => {
    const pct = Number(contract.consumption_pct || 0);
    const width = Math.min(100, Math.max(0, pct));
    const days = contract.days_to_end;
    const dueTone = days === null || days === undefined ? "slate" : days < 0 ? "red" : days <= 30 ? "amber" : "green";
    const dueLabel = days === null || days === undefined
      ? "Sans échéance"
      : days < 0 ? `Échu depuis ${Math.abs(days)} j` : `${days} j restants`;
    return `
      <div class="progress-card">
        <div class="pc-head">
          <div style="min-width:0;">
            <div class="pc-title">${esc(contract.label)}</div>
            <div class="card-note">${esc(contract.ref)} · ${esc(contract.client_name)} · ${esc(contract.contract_type_label || contractTypeLabel(contract.contract_type))}</div>
          </div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;">
            ${badge(dueLabel, dueTone)}
            ${statusBadge(contract.status)}
          </div>
        </div>
        <div class="meter-bar"><div class="meter-fill ${toneForPct(pct)}" style="width:${width}%"></div></div>
        <div class="meter-row">
          <span>${esc(fmtQty(contract.consumed_quantity, contract.unit))} consommés</span>
          <span>${esc(fmtQty(contract.included_quantity, contract.unit))} inclus</span>
        </div>
        <div class="meter-row" style="margin-top:4px;">
          <span>Reste ${esc(fmtQty(contract.remaining_quantity, contract.unit))}</span>
          <span>${pct} %</span>
        </div>
        <div class="info-row" style="margin-top:8px;"><span>Période</span><span>${esc(fmtDate(contract.starts_on))} → ${esc(fmtDate(contract.ends_on))}</span></div>
        ${isAdmin ? `<div class="form-actions" style="margin-top:10px;"><button class="btn btn-secondary btn-sm" data-contract-edit="${esc(contract.id)}">Modifier</button></div>` : ""}
      </div>`;
  }).join("");
  box.querySelectorAll("[data-contract-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const contract = contracts.find((item) => item.id === button.dataset.contractEdit);
      if (contract) openContractForm(contract);
    });
  });
}

function renderServices() {
  const tbody = $("#services-tbody");
  const isAdmin = state.user?.role === "admin";
  if (!services.length) {
    tbody.innerHTML = `<tr><td colspan="6">${emptyState("Aucun service managé.", "🛠️")}</td></tr>`;
    return;
  }
  tbody.innerHTML = services.map((service) => `
    <tr>
      <td><span class="cell-main">${esc(service.name)}</span></td>
      <td>${esc(service.client_name)}</td>
      <td>${esc(service.scope || "—")}</td>
      <td>${esc(service.sla || "—")}</td>
      <td>${statusBadge(service.status)}</td>
      <td>${isAdmin ? `<button type="button" class="btn btn-ghost btn-sm" data-service-edit="${esc(service.id)}">Modifier</button>` : "—"}</td>
    </tr>`).join("");
  tbody.querySelectorAll("[data-service-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const service = services.find((item) => item.id === button.dataset.serviceEdit);
      if (service) openServiceForm(service);
    });
  });
}

async function loadContrats() {
  if (state.user?.role === "user") return;
  try {
    [subscriptions, contracts, services] = await Promise.all([
      api(`/subscriptions${state.clientFilter !== "ALL" ? `?client_id=${encodeURIComponent(state.clientFilter)}` : ""}`),
      api(`/contracts${state.clientFilter !== "ALL" ? `?client_id=${encodeURIComponent(state.clientFilter)}` : ""}`),
      api(`/services${state.clientFilter !== "ALL" ? `?client_id=${encodeURIComponent(state.clientFilter)}` : ""}`),
    ]);
    renderSubscriptions();
    renderContracts();
    renderServices();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* ------------------------------ Abonnements ------------------------------ */
function openSubscriptionForm(sub = null) {
  const editing = Boolean(sub);
  const selectedClient = sub?.client_id || defaultClientId();
  openModal({
    title: editing ? "Modifier l'abonnement" : "Nouvel abonnement",
    size: "lg",
    body: `
      <form id="subscription-form">
        <div class="form-grid">
          <div class="form-col"><label>Client *</label><select class="select" name="client_id" ${editing ? "disabled" : ""}>${clientOptions(selectedClient)}</select></div>
          <div class="form-col"><label>Éditeur *</label><input class="input" name="vendor" required value="${esc(sub?.vendor || "")}" placeholder="Microsoft"></div>
          <div class="form-col span-2"><label>Libellé *</label><input class="input" name="label" required value="${esc(sub?.label || "")}" placeholder="Microsoft 365 Business Standard"></div>
          <div class="form-col"><label>Quantité souscrite</label><input class="input" type="number" min="0" step="1" name="quantity_subscribed" value="${esc(sub?.quantity_subscribed ?? 0)}"></div>
          <div class="form-col"><label>Quantité affectée</label><input class="input" type="number" min="0" step="1" name="quantity_assigned" value="${esc(sub?.quantity_assigned ?? 0)}"></div>
          <div class="form-col"><label>Date de renouvellement</label><input class="input" type="date" name="renewal_date" value="${esc(sub?.renewal_date?.slice(0, 10) || "")}"></div>
          <div class="form-col"><label>Statut</label><select class="select" name="status">${STATUS_OPTIONS.map(([value, label]) => `<option value="${value}" ${sub?.status === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="subscription-save">${editing ? "Enregistrer" : "Créer l'abonnement"}</button>`,
  });

  const save = $("#subscription-save");
  save.addEventListener("click", async () => {
    const form = $("#subscription-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      vendor: String(data.get("vendor")).trim(),
      label: String(data.get("label")).trim(),
      quantity_subscribed: Number(data.get("quantity_subscribed") || 0),
      quantity_assigned: Number(data.get("quantity_assigned") || 0),
      renewal_date: data.get("renewal_date") || null,
      status: data.get("status"),
    };
    if (!editing) payload.client_id = String(data.get("client_id") || selectedClient);
    setBusy(save, true);
    try {
      if (editing) await api(`/subscriptions/${sub.id}`, { method: "PATCH", body: payload });
      else await api("/subscriptions", { method: "POST", body: payload });
      toast(editing ? "Abonnement mis à jour." : "Abonnement créé.");
      closeModal();
      await loadContrats();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

/* -------------------------------- Contrats ------------------------------- */
function openContractForm(contract = null) {
  const editing = Boolean(contract);
  const selectedClient = contract?.client_id || defaultClientId();
  const types = [
    ["hours_pack", "Carnet d'heures"], ["tickets_pack", "Pack tickets"],
    ["unlimited", "Forfait illimité"], ["regie", "Régie"],
  ];
  openModal({
    title: editing ? "Modifier le contrat" : "Nouveau contrat de support",
    size: "lg",
    body: `
      <form id="contract-form">
        <div class="form-grid">
          <div class="form-col"><label>Client *</label><select class="select" name="client_id" ${editing ? "disabled" : ""}>${clientOptions(selectedClient)}</select></div>
          <div class="form-col"><label>Référence *</label><input class="input" name="ref" required value="${esc(contract?.ref || "")}" ${editing ? "disabled" : ""} placeholder="CTR-ACME-2026"></div>
          <div class="form-col span-2"><label>Libellé *</label><input class="input" name="label" required value="${esc(contract?.label || "")}" placeholder="Carnet d'heures Support N1/N2"></div>
          <div class="form-col"><label>Type</label><select class="select" name="contract_type">${types.map(([value, label]) => `<option value="${value}" ${contract?.contract_type === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
          <div class="form-col"><label>Unité</label><select class="select" name="unit"><option value="h" ${contract?.unit === "h" ? "selected" : ""}>Heures</option><option value="tickets" ${contract?.unit === "tickets" ? "selected" : ""}>Tickets</option></select></div>
          <div class="form-col"><label>Début</label><input class="input" type="date" name="starts_on" value="${esc(contract?.starts_on?.slice(0, 10) || "")}"></div>
          <div class="form-col"><label>Fin</label><input class="input" type="date" name="ends_on" value="${esc(contract?.ends_on?.slice(0, 10) || "")}"></div>
          <div class="form-col"><label>Préavis (jours)</label><input class="input" type="number" min="0" step="1" name="notice_days" value="${esc(contract?.notice_days ?? 30)}"></div>
          <div class="form-col"><label>Quantité incluse</label><input class="input" type="number" min="0" step="0.5" name="included_quantity" value="${esc(contract?.included_quantity ?? 0)}"></div>
          <div class="form-col"><label>Quantité consommée</label><input class="input" type="number" min="0" step="0.5" name="consumed_quantity" value="${esc(contract?.consumed_quantity ?? 0)}"></div>
          <div class="form-col"><label>Statut</label><select class="select" name="status">${STATUS_OPTIONS.map(([value, label]) => `<option value="${value}" ${contract?.status === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="contract-save">${editing ? "Enregistrer" : "Créer le contrat"}</button>`,
  });

  const save = $("#contract-save");
  save.addEventListener("click", async () => {
    const form = $("#contract-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      label: String(data.get("label")).trim(),
      contract_type: data.get("contract_type"),
      unit: data.get("unit"),
      starts_on: data.get("starts_on") || null,
      ends_on: data.get("ends_on") || null,
      notice_days: Number(data.get("notice_days") || 0),
      included_quantity: Number(data.get("included_quantity") || 0),
      consumed_quantity: Number(data.get("consumed_quantity") || 0),
      status: data.get("status"),
    };
    if (!editing) {
      payload.client_id = String(data.get("client_id") || selectedClient);
      payload.ref = String(data.get("ref")).trim();
    }
    setBusy(save, true);
    try {
      if (editing) await api(`/contracts/${contract.id}`, { method: "PATCH", body: payload });
      else await api("/contracts", { method: "POST", body: payload });
      toast(editing ? "Contrat mis à jour." : "Contrat créé.");
      closeModal();
      await loadContrats();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

/* ---------------------------- Service managé ----------------------------- */
function openServiceForm(service = null) {
  const editing = Boolean(service);
  const selectedClient = service?.client_id || defaultClientId();
  openModal({
    title: editing ? "Modifier le service managé" : "Nouveau service managé",
    body: `
      <form id="service-form">
        <div class="form-grid">
          <div class="form-col"><label>Client *</label><select class="select" name="client_id" ${editing ? "disabled" : ""}>${clientOptions(selectedClient)}</select></div>
          <div class="form-col"><label>Nom du service *</label><input class="input" name="name" required value="${esc(service?.name || "")}" placeholder="Supervision serveurs"></div>
          <div class="form-col"><label>Périmètre</label><input class="input" name="scope" value="${esc(service?.scope || "")}" placeholder="Serveurs, sauvegarde, réseau"></div>
          <div class="form-col"><label>SLA</label><input class="input" name="sla" value="${esc(service?.sla || "")}" placeholder="8h ouvrées · P1 4h"></div>
          <div class="form-col"><label>Statut</label><select class="select" name="status"><option value="active" ${service?.status === "active" ? "selected" : ""}>Actif</option><option value="suspended" ${service?.status === "suspended" ? "selected" : ""}>Suspendu</option><option value="ended" ${service?.status === "ended" ? "selected" : ""}>Terminé</option></select></div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="service-save">${editing ? "Enregistrer" : "Créer le service"}</button>`,
  });

  const save = $("#service-save");
  save.addEventListener("click", async () => {
    const form = $("#service-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      name: String(data.get("name")).trim(),
      scope: String(data.get("scope") || "").trim() || null,
      sla: String(data.get("sla") || "").trim() || null,
      status: data.get("status"),
    };
    if (!editing) payload.client_id = data.get("client_id");
    setBusy(save, true);
    try {
      if (editing) await api(`/services/${service.id}`, { method: "PATCH", body: payload });
      else await api("/services", { method: "POST", body: payload });
      toast(editing ? "Service managé mis à jour." : "Service managé créé.");
      closeModal();
      await loadContrats();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

$$(".header-actions [data-create]").forEach((button) => {
  button.addEventListener("click", () => {
    const kind = button.dataset.create;
    if (kind === "subscription") openSubscriptionForm();
    if (kind === "contract") openContractForm();
    if (kind === "service") openServiceForm();
  });
});

registerView("contrats", loadContrats);
