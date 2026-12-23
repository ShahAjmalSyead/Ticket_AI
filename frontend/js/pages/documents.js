import {
  $, CATEGORIES, DOCUMENTS_API, DOCUMENT_TYPES, ask, badge, clearMessage, esc, fillSelect, request,
  showMessage, whileBusy,
} from "../common.js?v=2";

async function loadDocuments() {
  try {
    const documents = await request("GET", DOCUMENTS_API);
    $("empty-note").hidden = documents.length > 0;
    $("document-rows").innerHTML = documents.map(d => `
      <tr>
        <td>${esc(d.title)}</td>
        <td>${esc(d.filename)}</td>
        <td>${badge(d.document_type)}</td>
        <td>${esc(d.category)}</td>
        <td>${esc(d.chunk_count)}</td>
        <td><button type="button" class="danger small" data-id="${d.id}" data-title="${esc(d.title)}">Delete</button></td>
      </tr>`).join("");
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

$("upload-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  clearMessage("page-message");
  whileBusy($("upload-btn"), async () => {
    try {
      const saved = await request("POST", DOCUMENTS_API, new FormData(form));
      form.reset();
      showMessage("page-message", `Indexed "${saved.title}" into ${saved.chunk_count} chunks.`, "ok");
      loadDocuments();
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

$("document-rows").addEventListener("click", async (e) => {
  const button = e.target.closest("button[data-id]");
  if (!button) return;
  if (!await ask(`Delete "${button.dataset.title}" and its chunks from the knowledge base?`, "Delete", true)) return;
  clearMessage("page-message");
  try {
    await request("DELETE", `${DOCUMENTS_API}/${button.dataset.id}`);
    showMessage("page-message", "Document deleted.", "ok");
    loadDocuments();
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
});

fillSelect($("type-select"), DOCUMENT_TYPES);
fillSelect($("category-select"), CATEGORIES);
loadDocuments();
