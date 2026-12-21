import {
  $, CONFIGS_API, PROVIDERS_API, badge, clearMessage, esc, formData, request, showMessage, whileBusy,
} from "../common.js";

const FALLBACK_API = "/api/llm/fallback";
const NEW_MODEL = "";
const NEW_PROVIDER = "+new";  // a provider's slug never contains "+"

const providerForm = $("provider-form");
const modelForm = $("model-form");

let providers = [];
let editedProvider = null;  // the provider open in the provider form, or null for a new one

const currentProvider = () => providers.find(p => p.slug === $("provider-select").value);
const findModel = (id) => providers.flatMap(p => p.models).find(m => m.id === id);
const savedKeyHint = (masked) => masked ? `Saved (${masked}). Leave empty to keep it` : "";

// ---- Loading and the saved list ----

// Reads everything again, and shows the given provider and model in the model form.
async function load(slug, modelId) {
  providers = await request("GET", PROVIDERS_API);
  renderList();
  const active = providers.find(p => p.models.some(m => m.is_active));
  const chosen = providers.find(p => p.slug === slug) || active || providers[0];
  $("provider-select").innerHTML =
    providers.map(p => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join("") +
    `<option value="${NEW_PROVIDER}">+ Add new provider</option>`;
  showModel(chosen, chosen.models.find(m => m.id === modelId));
}

function renderList() {
  const active = providers.flatMap(p => p.models).find(m => m.is_active);
  $("active-note").textContent = active
    ? `In use: ${active.name} (${active.provider_name}, ${active.model}).`
    : "No saved model is in use, so the AI settings in the .env file are used.";
  const fallback = providers.flatMap(p => p.models).find(m => m.is_fallback);
  if (fallback) $("active-note").textContent += ` Fallback if it keeps failing: ${fallback.name} (${fallback.provider_name}).`;
  $("provider-list").innerHTML = providers.map(p => `
    <div class="provider">
      <div class="provider-head">
        <div>
          <h3>${esc(p.name)} ${p.is_builtin ? badge("Built-in") : ""}</h3>
          <div class="muted">${esc(p.base_url || "Official address")}${p.api_key_masked ? ` · shared key ${esc(p.api_key_masked)}` : ""}</div>
        </div>
        <div class="buttons" data-provider="${p.id}">
          <button type="button" class="small" data-action="add-model">Add new model</button>
          <button type="button" class="small secondary" data-action="edit-provider">Edit</button>
          ${p.is_builtin ? "" : `<button type="button" class="small danger" data-action="delete-provider">Delete</button>`}
        </div>
      </div>
      ${p.models.map(modelRow).join("") || `<p class="muted">No models saved.</p>`}
    </div>`).join("");
}

function modelRow(m) {
  const key = { model: `own key ${m.api_key_masked}`, provider: "shared key", none: "no key" }[m.key_source];
  return `
    <div class="model-row ${m.is_active ? "active" : ""}">
      <div>
        <strong>${esc(m.name)}</strong> ${m.is_active ? badge("In use", "good") : ""} ${m.is_fallback ? badge("Fallback") : ""}
        <div class="muted">${esc(m.model)} · ${esc(key)}${m.base_url ? ` · ${esc(m.base_url)}` : ""}</div>
      </div>
      <div class="buttons" data-model="${m.id}">
        ${m.is_active ? "" : `<button type="button" class="small" data-action="use">Use this</button>`}
        ${m.is_active ? "" : `<button type="button" class="small secondary" data-action="fallback">${m.is_fallback ? "Stop using as fallback" : "Use as fallback"}</button>`}
        <button type="button" class="small secondary" data-action="test">Test</button>
        <button type="button" class="small secondary" data-action="edit">Edit</button>
        <button type="button" class="small danger" data-action="delete">Delete</button>
      </div>
    </div>`;
}

const listActions = {
  "add-model": (p) => openModel(p),
  "edit-provider": (p) => openProvider(p),
  "delete-provider": async (p) => {
    if (!confirm(`Delete the provider "${p.name}"? Its saved API key is removed too.`)) return;
    await request("DELETE", `${PROVIDERS_API}/${p.id}`);
    if (editedProvider?.id === p.id) closeProvider();
    await load();
    showMessage("page-message", `${p.name} deleted.`, "ok");
  },
  use: async (m) => {
    await request("POST", `${CONFIGS_API}/${m.id}/activate`);
    await load(m.provider, m.id);
    showMessage("page-message", `Now using ${m.name}.`, "ok");
  },
  fallback: async (m) => {
    if (m.is_fallback) await request("DELETE", FALLBACK_API);
    else await request("POST", `${CONFIGS_API}/${m.id}/fallback`);
    await load(m.provider, m.id);
    showMessage("page-message", m.is_fallback
      ? "No saved fallback is used now."
      : `If the model in use keeps failing, tickets are sent to ${m.name} instead.`, "ok");
  },
  test: (m) => testConnection({ config_id: m.id }, "page-message"),
  edit: (m) => openModel(providers.find(p => p.slug === m.provider), m),
  delete: async (m) => {
    if (!confirm(`Delete the model "${m.name}"?`)) return;
    await request("DELETE", `${CONFIGS_API}/${m.id}`);
    await load(m.provider);
    showMessage("page-message", `${m.name} deleted.`, "ok");
  },
};

$("provider-list").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-action]");
  if (!button) return;
  const { provider, model } = button.parentElement.dataset;
  const item = provider ? providers.find(p => p.id === Number(provider)) : findModel(Number(model));
  clearMessage("page-message");
  whileBusy(button, async () => {
    try {
      await listActions[button.dataset.action](item);
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

async function testConnection(body, messageId) {
  const result = await request("POST", `${CONFIGS_API}/test`, body);
  const time = result.ok ? ` (${(result.latency_ms / 1000).toFixed(1)} s)` : "";
  showMessage(messageId, result.message + time, result.ok ? "ok" : "error");
}

// Runs a form button's work and shows any error next to that form.
function run(button, messageId, work) {
  clearMessage(messageId);
  return whileBusy(button, async () => {
    try {
      await work();
    } catch (err) {
      showMessage(messageId, err.message, "error");
    }
  });
}

// Leaves out empty fields, so the server keeps or falls back to its own values.
function filled(data) {
  return Object.fromEntries(Object.entries(data).filter(([, value]) => value.trim()));
}

// ---- Provider form ----

function openProvider(provider = null) {
  editedProvider = provider;
  providerForm.reset();
  clearMessage("provider-message");
  const { name, api_format, base_url, api_key } = providerForm.elements;
  $("provider-title").textContent = provider ? `Edit ${provider.name}` : "Add a provider";
  providerForm.querySelectorAll("[data-new-only]").forEach(el => { el.hidden = Boolean(provider); });
  if (provider) {
    name.value = provider.name;
    api_format.value = provider.api_format;
    base_url.value = provider.base_url || "";
  }
  name.disabled = base_url.disabled = Boolean(provider?.is_builtin);
  api_format.disabled = Boolean(provider);
  api_key.placeholder = savedKeyHint(provider?.api_key_masked);
  markBaseUrl();
  $("provider-section").hidden = false;
  $("provider-section").scrollIntoView({ block: "nearest" });
  (name.disabled ? api_key : name).focus();
}

function closeProvider() {
  editedProvider = null;
  $("provider-section").hidden = true;
}

// OpenAI-compatible services each have their own address; the other formats have an official one.
function markBaseUrl() {
  const { api_format, base_url } = providerForm.elements;
  base_url.required = api_format.value === "openai";
}

providerForm.elements.api_format.addEventListener("change", markBaseUrl);
$("add-provider-btn").addEventListener("click", () => openProvider());
$("provider-cancel-btn").addEventListener("click", closeProvider);

$("provider-test-btn").addEventListener("click", (e) => run(e.target, "provider-message", async () => {
  const { name, model_name, activate, ...data } = formData(providerForm);
  await testConnection(filled({ ...data, provider_name: name }), "provider-message");
}));

providerForm.addEventListener("submit", (e) => {
  e.preventDefault();
  run($("provider-save-btn"), "provider-message", async () => {
    const { activate, ...data } = formData(providerForm);
    if (editedProvider) {
      const changes = { ...filled(data) };
      if (data.base_url !== undefined) changes.base_url = data.base_url;  // "" removes it
      delete changes.model;
      delete changes.model_name;
      const saved = await request("PUT", `${PROVIDERS_API}/${editedProvider.id}`, changes);
      await load(saved.slug);
      showMessage("page-message", `${saved.name} saved.`, "ok");
    } else {
      const saved = await request("POST", PROVIDERS_API, filled(data));
      const model = saved.models[0];
      if (model && activate) await request("POST", `${CONFIGS_API}/${model.id}/activate`);
      await load(saved.slug, model?.id);
      showMessage("page-message",
        `${saved.name} added${model && activate ? ` and ${model.name} is now in use` : ""}.`, "ok");
    }
    closeProvider();
    $("page-message").scrollIntoView({ block: "center" });
  });
});

// ---- Model form ----

function openModel(provider, model) {
  showModel(provider, model);
  $("model-section").scrollIntoView({ block: "nearest" });
  modelForm.elements.name.focus();
}

// Fills the form with a saved model, or empties it for a new one.
function showModel(provider, model) {
  clearMessage("model-message");
  modelForm.reset();
  $("provider-select").value = provider.slug;
  $("model-select").innerHTML =
    `<option value="${NEW_MODEL}">+ Add new model</option>` +
    provider.models.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  $("model-select").value = model ? String(model.id) : NEW_MODEL;

  const { name, model: modelId, api_key, base_url, activate } = modelForm.elements;
  name.value = model?.name || "";
  modelId.value = model?.model || (provider.models.length ? "" : provider.suggested_model || "");
  base_url.value = model?.base_url || "";
  base_url.placeholder = provider.base_url || "Official address";
  activate.checked = !model || model.is_active;
  api_key.placeholder = model?.key_source === "model"
    ? savedKeyHint(model.api_key_masked)
    : provider.api_key_masked ? `Leave empty to use the shared key (${provider.api_key_masked})` : "";
}

$("provider-select").addEventListener("change", (e) => {
  if (e.target.value === NEW_PROVIDER) {
    const saved = findModel(Number($("model-select").value));
    showModel(saved ? providers.find(p => p.slug === saved.provider) : providers[0], saved);
    openProvider();
  } else {
    showModel(currentProvider());
  }
});

$("model-select").addEventListener("change", (e) =>
  showModel(currentProvider(), findModel(Number(e.target.value))));

// The form as the API expects it. An empty key keeps the saved one; an empty base URL removes it.
function modelData() {
  const { activate, api_key, ...data } = formData(modelForm);
  return { ...data, ...filled({ api_key }) };
}

$("model-test-btn").addEventListener("click", (e) => run(e.target, "model-message", async () => {
  const { name, ...data } = modelData();
  const id = Number($("model-select").value);
  if (!data.model.trim()) throw new Error("Enter a model ID");
  await testConnection(id ? { ...data, config_id: id } : data, "model-message");
}));

modelForm.addEventListener("submit", (e) => {
  e.preventDefault();
  run($("model-save-btn"), "model-message", async () => {
    const id = Number($("model-select").value);
    const activate = modelForm.elements.activate.checked;
    const saved = await request(id ? "PUT" : "POST", id ? `${CONFIGS_API}/${id}` : CONFIGS_API, modelData());
    const switched = activate && !saved.is_active;
    if (switched) await request("POST", `${CONFIGS_API}/${saved.id}/activate`);
    await load(saved.provider, saved.id);
    showMessage("model-message", `Saved ${saved.name}${switched ? " and switched to it" : ""}.`, "ok");
  });
});

load().catch(err => showMessage("page-message", err.message, "error"));
