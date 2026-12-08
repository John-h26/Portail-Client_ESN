/* ==========================================================================
   BRANDING — Nom du portail et logo personnalisables par l'Admin ESN
   ========================================================================== */
import { $$, api, esc } from "./core.js";

const DEFAULT_BRAND_NAME = "Portail Client ESN";
const DEFAULT_LOGO = "";

let settings = { brand_name: DEFAULT_BRAND_NAME, logo_path: DEFAULT_LOGO };

export function getBranding() {
  return { ...settings };
}

export function applyBranding(next = {}) {
  settings = { ...settings, ...next };
  const name = String(settings.brand_name || "").trim() || DEFAULT_BRAND_NAME;
  const logo = String(settings.logo_path || "").trim();

  $$(".login-brand-title, .brand-title").forEach((el) => {
    el.textContent = name;
  });

  $$(".brand-badge").forEach((badge) => {
    if (logo) {
      badge.innerHTML = `<img src="${esc(logo)}" alt="">`;
    } else {
      badge.textContent = "ESN";
    }
  });

  const icon = document.querySelector('link[rel="icon"]');
  if (icon) icon.href = logo || "/static/favicon.svg";

  document.title = name;
  return getBranding();
}

export async function loadBranding() {
  try {
    const data = await api("/portal-settings");
    applyBranding({
      brand_name: data.brand_name,
      logo_path: data.logo_path,
    });
  } catch (_) {
    /* Branding facultatif : on conserve les valeurs par défaut. */
  }
}
