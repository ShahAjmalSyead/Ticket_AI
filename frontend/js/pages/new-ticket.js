import { $, TICKETS_API, clearMessage, formData, isStaff, request, showMessage, whileBusy } from "../common.js";

const form = $("create-form");
const customer = !isStaff();

// A customer's name and email come from their account. They are shown read-only, and the server
// uses the account's values whatever the page sends.
async function fillFromAccount() {
  const me = await request("GET", "/api/auth/me");  // an expired sign-in sends the user to login
  form.elements.customer_name.value = me.full_name;
  form.elements.customer_email.value = me.email;
  form.elements.customer_name.readOnly = true;
  form.elements.customer_email.readOnly = true;
}

if (customer) {
  $("page-note").textContent = "Describe your problem. Our support team will reply on the ticket.";
  $("analyze-link").hidden = $("assist-link").hidden = true;  // AI tools are for staff
  fillFromAccount().catch(err => showMessage("create-message", err.message, "error"));
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("create-message");
  $("next-steps").hidden = true;
  whileBusy($("create-btn"), async () => {
    try {
      const fields = formData(form);
      const body = customer
        ? { subject: fields.subject, description: fields.description }
        : fields;
      const ticket = await request("POST", TICKETS_API, body);
      form.reset();
      if (customer) await fillFromAccount();  // reset() clears the read-only fields too
      showMessage("create-message", `Ticket #${ticket.id} created.`, "ok");
      $("open-link").href = `${customer ? "my-tickets.html" : "index.html"}?ticket=${ticket.id}`;
      $("analyze-link").href = `analyze.html?ticket=${ticket.id}`;
      $("assist-link").href = `assist.html?ticket=${ticket.id}`;
      $("next-steps").hidden = false;
    } catch (err) {
      showMessage("create-message", err.message, "error");
    }
  });
});
