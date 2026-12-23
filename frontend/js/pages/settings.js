import {
  $, CONFIGS_API, NO_PRICE, PRICING_API, PROVIDERS_API, ask, badge, clearMessage, esc, findPrice, priceText, request, showMessage,
  whileBusy,
} from "../common.js?v=2";

const FALLBACK_API = "/api/llm/fallback";
const EXAMPLES = { openai: "gpt-6.2-sol", gemini: "gemini-3.5-flash-lite", groq: "openai/gpt-oss-120b" };

const form = $("add-form");
const fields = form.elements;

let providers = [];
let prices = [];
let priceModel = null;  // the saved model whose price is being changed
let keyModel = null;  // the saved model whose key is being changed, or null when adding

const allModels = () => providers.flatMap(p => p.models);

// ---- The saved models ----

async function load() {
  try {
    [providers, prices] = await Promise.all([request("GET", PROVIDERS_API), request("GET", PRICING_API)]);
  } catch (err) {
    if (err.message !== "Not Found") throw err;
    throw new Error("The server is running an older version of the app. Stop it, start it again, then reload this page.");
  }
  const models = allModels();
  $("env-note").hidden = models.some(m => m.is_active);
  $("model-list").innerHTML = models.map(modelRow).join("");
}

function priceLine(m) {
  const price = findPrice(prices, m.provider, m.model);
  if (!price) return `${badge(NO_PRICE, "warn")} Costs cannot be calculated for this model.`;
  return esc(priceText(price) + (price.updated_at ? ` · updated ${new Date(price.updated_at).toLocaleDateString()}` : " · from the .env file"));
}

function modelRow(m) {
  return `
    <div class="model-row ${m.is_active ? "active" : ""}">
      <div>
        <strong>${esc(m.provider_name)}</strong> ${m.is_active ? badge("In use", "good") : ""} ${m.is_fallback ? badge("Backup") : ""}
        <div class="muted">${esc(m.model)}${m.api_key_masked ? ` · key ${esc(m.api_key_masked)}` : ""}</div>
        <div class="muted">${priceLine(m)}</div>
      </div>
      <div class="buttons" data-model="${m.id}">
        ${m.is_active ? "" : `<button type="button" class="small" data-action="use">Use this</button>
        <button type="button" class="small secondary" data-action="backup">${m.is_fallback ? "Stop using as backup" : "Use as backup"}</button>`}
        <button type="button" class="small secondary" data-action="test">Test</button>
        <button type="button" class="small secondary" data-action="key">Change key</button>
        <button type="button" class="small secondary" data-action="price">Set price</button>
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
  price: (m) => openPrice(m),
  delete: async (m) => {
    if (!await ask(`Delete ${label(m)} and its saved API key?`, "Delete", true)) return;
    await request("DELETE", `${CONFIGS_API}/${m.id}`);
    // A provider the user added holds the key itself, so it goes with its last model.
    const provider = providers.find(p => p.slug === m.provider);
    if (!provider.is_builtin && provider.models.length === 1) {
      await request("DELETE", `${PROVIDERS_API}/${provider.id}`);
    }
    if (keyModel?.id === m.id) closeForm();
    if (priceModel?.id === m.id) closePrice();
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
  closePrice();
  keyModel = model;
  form.reset();
  clearMessage("form-message");
  clearMessage("page-message");
  $("form-title").textContent = model ? `Change the API key of ${label(model)}` : "Add New AI Provider";
  fields.provider.querySelector("[data-saved]")?.remove();
  if (model) {
    // It can belong to a provider that is not offered for new models.
    fields.provider.insertAdjacentHTML("beforeend",
      `<option data-saved selected value="${esc(model.provider)}">${esc(model.provider_name)}</option>`);
    fields.model.value = model.model;
  }
  fields.provider.disabled = fields.model.readOnly = Boolean(model);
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
  const savedKey = !keyModel && chosenProvider()?.api_key_masked;
  fields.api_key.required = !savedKey;
  fields.api_key.placeholder = savedKey
    ? `Leave empty to use the saved key (${savedKey})` : "Paste or type your API key";
  fields.model.placeholder = `e.g. ${EXAMPLES[fields.provider.value] || ""}`;
}

fields.provider.addEventListener("change", showProvider);
// Without the saved providers nothing can be added, so any problem is shown instead of the form.
$("add-btn").addEventListener("click", (e) => whileBusy(e.target, async () => {
  try {
    if (!providers.length) await load();
    openForm();
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}));
$("cancel-btn").addEventListener("click", closeForm);

// Tries the connection. If it fails, the user decides whether to save anyway. Returns null to stop.
async function tryConnection(body) {
  try {
    await test(body);
    return { works: true };
  } catch (err) {
    if (await ask(`The connection test failed: ${err.message}\n\nSave it anyway?`, "Save anyway")) return { works: false };
    showMessage("form-message", `Not saved. ${err.message}`, "error");
    return null;
  }
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("form-message");
  const model = fields.model.value.trim();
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

// ---- The price of a saved model ----

const priceForm = $("price-form");

function openPrice(model) {
  closeForm();
  priceModel = model;
  const price = findPrice(prices, model.provider, model.model);
  clearMessage("price-message");
  $("price-title").textContent = `Price of ${label(model)}`;
  priceForm.elements.input_per_million.value = price?.input_per_million ?? "";
  priceForm.elements.output_per_million.value = price?.output_per_million ?? "";
  $("price-remove-btn").hidden = !price?.id;
  $("price-section").hidden = false;
  $("price-section").scrollIntoView({ block: "nearest" });
  priceForm.elements.input_per_million.focus();
}

function closePrice() {
  priceModel = null;
  $("price-section").hidden = true;
}

function changePrice(button, change, message) {
  const model = priceModel;
  clearMessage("price-message");
  whileBusy(button, async () => {
    try {
      await change(model);
      closePrice();
      await load();
      showMessage("page-message", message(label(model)), "ok");
    } catch (err) {
      showMessage("price-message", err.message, "error");
    }
  });
}

priceForm.addEventListener("submit", (e) => {
  e.preventDefault();
  changePrice($("price-save-btn"), (m) => request("PUT", PRICING_API, {
    provider: m.provider,
    model: m.model,
    input_per_million: priceForm.elements.input_per_million.valueAsNumber,
    output_per_million: priceForm.elements.output_per_million.valueAsNumber,
  }), (name) => `Price of ${name} saved. It is used from the next request on.`);
});
$("price-remove-btn").addEventListener("click", (e) => changePrice(e.target,
  (m) => request("DELETE", `${PRICING_API}/${findPrice(prices, m.provider, m.model).id}`),
  (name) => `Price of ${name} removed.`));
$("price-cancel-btn").addEventListener("click", closePrice);

load().catch(err => showMessage("page-message", err.message, "error"));
