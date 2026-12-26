import {
  $, ADMIN_API, ROLE_NAMES, ask, badge, clearMessage, dateTime, esc, formData, request, showMessage, whileBusy,
} from "../common.js";

let accounts = [];
let myId = null;

async function load() {
  clearMessage("list-message");
  try {
    myId ??= (await request("GET", "/api/auth/me")).id;
    accounts = await request("GET", `${ADMIN_API}/users`);
    render();
  } catch (err) {
    showMessage("list-message", err.message, "error");
  }
}

function render() {
  const role = $("role-filter").value;
  $("account-rows").innerHTML = accounts.filter(a => !role || a.role === role).map(a => {
    const fixed = a.is_service || a.id === myId;  // the server refuses these changes too
    const note = a.is_service ? badge("MCP tool server") : a.id === myId ? badge("You") : "";
    return `
      <tr data-id="${a.id}">
        <td>${esc(a.full_name)} ${note}</td>
        <td>${esc(a.email)}</td>
        <td>${fixed ? esc(ROLE_NAMES[a.role]) : `
          <select aria-label="Role of ${esc(a.full_name)}">
            ${Object.entries(ROLE_NAMES).map(([value, label]) =>
              `<option value="${value}" ${value === a.role ? "selected" : ""}>${label}</option>`).join("")}
          </select>`}</td>
        <td>${a.ticket_count}</td>
        <td>${a.is_active ? badge("Active", "good") : badge("Deactivated", "bad")}</td>
        <td>${esc(new Date(a.created_at).toLocaleDateString())}</td>
        <td>${fixed ? "" : `<button type="button" class="small ${a.is_active ? "danger" : ""}">${a.is_active ? "Deactivate" : "Activate"}</button>`}</td>
      </tr>`;
  }).join("") || `<tr><td colspan="7" class="muted">No accounts.</td></tr>`;
}

async function change(account, body, done) {
  try {
    await request("PATCH", `${ADMIN_API}/users/${account.id}`, body);
    await load();
    showMessage("list-message", done, "ok");
  } catch (err) {
    render();  // puts the old role back in the dropdown
    showMessage("list-message", err.message, "error");
  }
}

const accountOf = (element) => accounts.find(a => a.id === Number(element.closest("tr").dataset.id));
const leavesTickets = (a) => a.role === "support_agent" ? " Their active tickets become unassigned." : "";

$("account-rows").addEventListener("change", async (e) => {
  const account = accountOf(e.target);
  const role = e.target.value;
  const question = `Change ${account.full_name} from ${ROLE_NAMES[account.role]} to ${ROLE_NAMES[role]}?${leavesTickets(account)}`;
  if (!await ask(question, "Change role")) return render();
  await change(account, { role }, `${account.full_name} is now: ${ROLE_NAMES[role]}.`);
});

$("account-rows").addEventListener("click", async (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  const account = accountOf(button);
  if (account.is_active &&
      !await ask(`Deactivate ${account.full_name}? They are signed out at once.${leavesTickets(account)}`, "Deactivate", true)) return;
  await change(account, { is_active: !account.is_active },
    `${account.full_name} is ${account.is_active ? "deactivated" : "active again"}.`);
});

$("role-filter").addEventListener("change", render);

$("staff-form").addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("staff-message");
  whileBusy($("staff-btn"), async () => {
    try {
      const user = await request("POST", "/api/auth/staff", formData(e.target));
      e.target.reset();
      await load();
      showMessage("staff-message", `${ROLE_NAMES[user.role]} account created for ${user.email}. Give them the password in person.`, "ok");
    } catch (err) {
      showMessage("staff-message", err.message, "error");
    }
  });
});

load();
