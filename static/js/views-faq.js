/* ==========================================================================
   VUE — FAQ CLIENT
   ========================================================================== */
import {
  $, $$, api, badge, closeModal, debounce, emptyState, esc, openModal, qs,
  registerView, setBusy, state, toast,
} from "./core.js";
import { setFormTab } from "./views-requests.js";
import { navigate } from "./core.js";

let category = "Tous";
let search = "";
let categories = [];
let currentItems = [];
let initialized = false;

function renderCategories() {
  const box = $("#faq-categories");
  if (!box) return;
  const all = ["Tous", ...categories];
  box.innerHTML = all.map((item) => `
    <button type="button" class="tab ${item === category ? "active" : ""}" data-faq-category="${esc(item)}">
      ${esc(item)}
    </button>`).join("");
}

function renderFaq(data) {
  currentItems = data.items || [];
  categories = data.categories || [];
  renderCategories();
  const box = $("#faq-list");
  if (!currentItems.length) {
    box.innerHTML = emptyState("Aucune question ne correspond à votre recherche.", "❓");
    return;
  }
  const admin = state.user?.role === "admin";
  box.innerHTML = currentItems.map((item, index) => `
    <div class="faq-card" data-faq-card="${esc(item.id)}">
      <button type="button" class="faq-trigger" data-faq-toggle="${esc(item.id)}">
        <span>${badge(item.category, "indigo")} ${esc(item.question)}</span>
        <span class="faq-chevron">+</span>
      </button>
      <div class="faq-body">
        <div style="white-space:pre-wrap;">${esc(item.answer)}</div>
        ${admin ? `<div class="form-actions" style="margin-top:10px;">
          <button class="btn btn-secondary btn-sm" data-faq-edit="${esc(item.id)}">Modifier</button>
        </div>` : ""}
      </div>
    </div>`).join("");

  $$("[data-faq-toggle]").forEach((button) => {
    button.addEventListener("click", () => {
      const card = button.closest(".faq-card");
      card?.classList.toggle("open");
    });
  });
  $$("[data-faq-edit]").forEach((button) => {
    button.addEventListener("click", () => {
      const item = currentItems.find((entry) => entry.id === button.dataset.faqEdit);
      if (item) openFaqForm(item);
    });
  });
}

async function loadFaq() {
  try {
    const data = await api(`/faq${qs({ category, search })}`);
    renderFaq(data);
  } catch (err) {
    $("#faq-list").innerHTML = emptyState(err.message, "⚠️");
    toast(err.message, "error");
  }
}

function openFaqForm(entry = null) {
  const editing = Boolean(entry);
  openModal({
    title: editing ? "Modifier l'entrée FAQ" : "Nouvelle entrée FAQ",
    size: "lg",
    body: `
      <form id="faq-form">
        <div class="form-grid">
          <div class="form-col"><label>Catégorie *</label><input class="input" name="category" required value="${esc(entry?.category || "")}" placeholder="Parc informatique"></div>
          <div class="form-col"><label>Position</label><input class="input" type="number" name="position" value="${esc(entry?.position ?? 0)}"></div>
          <div class="form-col span-2"><label>Question *</label><input class="input" name="question" required value="${esc(entry?.question || "")}"></div>
          <div class="form-col span-2"><label>Réponse *</label><textarea class="textarea" name="answer" rows="6" required>${esc(entry?.answer || "")}</textarea></div>
          <div class="form-col span-2">
            <label class="check-item"><input type="checkbox" name="is_active" ${entry ? (entry.is_active ? "checked" : "") : "checked"}> Entrée visible dans la FAQ</label>
          </div>
        </div>
      </form>`,
    footer: `
      <button type="button" class="btn btn-secondary" data-close-modal>Annuler</button>
      <button type="button" class="btn btn-primary" id="faq-save">${editing ? "Enregistrer" : "Créer l'entrée"}</button>`,
  });

  const save = $("#faq-save");
  save.addEventListener("click", async () => {
    const form = $("#faq-form");
    if (!form.reportValidity()) return;
    const data = new FormData(form);
    const payload = {
      category: String(data.get("category")).trim(),
      question: String(data.get("question")).trim(),
      answer: String(data.get("answer")).trim(),
      position: Number(data.get("position") || 0),
      is_active: data.get("is_active") === "on",
    };
    setBusy(save, true);
    try {
      if (editing) await api(`/faq/${entry.id}`, { method: "PATCH", body: payload });
      else await api("/faq", { method: "POST", body: payload });
      toast(editing ? "Entrée FAQ mise à jour." : "Entrée FAQ créée.");
      closeModal();
      await loadFaq();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(save, false);
    }
  });
}

export function initFaq() {
  if (initialized) return;
  initialized = true;

  $("#faq-categories")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-faq-category]");
    if (!button) return;
    category = button.dataset.faqCategory;
    loadFaq();
  });

  $("#faq-search")?.addEventListener("input", debounce((event) => {
    search = event.target.value.trim();
    loadFaq();
  }, 300));

  $("#faq-add")?.addEventListener("click", () => openFaqForm());
  $("#faq-new-request")?.addEventListener("click", () => {
    navigate("formulaires");
    setFormTab("specific");
  });
}

registerView("faq", async () => {
  initFaq();
  await loadFaq();
});
