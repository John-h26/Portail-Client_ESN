/* ==========================================================================
   VUE — TABLEAU DE BORD
   ========================================================================== */
import {
  $, api, badge, emptyState, esc, fmtDate, fmtDateTime, fmtQty, navigate, qs,
  registerView, requestTypeBadge, state, statusBadge, toneForPct, toast,
} from "./core.js";
import { openRequestDrawer, setFormTab } from "./views-requests.js";

const ACTIVITY_ICONS = {
  request: "📝", asset: "💻", user: "👤", contract: "📄", auth: "🔐",
  api_token: "🔑", faq: "❓", subscription: "🧾", client: "🏢",
};

function kpi(title, value, meta, tone = "") {
  return `
    <div class="card kpi-box ${tone}">
      <span class="kpi-title">${esc(title)}</span>
      <span class="kpi-num">${esc(value)}</span>
      <span class="kpi-meta">${meta || "&nbsp;"}</span>
    </div>`;
}

function renderKpis(data) {
  const { kpis } = data;
  const isUser = state.user?.role === "user";
  let html = "";
  if (isUser) {
    html += kpi("Mon matériel", kpis.assets_total, `${kpis.assets_active} en service · ${kpis.assets_repair} en réparation`, "green");
    html += kpi("Demandes ouvertes", kpis.requests_open, "Suivi en cours", "amber");
    html += kpi("Mes demandes", kpis.requests_total, "Demandes spécifiques", "indigo");
    html += kpi("Accès portail", "1", "Compte actif", "");
  } else {
    html += kpi("Parc actif", kpis.assets_active,
      `${kpis.assets_total} équipements · ${kpis.assets_stock} en stock`, "green");
    html += kpi("Utilisateurs actifs", kpis.users_active, `${kpis.users_total} comptes rattachés`, "indigo");
    html += kpi("Contrats actifs", kpis.contracts_active,
      `${kpis.subscriptions_assigned}/${kpis.subscriptions_subscribed} licences affectées`, "amber");
    html += kpi("Demandes ouvertes", kpis.requests_open, `${kpis.requests_total} demandes au total`, "");
  }
  $("#dash-kpis").innerHTML = html;
}

function renderRecentRequests(rows) {
  const tbody = $("#dash-requests");
  if (!rows || !rows.length) {
    tbody.innerHTML = `<tr><td colspan="4">${emptyState("Aucune demande pour le moment.", "🗂️")}</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((row) => `
    <tr data-request-id="${esc(row.id)}" style="cursor:pointer;">
      <td><span class="cell-main">${esc(row.ref)}</span></td>
      <td>${requestTypeBadge(row.type)}</td>
      <td>
        <div class="cell-main">${esc(row.subject || "—")}</div>
        <div class="cell-sub">${esc(row.client_name || "")}</div>
      </td>
      <td>${statusBadge(row.status)}</td>
    </tr>`).join("");
  tbody.querySelectorAll("tr[data-request-id]").forEach((tr) => {
    tr.addEventListener("click", () => openRequestDrawer(tr.dataset.requestId));
  });
}

function renderAlerts(alerts) {
  const box = $("#dash-alerts");
  if (!alerts || !alerts.length) {
    box.innerHTML = emptyState("Aucune alerte : contrats et abonnements sous contrôle.", "✅");
    return;
  }
  box.innerHTML = alerts.map((alert) => {
    const pct = alert.pct === null || alert.pct === undefined ? null : Number(alert.pct);
    const isContract = alert.kind === "contract";
    const title = isContract ? `Contrat ${alert.ref}` : alert.label;
    const detail = isContract
      ? `${alert.label} · ${alert.client_name}`
      : `${alert.client_name}`;
    const due = [];
    if (alert.due_date) {
      if (isContract) {
        const days = Math.round((new Date(String(alert.due_date).slice(0, 10)) - new Date().setHours(0, 0, 0, 0)) / 86400000);
        due.push(days < 0 ? `Échu depuis ${Math.abs(days)} j` : `Échéance dans ${days} j`);
      } else {
        due.push(`Renouvellement ${fmtDate(alert.due_date)}`);
      }
    }
    if (pct !== null) due.push(`consommation ${pct} %`);
    const tone = pct !== null && pct >= 100 ? "red" : pct !== null && pct >= 80 ? "amber" : "blue";
    return `
      <div class="alert-item">
        <div>
          <div class="alert-title">${esc(title)}</div>
          <div class="alert-sub">${esc(detail)}</div>
        </div>
        <div style="text-align:right;">
          ${badge(isContract ? "Contrat" : "Abonnement", tone)}
          <div class="alert-sub" style="margin-top:4px;">${esc(due.join(" · "))}</div>
        </div>
      </div>`;
  }).join("");
}

function renderConsumption(rows) {
  const box = $("#dash-consumption");
  if (!rows || !rows.length) {
    box.innerHTML = emptyState(
      state.user?.role === "user" ? "Non accessible avec votre profil." : "Aucun contrat de support actif.",
      "📄");
    return;
  }
  box.innerHTML = rows.map((row) => {
    const pct = Number(row.pct || 0);
    const width = Math.min(100, Math.max(0, pct));
    return `
      <div class="progress-card">
        <div class="pc-head">
          <div>
            <div class="pc-title">${esc(row.label)}</div>
            <div class="card-note">${esc(row.ref)} · ${esc(row.client_name)}</div>
          </div>
          ${badge(`${pct} %`, toneForPct(pct))}
        </div>
        <div class="meter-bar"><div class="meter-fill ${toneForPct(pct)}" style="width:${width}%"></div></div>
        <div class="meter-row">
          <span>${esc(fmtQty(row.consumed_quantity))} consommés</span>
          <span>${esc(fmtQty(row.included_quantity, row.unit))} inclus</span>
        </div>
      </div>`;
  }).join("");
}

function renderActivity(rows) {
  const box = $("#dash-activity");
  if (!rows || !rows.length) {
    box.innerHTML = emptyState("Aucune activité récente visible pour votre profil.", "🕓");
    return;
  }
  box.innerHTML = rows.map((row) => {
    const resource = row.resource_type || "action";
    const icon = ACTIVITY_ICONS[resource.split(".")[0]] || "•";
    const details = row.details && typeof row.details === "object"
      ? Object.entries(row.details).slice(0, 2).map(([k, v]) => `${k}: ${v}`).join(" · ")
      : "";
    return `
      <div class="activity-item">
        <div class="activity-icon">${icon}</div>
        <div style="min-width:0;">
          <div class="activity-text"><strong>${esc(row.actor_email || "Système")}</strong> — ${esc(row.action)}</div>
          <div class="activity-meta">${esc([row.client_name, details].filter(Boolean).join(" · ") || "—")} · ${esc(fmtDateTime(row.occurred_at))}</div>
        </div>
      </div>`;
  }).join("");
}

async function loadDashboard() {
  const [dash] = await Promise.all([api(`/dashboard${qs({ client_id: state.clientFilter })}`)]);
  renderKpis(dash);
  renderRecentRequests(dash.recent_requests);
  renderAlerts(dash.alerts);
  renderConsumption(dash.contract_consumption);
  renderActivity(dash.activity);
}

$("#dash-new-request")?.addEventListener("click", () => {
  navigate("formulaires");
  setFormTab(state.user?.role === "user" ? "specific" : "onboarding");
});

registerView("dashboard", () => loadDashboard().catch((err) => {
  $("#dash-kpis").innerHTML = `<div class="card card-body" style="grid-column:1/-1;">${emptyState(err.message, "⚠️")}</div>`;
  toast(err.message, "error");
}));
