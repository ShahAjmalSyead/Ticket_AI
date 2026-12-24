import { $, clearMessage, formData, request, saveSession, showMessage, whileBusy } from "../common.js";

// Signs in, saves the session in this browser, and opens the ticket list.
async function signIn(credentials) {
  const { access_token, role, full_name } = await request("POST", "/api/auth/login", credentials);
  saveSession({ token: access_token, role, name: full_name });
  location.href = "index.html";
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
