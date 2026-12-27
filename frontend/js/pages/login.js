import { $, clearMessage, formData, homePage, request, saveSession, showMessage, whileBusy } from "../common.js";

// Which login option is chosen: "customer" or "staff". The server refuses an account of the other kind.
let portal = "customer";
// True while there is no admin at all. Then the staff option shows a form to create the first one.
let needsFirstAdmin = false;

function choose(option) {
  portal = option;
  const staff = option === "staff";
  $("customer-option").setAttribute("aria-pressed", String(!staff));
  $("staff-option").setAttribute("aria-pressed", String(staff));
  $("sign-in-title").textContent = staff ? "Admin / Agent Login" : "User Login";
  $("staff-note").hidden = !staff;
  $("sign-up-section").hidden = staff;
  $("first-admin-section").hidden = !(staff && needsFirstAdmin);
  clearMessage("sign-in-message");
}

$("customer-option").addEventListener("click", () => choose("customer"));
$("staff-option").addEventListener("click", () => choose("staff"));

// Signs in, saves the session in this browser, and opens the dashboard of the account's role.
async function signIn(credentials) {
  const { access_token, role, full_name } = await request("POST", "/api/auth/login", { ...credentials, portal });
  saveSession({ token: access_token, role, name: full_name });
  location.href = homePage(role);
}

$("sign-in-form").addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("sign-in-message");
  whileBusy($("sign-in-btn"), async () => {
    try {
      await signIn(formData(e.target));
    } catch (err) {
      showMessage("sign-in-message", err.message, "error");
    }
  });
});

$("sign-up-form").addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("sign-up-message");
  whileBusy($("sign-up-btn"), async () => {
    const form = formData(e.target);
    try {
      await request("POST", "/api/auth/register", form);
      await signIn({ email: form.email, password: form.password });
    } catch (err) {
      showMessage("sign-up-message", err.message, "error");
    }
  });
});

$("first-admin-form").addEventListener("submit", (e) => {
  e.preventDefault();
  clearMessage("first-admin-message");
  const { password, confirm } = e.target.elements;
  if (password.value !== confirm.value) {
    showMessage("first-admin-message", "The two passwords are not the same.", "error");
    return;
  }
  whileBusy($("first-admin-btn"), async () => {
    const { confirm: _, ...form } = formData(e.target);
    try {
      await request("POST", "/api/auth/first-admin", form);
      await signIn({ email: form.email, password: form.password });
    } catch (err) {
      showMessage("first-admin-message", err.message, "error");
    }
  });
});

try {
  needsFirstAdmin = (await request("GET", "/api/auth/first-admin")).needed;
  if (needsFirstAdmin) choose("staff");
} catch {
  // Signing in still works without this check.
}
