import {
  $, CONFIGS_API, badge, clearMessage, esc, formData, request, showMessage, whileBusy,
} from "../common.js";

const PROVIDER_LABELS = { anthropic: "Anthropic", openai: "OpenAI", gemini: "Gemini" };
// Suggested model for each provider; the user can type another one.
const DEFAULT_MODELS = {
  anthropic: "claude-opus-5-5",
  openai: "gpt-4.1-mini",
  gemini: "gemini-3.5-flash-lite",
};

function suggestModel() {
  $("config-model").value = DEFAULT_MODELS[$("config-provider").value];
}

async function loadConfigs() {
  try {
    render(await request("GET", CONFIGS_API));
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

function render(configs) {
  const active = configs.find(c => c.is_active);
  $("active-note").textContent = active
    ? `In use: ${active.name} (${PROVIDER_LABELS[active.provider] || active.provider}, ${active.model}).`
    : "No saved configuration is active, so the AI settings in the .env file are used.";
  $("config-list").innerHTML = configs.map(c => `
    <div class="item">
      <strong>${esc(c.name)}</strong> ${c.is_active ? badge("Active", "good") : ""}
      <div class="muted">${esc(PROVIDER_LABELS[c.provider] || c.provider)} · ${esc(c.model)} · key ${esc(c.api_key_masked)}</div>
      <div class="actions" style="margin-top:8px">
        ${c.is_active ? "" : `<button type="button" class="small" data-action="activate" data-id="${c.id}">Use this</button>`}
        <button type="button" class="danger small" data-action="delete" data-id="${c.id}" data-name="${esc(c.name)}">Delete</button>
      </div>
    </div>`).join("");
}

$("config-list").addEventListener("click", async (e) => {
  const button = e.target.closest("button[data-action]");
  if (!button) return;
  const url = `${CONFIGS_API}/${button.dataset.id}`;
  clearMessage("page-message");
  try {
    if (button.dataset.action === "activate") {
      const config = await request("POST", `${url}/activate`);
      showMessage("page-message", `Now using ${config.name}.`, "ok");
    } else {
      if (!confirm(`Delete the configuration "${button.dataset.name}"? Its saved API key is removed too.`)) return;
      await request("DELETE", url);
      showMessage("page-message", "Configuration deleted.", "ok");
    }
    loadConfigs();
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
});

$("config-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  const { activate, ...config } = formData(form);
  clearMessage("page-message");
  whileBusy($("config-save-btn"), async () => {
    try {
      const saved = await request("POST", CONFIGS_API, config);
      form.reset();
      suggestModel();
      if (activate) await request("POST", `${CONFIGS_API}/${saved.id}/activate`);
      showMessage("page-message", `Saved ${saved.name}${activate ? " and switched to it" : ""}.`, "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
    loadConfigs();
  });
});

$("config-provider").addEventListener("change", suggestModel);
suggestModel();
loadConfigs();
