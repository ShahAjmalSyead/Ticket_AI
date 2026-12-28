import {
  $, CATEGORIES, DOCUMENTS_API, DOCUMENT_TYPES, ask, badge, clearMessage, esc, fillSelect, request,
  showMessage, whileBusy,
} from "../common.js?v=2";

let documents = [];

async function loadDocuments() {
  try {
    documents = await request("GET", DOCUMENTS_API);
    $("empty-note").hidden = documents.length > 0;
    $("document-rows").innerHTML = documents.map(d => `
      <tr>
        <td>${esc(d.title)}</td>
        <td>${esc(d.filename)}</td>
        <td>${badge(d.document_type)}</td>
        <td>${esc(d.category)}</td>
        <td>${esc(d.chunk_count)}</td>
        <td>
          <button type="button" class="secondary small" data-edit="${d.id}">Update</button>
          <button type="button" class="danger small" data-id="${d.id}" data-title="${esc(d.title)}">Delete</button>
        </td>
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

let editing = null;

$("document-rows").addEventListener("click", (e) => {
  editing = documents.find(d => String(d.id) === e.target.closest("button[data-edit]")?.dataset.edit);
  if (!editing) return;
  const form = $("edit-form");
  form.reset();
  for (const name of ["title", "document_type", "category"]) form.elements[name].value = editing[name];
  clearMessage("edit-message");
  $("edit-dialog").showModal();
});

$("edit-cancel").addEventListener("click", () => $("edit-dialog").close());

$("edit-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const data = new FormData(e.target);
  if (!data.get("file").name) data.delete("file");  // no new file was chosen
  whileBusy($("edit-save"), async () => {
    try {
      const saved = await request("PATCH", `${DOCUMENTS_API}/${editing.id}`, data);
      $("edit-dialog").close();
      showMessage("page-message", `Updated "${saved.title}" (${saved.chunk_count} chunks).`, "ok");
      loadDocuments();
    } catch (err) {
      showMessage("edit-message", err.message, "error");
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
fillSelect($("edit-type"), DOCUMENT_TYPES);
fillSelect($("edit-category"), CATEGORIES);
loadDocuments();
