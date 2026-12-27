import {
  $, ADMIN_API, ROLE_NAMES, ask, badge, clearMessage, esc, formData, request, saveSession, session,
  showMessage, whileBusy,
} from "../common.js";

let accounts = [];
let myId = null;
let editing = null;  // the account in the form, or null while creating one

async function load() {
  myId ??= (await request("GET", "/api/auth/me")).id;
  accounts = await request("GET", `${ADMIN_API}/users`);
  const admins = accounts.filter(a => a.role === "admin");
  // The account of the MCP tool server is not a person, so it is not listed.
  const others = accounts.filter(a => a.role !== "admin" && !a.is_service);
  $("admin-rows").innerHTML = admins.map(rowHtml).join("");
  $("user-rows").innerHTML = others.map(rowHtml).join("") ||
    `<tr><td colspan="7" class="muted">No users yet.</td></tr>`;
}

function rowHtml(a) {
  const note = a.id === myId ? badge("You") : "";
  const button = (action, label, style = "secondary") =>
    `<button type="button" class="small ${style}" data-action="${action}">${label}</button>`;
  const actions = a.can_manage
    ? button("edit", "Edit") + button("toggle", a.is_active ? "Deactivate" : "Activate") + button("delete", "Delete", "danger")
    : button("edit", "Edit");
  return `
    <tr data-id="${a.id}">
      <td>${esc(a.full_name)} ${note}</td>
      <td>${esc(a.email)}</td>
      <td>${esc(ROLE_NAMES[a.role])}</td>
      <td>${a.is_active ? badge("Active", "good") : badge("Inactive", "bad")}</td>
      ${a.role === "admin" ? "" : `<td>${a.ticket_count}</td>`}
      <td>${esc(new Date(a.created_at).toLocaleDateString())}</td>
      <td><div class="buttons">${actions}</div></td>
    </tr>`;
}

// ---- The form, for a new account and for editing one ----

function openForm(account) {
  editing = account;
  const self = account?.id === myId;
  const fields = $("account-form").elements;
  $("account-form").reset();
  clearMessage("form-message");
  $("dialog-title").textContent = account ? `Edit ${account.full_name}` : "Create Admin account";
  $("save-btn").textContent = account ? "Save changes" : "Create account";
  $("password-label").textContent = account
    ? "New password (leave empty to keep the old one)" : "Password (at least 8 characters)";
  $("self-note").hidden = !self;

  // A new account is always an active admin. The role and status can be changed later with Edit.
  const roles = [...new Set(["admin", "customer", account?.role ?? "admin"])];
  fields.role.innerHTML = roles.map(r => `<option value="${r}">${esc(ROLE_NAMES[r])}</option>`).join("");
  fields.role.value = account?.role ?? "admin";
  fields.role.disabled = fields.status.disabled = self;
  document.querySelectorAll("#account-form .edit-only").forEach(label => { label.hidden = !account; });
  fields.password.required = fields.confirm.required = !account;
  if (account) {
    fields.full_name.value = account.full_name;
    fields.email.value = account.email;
    fields.status.value = account.is_active ? "active" : "inactive";
  }
  $("account-dialog").showModal();
}

$("account-form").addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("form-message");
  const { status, password, confirm, ...body } = formData(e.target);  // disabled fields are left out
  if (e.target.elements.password.value !== e.target.elements.confirm.value) {
    showMessage("form-message", "The two passwords are not the same.", "error");
    return;
  }
  if (status) body.is_active = status === "active";
  if (password) body.password = password;
  whileBusy($("save-btn"), async () => {
    try {
      const saved = editing
        ? await request("PATCH", `${ADMIN_API}/users/${editing.id}`, body)
        : await request("POST", "/api/auth/staff", body);
      if (saved.id === myId) saveSession({ ...session(), name: saved.full_name });
      $("account-dialog").close();
      await done(editing
        ? `${saved.full_name}'s account was saved.`
        : `${ROLE_NAMES[saved.role]} account created for ${saved.email}. ` +
          "They can sign in now with Admin / Agent Login.");
    } catch (err) {
      showMessage("form-message", err.message, "error");
    }
  });
});
$("cancel-btn").addEventListener("click", () => $("account-dialog").close());
$("create-admin-btn").addEventListener("click", () => openForm(null));

// ---- Buttons in the lists ----

async function done(text) {
  await load();
  showMessage("list-message", text, "ok");
  $("list-message").scrollIntoView({ block: "center" });
}

async function run(work, text) {
  clearMessage("list-message");
  try {
    await work();
    await done(text);
  } catch (err) {
    showMessage("list-message", err.message, "error");
    $("list-message").scrollIntoView({ block: "center" });
  }
}

const freesTickets = (a) => a.role === "support_agent" ? " Their unfinished tickets become unassigned." : "";

document.querySelector("main").addEventListener("click", async (e) => {
  const action = e.target.closest("button[data-action]")?.dataset.action;
  if (!action) return;
  const account = accounts.find(a => a.id === Number(e.target.closest("tr").dataset.id));
  const url = `${ADMIN_API}/users/${account.id}`;
  if (action === "edit") return openForm(account);
  if (action === "delete") {
    const question = `Delete the account of ${account.full_name} (${account.email})? This cannot be undone.${freesTickets(account)} Tickets and messages are kept.`;
    if (await ask(question, "Delete account", true)) {
      await run(() => request("DELETE", url), `The account of ${account.full_name} was deleted.`);
    }
    return;
  }
  if (account.is_active &&
      !await ask(`Deactivate ${account.full_name}? They are signed out at once.${freesTickets(account)}`, "Deactivate", true)) return;
  await run(() => request("PATCH", url, { is_active: !account.is_active }),
    `${account.full_name} is now ${account.is_active ? "inactive" : "active"}.`);
});

try {
  await load();
  // The dashboard links here with ?create=admin.
  if (new URLSearchParams(location.search).get("create") === "admin") {
    history.replaceState(null, "", location.pathname);
    openForm(null);
  }
} catch (err) {
  showMessage("list-message", err.message, "error");
}
