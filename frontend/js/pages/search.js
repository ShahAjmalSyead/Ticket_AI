import {
  $, CATEGORIES, DOCUMENT_TYPES, SEARCH_API, badge, clearMessage, esc, fillSelect, formData, request,
  showMessage, whileBusy,
} from "../common.js";

function render(response) {
  $("rewritten").textContent = response.semantic
    ? `Searched by meaning, and by these words: ${response.rewritten_query}`
    : `Search by meaning is not available right now. Searched only by these words: ${response.rewritten_query}`;
  $("search-results").innerHTML = response.results.map((r, i) => `
    <div class="item">
      <strong>${i + 1}. ${esc(r.title)}</strong> ${badge(r.document_type)}
      <div class="muted">${esc(r.filename)} · ${esc(r.category)}</div>
      <div class="excerpt">${esc(r.excerpt)}</div>
      <div class="muted">match ${r.rerank_score.toFixed(2)} · keyword ${r.keyword_score.toFixed(2)} · meaning ${r.vector_score.toFixed(2)}</div>
    </div>`).join("");
  $("results-section").hidden = false;
}

$("search-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const data = formData(e.target);
  const body = { query: data.query, top_k: 5 };
  if (data.category) body.category = data.category;
  if (data.document_type) body.document_type = data.document_type;
  clearMessage("page-message");
  $("results-section").hidden = true;
  whileBusy($("search-btn"), async () => {
    try {
      const response = await request("POST", SEARCH_API, body);
      if (response.results.length) render(response);
      else showMessage("page-message", "No matching passages found.", "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

fillSelect($("category-select"), CATEGORIES, "Any");
fillSelect($("type-select"), DOCUMENT_TYPES, "Any");
