import {
  $, CONFIGS_API, PROVIDERS_API, badge, clearMessage, esc, formData, request, showMessage, whileBusy,
} from "../common.js";

const FALLBACK_API = "/api/llm/fallback";

const form = $("add-form");
const fields = form.elements;

let providers = [];
let keyModel = null;  // the saved model whose key is being changed, or null when adding

const allModels = () => providers.flatMap(p => p.models);

// ---- The saved models ----

async function load() {
  providers = await request("GET", PROVIDERS_API);
  const models = allModels();
  $("env-note").hidden = models.some(m => m.is_active);
  $("model-list").innerHTML = models.map(modelRow).join("");
}

function modelRow(m) {
  return `
    <div class="model-row ${m.is_active ? "active" : ""}">
      <div>
        <strong>${esc(m.provider_name)}</strong> ${m.is_active ? badge("In use", "good") : ""} ${m.is_fallback ? badge("Backup") : ""}
        <div class="muted">${esc(m.model)}${m.api_key_masked ? ` · key ${esc(m.api_key_masked)}` : ""}</div>
      </div>
      <div class="buttons" data-model="${m.id}">
        ${m.is_active ? "" : `<button type="button" class="small" data-action="use">Use this</button>
        <button type="button" class="small secondary" data-action="backup">${m.is_fallback ? "Stop using as backup" : "Use as backup"}</button>`}
        <button type="button" class="small secondary" data-action="test">Test</button>
        <button type="button" class="small secondary" data-action="key">Change key</button>
        ${m.is_active ? "" : `<button type="button" class="small danger" data-action="delete">Delete</button>`}
      </div>
    </div>`;
}

const label = (m) => `${m.provider_name} (${m.model})`;

const actions = {
  use: async (m) => {
    await request("POST", `${CONFIGS_API}/${m.id}/activate`);
    await load();
    showMessage("page-message", `Now using ${label(m)}.`, "ok");
  },
  backup: async (m) => {
    if (m.is_fallback) await request("DELETE", FALLBACK_API);
    else await request("POST", `${CONFIGS_API}/${m.id}/fallback`);
    await load();
    showMessage("page-message", m.is_fallback
      ? "No backup is used now."
      : `If the AI in use keeps failing, tickets are sent to ${label(m)} instead.`, "ok");
  },
  test: async (m) => showMessage("page-message", await test({ config_id: m.id }), "ok"),
  key: (m) => openForm(m),
  delete: async (m) => {
    if (!confirm(`Delete ${label(m)} and its saved API key?`)) return;
    await request("DELETE", `${CONFIGS_API}/${m.id}`);
    // A provider the user added holds the key itself, so it goes with its last model.
    const provider = providers.find(p => p.slug === m.provider);
    if (!provider.is_builtin && provider.models.length === 1) {
      await request("DELETE", `${PROVIDERS_API}/${provider.id}`);
    }
    if (keyModel?.id === m.id) closeForm();
    await load();
    showMessage("page-message", `${label(m)} deleted.`, "ok");
  },
};

$("model-list").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-action]");
  if (!button) return;
  const model = allModels().find(m => m.id === Number(button.parentElement.dataset.model));
  clearMessage("page-message");
  whileBusy(button, async () => {
    try {
      await actions[button.dataset.action](model);
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

// Sends one short message to the AI. Returns the success text, or throws the reason it failed.
async function test(body) {
  const result = await request("POST", `${CONFIGS_API}/test`, body);
  if (!result.ok) throw new Error(result.message);
  return result.message;
}

// ---- The form: add a provider, or change the key of a saved model ----

const chosenProvider = () => providers.find(p => p.slug === fields.provider.value);

function openForm(model = null) {
  keyModel = model;
  form.reset();
  clearMessage("form-message");
  clearMessage("page-message");
  $("form-title").textContent = model ? `Change the API key of ${label(model)}` : "Add New AI Provider";
  // New models belong to a built-in provider. Others, saved earlier, stay in the list above.
  const choices = providers.filter(p => p.is_builtin || p.slug === model?.provider);
  fields.provider.innerHTML = `<option value="">Choose a provider</option>` +
    choices.map(p => `<option value="${esc(p.slug)}">${esc(p.name)}</option>`).join("");
  fields.provider.value = model?.provider || "";
  fields.provider.disabled = Boolean(model);
  showProvider();
  $("add-section").hidden = false;
  $("add-section").scrollIntoView({ block: "nearest" });
  (model ? fields.api_key : fields.provider).focus();
}

function closeForm() {
  keyModel = null;
  form.reset();  // never leave a typed key in the page
  $("add-section").hidden = true;
}

function showProvider() {
  const provider = chosenProvider();
  const savedKey = !keyModel && provider?.api_key_masked;
  fields.api_key.placeholder = savedKey ? `Leave empty to use the saved key (${savedKey})` : "";
  fields.api_key.required = !savedKey;
  if (keyModel) {
    showModels([keyModel.model], "");
    fields.model.disabled = true;
  } else {
    showModels(provider?.available_models || [], provider ? "Enter your API key to see every model it can use." : "");
    loadModels();
  }
}

function showModels(models, hint) {
  const before = fields.model.value;
  fields.model.innerHTML = models.length
    ? models.map(m => `<option>${esc(m)}</option>`).join("")
    : `<option value="">Choose a provider first</option>`;
  if (models.includes(before)) fields.model.value = before;
  fields.model.disabled = models.length === 0;
  $("model-hint").textContent = hint;
}

// Asks the provider which models the key can use. The key goes to our server only for this, and is not saved.
let lastRequest = 0;
async function loadModels() {
  const current = ++lastRequest;
  const provider = chosenProvider();
  const api_key = fields.api_key.value.trim();
  if (keyModel || !provider || !(api_key || provider.api_key_masked)) return;
  $("model-hint").textContent = "Loading the models for this key...";
  let hint;
  let models = provider.available_models;
  try {
    const result = await request("POST", `${PROVIDERS_API}/${provider.id}/models`, api_key ? { api_key } : {});
    models = result.models;
    hint = result.live ? `${models.length} models available for this key.` : result.message;
  } catch (err) {
    hint = err.message;
  }
  if (current === lastRequest && !keyModel) showModels(models, hint);  // else the form changed meanwhile
}

let typing;
fields.api_key.addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(loadModels, 600);
});
fields.provider.addEventListener("change", showProvider);
$("add-btn").addEventListener("click", () => openForm());
$("cancel-btn").addEventListener("click", closeForm);

// Tries the connection. If it fails, the user decides whether to save anyway. Returns null to stop.
async function tryConnection(body) {
  try {
    await test(body);
    return { works: true };
  } catch (err) {
    if (confirm(`The connection test failed: ${err.message}\n\nSave it anyway?`)) return { works: false };
    showMessage("form-message", `Not saved. ${err.message}`, "error");
    return null;
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("form-message");
  const { model } = formData(form);
  const api_key = fields.api_key.value.trim();
  const provider = chosenProvider();
  const key = api_key ? { api_key } : {};
  // The same model again only replaces its key, instead of making a second copy.
  const saved = keyModel || provider.models.find(m => m.model === model && !m.base_url);
  whileBusy($("save-btn"), async () => {
    try {
      const tried = await tryConnection(saved ? { config_id: saved.id, ...key } : { provider: provider.slug, model, ...key });
      if (!tried) return;
      const result = saved
        ? await request("PUT", `${CONFIGS_API}/${saved.id}`, key)
        : await request("POST", CONFIGS_API, { provider: provider.slug, model, name: `${provider.name} ${model}`.slice(0, 100), ...key });
      // The first working model is used at once. Later ones wait until the user picks them.
      const first = tried.works && !allModels().some(m => m.is_active);
      if (first) await request("POST", `${CONFIGS_API}/${result.id}/activate`);
      closeForm();
      await load();
      showMessage("page-message", `${label(result)} saved.` + (first ? " It is now in use."
        : result.is_active ? "" : ` Click "Use this" to switch to it.`), "ok");
      $("page-message").scrollIntoView({ block: "center" });
    } catch (err) {
      showMessage("form-message", err.message, "error");
    }
  });
});

load().catch(err => showMessage("page-message", err.message, "error"));
