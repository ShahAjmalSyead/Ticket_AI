import { $, clearMessage, formData, homePage, request, saveSession, showMessage, whileBusy } from "../common.js";

// Which login option is chosen: "customer" or "staff". The server refuses an account of the other kind.
let portal = "customer";

function choose(option) {
  portal = option;
  const staff = option === "staff";
  $("customer-option").setAttribute("aria-pressed", String(!staff));
  $("staff-option").setAttribute("aria-pressed", String(staff));
  $("sign-in-title").textContent = staff ? "Admin / Agent Login" : "User Login";
  $("staff-note").hidden = !staff;
  $("sign-up-section").hidden = staff;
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
