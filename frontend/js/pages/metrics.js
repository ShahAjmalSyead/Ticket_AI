import {
  $, METRICS_API, TRACE_STATUS, clearMessage, cost, count, definitionList, esc, percent, request, seconds,
  showMessage, tiles, whileBusy,
} from "../common.js";

async function load() {
  clearMessage("page-message");
  try {
    const m = await request("GET", METRICS_API);
    $("totals").innerHTML = tiles([
      ["Requests", count(m.requests)],
      ["AI calls (with retries)", count(m.ai_calls)],
      ["Errors", `${count(m.errors)} (${percent(m.error_rate)})`],
      ["Average time", seconds(m.average_latency_ms)],
      ["95th percentile time", seconds(m.p95_latency_ms)],
      ["Input tokens", count(m.input_tokens)],
      ["Output tokens", count(m.output_tokens)],
      ["Estimated cost", cost(m.estimated_cost)],
      ["Search cache hits", percent(m.retrieval_cache_hit_rate)],
    ]);
    $("model-rows").innerHTML = Object.entries(m.by_model).map(([model, entry]) => `
      <tr>
        <td>${esc(model)}</td>
        <td>${count(entry.requests)}</td>
        <td>${count(entry.errors)}</td>
        <td>${seconds(entry.average_latency_ms)}</td>
        <td>${count(entry.input_tokens)}</td>
        <td>${count(entry.output_tokens)}</td>
        <td>${cost(entry.estimated_cost)}</td>
      </tr>`).join("") || `<tr><td colspan="7" class="muted">No AI requests recorded yet.</td></tr>`;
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

$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));
load();
