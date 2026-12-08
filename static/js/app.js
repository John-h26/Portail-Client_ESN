/* ==========================================================================
   PORTAIL CLIENT ESN — POINT D'ENTRÉE SPA
   ========================================================================== */
import {
  $, api, applySession, bindGlobalEvents, clearSession, esc, navigate,
  setBusy, showLogin, state, toast,
} from "./core.js";
import { initRequests, setFormTab } from "./views-requests.js";
import { initUsers } from "./views-users.js";
import { initFaq } from "./views-faq.js";
import { initAdmin } from "./views-admin.js";
import { loadBranding } from "./branding.js";
import "./views-dashboard.js";
import "./views-parc.js";
import "./views-contrats.js";

const DEMO_ACCOUNTS = [
  { email: "c.moreau@esn-services.fr", name: "Claire Moreau", role: "Admin ESN", scope: "Tous les clients" },
  { email: "s.martin@acme-ind.fr", name: "Sophie Martin", role: "Gestionnaire", scope: "Acme Industrie" },
  { email: "m.lefebvre@acme-ind.fr", name: "Marc Lefebvre", role: "Lecture seule", scope: "Acme Industrie" },
  { email: "c.dubois@acme-ind.fr", name: "Claire Dubois", role: "User", scope: "Acme Industrie" },
  { email: "l.bernard@novasante.fr", name: "Dr. Lucas Bernard", role: "Gestionnaire", scope: "Nova Santé" },
  { email: "e.petit@novasante.fr", name: "Emma Petit", role: "User", scope: "Nova Santé" },
  { email: "n.roux@kinetic-log.fr", name: "Nicolas Roux", role: "Lecture seule", scope: "Kinetic Logistique" },
  { email: "p.girard@groupe-acme.fr", name: "Paul Girard", role: "Gestionnaire", scope: "ACME + NOVA" },
];

function renderDemoAccounts() {
  const grid = $("#demo-accounts");
  if (!grid) return;
  grid.innerHTML = DEMO_ACCOUNTS.map((account) => `
    <button type="button" class="demo-account" data-demo-email="${esc(account.email)}">
      <strong>${esc(account.name)}</strong>
      <span>${esc(account.role)} · ${esc(account.scope)}</span>
      <span>${esc(account.email)}</span>
    </button>`).join("");

  grid.querySelectorAll("[data-demo-email]").forEach((button) => {
    button.addEventListener("click", () => {
      $("#login-email").value = button.dataset.demoEmail;
      $("#login-password").value = "Demo!2026";
      $("#login-mfa").value = "";
      $("#mfa-field").classList.add("hidden");
      $("#login-password").focus();
    });
  });
}

async function handleLogin(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("#login-submit");
  const errorBox = $("#login-error");
  const email = $("#login-email").value.trim();
  const password = $("#login-password").value;
  const mfaCode = $("#login-mfa").value.trim();
  if (!email || !password) return;

  errorBox.classList.add("hidden");
  setBusy(button, true, "Connexion…");

  try {
    const payload = {
      email,
      password,
      ...(mfaCode ? { mfa_code: mfaCode } : {}),
    };
    const result = await api("/auth/login", { method: "POST", body: payload });
    $("#mfa-field").classList.add("hidden");
    $("#login-mfa").value = "";
    form.reset();
    applySession(result);
    navigate("dashboard");
    toast(`Bienvenue, ${result.user.full_name}.`);
  } catch (err) {
    if (err.code === "mfa_required") {
      $("#mfa-field").classList.remove("hidden");
      $("#login-mfa").focus();
      errorBox.textContent = "Saisissez le code à 6 chiffres de votre application d'authentification.";
      errorBox.classList.remove("hidden");
    } else {
      errorBox.textContent = err.message;
      errorBox.classList.remove("hidden");
    }
  } finally {
    setBusy(button, false);
  }
}

async function boot() {
  bindGlobalEvents();
  loadBranding();
  renderDemoAccounts();
  initRequests();
  initUsers();
  initFaq();
  initAdmin();

  $("#login-form")?.addEventListener("submit", handleLogin);

  if (!state.token) {
    showLogin();
    return;
  }

  try {
    const me = await api("/auth/me");
    state.mfaPolicy = me.mfa_policy;
    applySession({ access_token: state.token, user: me.user, clients: me.clients });
    navigate("dashboard");
  } catch (_) {
    clearSession();
    showLogin();
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
