import { $, TICKETS_API, clearMessage, formData, request, showMessage, whileBusy } from "../common.js";

$("create-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  clearMessage("create-message");
  $("next-steps").hidden = true;
  whileBusy($("create-btn"), async () => {
    try {
      const ticket = await request("POST", TICKETS_API, formData(form));
      form.reset();
      showMessage("create-message", `Ticket #${ticket.id} created.`, "ok");
      $("open-link").href = `index.html?ticket=${ticket.id}`;
      $("analyze-link").href = `analyze.html?ticket=${ticket.id}`;
      $("assist-link").href = `assist.html?ticket=${ticket.id}`;
      $("next-steps").hidden = false;
    } catch (err) {
      showMessage("create-message", err.message, "error");
    }
  });
});
