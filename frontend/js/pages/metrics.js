import {
  $, METRICS_API, PRICING_API, TRACE_STATUS, clearMessage, cost, count, definitionList, esc, formData, percent, request, seconds,
  showMessage, tiles, whileBusy,
} from "../common.js";

let metrics = null;

// Nothing was sent to the AI, so there is no cost to show. That is not the same as a missing price.
const usedCost = (value, entry) => entry.input_tokens || entry.output_tokens ? cost(value) : null;

const usageCells = (entry) => `
        <td>${count(entry.input_tokens)}</td>
        <td>${count(entry.output_tokens)}</td>
        <td>${esc(splitCost(entry.input_cost, entry))}</td>
        <td>${esc(splitCost(entry.output_cost, entry))}</td>
        <td>${esc(usedCost(entry.estimated_cost, entry))}</td>`;

// Requests recorded before this feature can have a total without its two parts.
const splitCost = (value, entry) =>
  value === null && entry.estimated_cost !== null ? "Not recorded" : usedCost(value, entry);

function costNote(m) {
  const calls = (n) => `${count(n)} AI ${n === 1 ? "call" : "calls"}`;
  return [
    m.calls_without_price ? `Not included: ${calls(m.calls_without_price)} to a model that had no price at that time.` : "",
    m.calls_with_estimated_tokens ? `The provider did not report tokens for ${calls(m.calls_with_estimated_tokens)}. Those tokens are estimated from the text length.` : "",
  ].filter(Boolean).join(" ");
}

async function load() {
  clearMessage("page-message");
  try {
    const m = metrics = await request("GET", METRICS_API);
    $("totals").innerHTML = tiles([
      ["Requests", count(m.requests)],
      ["AI calls (with retries)", count(m.ai_calls)],
      ["Errors", `${count(m.errors)} (${percent(m.error_rate)})`],
      ["Average time", seconds(m.average_latency_ms)],
      ["95th percentile time", seconds(m.p95_latency_ms)],
      ["Input tokens", count(m.input_tokens)],
      ["Output tokens", count(m.output_tokens)],
      ["Search cache hits", percent(m.retrieval_cache_hit_rate)],
    ]);
    $("cost-totals").innerHTML = tiles([
      ["Total input cost", splitCost(m.input_cost, m)],
      ["Total output cost", splitCost(m.output_cost, m)],
      ["Total API cost", usedCost(m.estimated_cost, m)],
    ]);
    showMessage("cost-note", costNote(m), costNote(m) ? "warn" : "");
    $("provider-rows").innerHTML = Object.values(m.by_provider).map(entry => `
      <tr>
        <td>${esc(entry.provider)}</td>
        <td>${count(entry.requests)}</td>${usageCells(entry)}
      </tr>`).join("") || `<tr><td colspan="7" class="muted">No AI requests recorded yet.</td></tr>`;
    $("model-rows").innerHTML = Object.values(m.by_model).map(entry => `
      <tr>
        <td>${esc(entry.provider)}</td>
        <td>${esc(entry.model)}</td>
        <td>${count(entry.requests)}</td>
        <td>${count(entry.errors)}</td>
        <td>${seconds(entry.average_latency_ms)}</td>${usageCells(entry)}
      </tr>`).join("") || `<tr><td colspan="10" class="muted">No AI requests recorded yet.</td></tr>`;
    $("by-status").innerHTML = breakdown(m.by_status, key => (TRACE_STATUS[key] || [key])[0]);
    $("by-prompt").innerHTML = breakdown(m.by_prompt_version, key => key);
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

function breakdown(counts, label) {
  const entries = Object.entries(counts);
  return entries.length
    ? definitionList(entries.map(([key, value]) => [label(key), count(value)]))
    : `<dd class="muted">Nothing recorded yet.</dd>`;
}

// ---- Prediction ----

const predictForm = $("predict-form");
const fields = predictForm.elements;

// The model in use, then every other model that was used or has a price.
async function loadModels() {
  const [selected, prices] = await Promise.all([
    request("GET", `${PRICING_API}/predict?input_tokens=0&output_tokens=0`), request("GET", PRICING_API),
  ]);
  const known = [selected, ...Object.values(metrics?.by_model || {}), ...prices.filter(p => p.provider)];
  const options = new Map(known.filter(m => m.model !== "unknown").map(m => [JSON.stringify([m.provider, m.model]), m]));
  fields.model.innerHTML = [...options].map(([value, m], i) =>
    `<option value="${esc(value)}">${esc(m.provider)} / ${esc(m.model)}${i ? "" : " (in use)"}</option>`).join("");
  fillAverage();
}

// Starts from what one request to this model used on average, else one request to any model.
function fillAverage() {
  const own = metrics?.by_model[JSON.parse(fields.model.value).join("/")];
  const basis = own?.input_tokens ? own : metrics;
  const average = (name) => basis?.requests ? Math.round(basis[name] / basis.requests) : 0;
  fields.input_tokens.value = average("input_tokens") || 1000;
  fields.output_tokens.value = average("output_tokens") || 300;
  $("predict-note").textContent = basis?.input_tokens
    ? `Filled in with the average of ${own?.input_tokens ? "past requests to this model" : "all past requests"}. Change the numbers as you like.`
    : "No requests are recorded yet, so these are example numbers. Change them as you like.";
  $("prediction").innerHTML = "";
}

fields.model.addEventListener("change", fillAverage);
predictForm.addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("predict-message");
  const { model: chosen, ...numbers } = formData(predictForm);
  const [provider, model] = JSON.parse(chosen);
  whileBusy($("predict-btn"), async () => {
    try {
      const p = await request("GET", `${PRICING_API}/predict?${new URLSearchParams({ ...numbers, provider, model })}`);
      $("prediction").innerHTML = tiles([
        ["Predicted input cost", cost(p.input_cost)],
        ["Predicted output cost", cost(p.output_cost)],
        [`Predicted total for ${count(p.requests)} ${p.requests === 1 ? "request" : "requests"}`, cost(p.total_cost)],
      ]);
    } catch (err) {
      $("prediction").innerHTML = "";
      showMessage("predict-message", err.message, "error");
    }
  });
});

$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));
await load();
loadModels().catch(err => showMessage("predict-message", err.message, "error"));
