import { $, clearMessage, formData, homePage, request, saveSession, showMessage, whileBusy } from "../common.js";

// ---- Tabs ----

const tabs = [...document.querySelectorAll('[role="tab"]')];

function openTab(tab) {
  for (const other of tabs) {
    const active = other === tab;
    other.setAttribute("aria-selected", String(active));
    other.tabIndex = active ? 0 : -1;  // the Tab key goes to the open tab; arrow keys move between tabs
    $(other.getAttribute("aria-controls")).hidden = !active;
  }
}

tabs.forEach((tab, i) => {
  tab.addEventListener("click", () => openTab(tab));
  tab.addEventListener("keydown", (e) => {
    const target = {
      ArrowDown: i + 1, ArrowRight: i + 1, ArrowUp: i - 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1,
    }[e.key];
    if (target === undefined) return;
    e.preventDefault();
    const next = tabs.at(target % tabs.length);
    openTab(next);
    next.focus();
  });
});

// The tabs stand beside the form on wide screens and lie above it on small ones (see app.css).
const small = matchMedia("(max-width: 1023px)");
const setDirection = () =>
  document.querySelector('[role="tablist"]').setAttribute("aria-orientation", small.matches ? "horizontal" : "vertical");
small.addEventListener("change", setDirection);
setDirection();

// ---- Fields: show/hide password, and a message under each wrong field ----

for (const input of document.querySelectorAll('.auth-input input[type="password"]')) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "auth-eye";
  button.setAttribute("aria-label", "Show password");
  button.setAttribute("aria-pressed", "false");
  button.innerHTML = '<svg aria-hidden="true"><use href="#icon-eye" /></svg>';
  button.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-pressed", String(show));
  });
  input.after(button);
}

for (const input of document.querySelectorAll(".auth-field input")) {
  const error = document.createElement("p");
  error.id = `${input.id}-error`;
  error.className = "auth-error";
  input.closest(".auth-field").append(error);
  input.setAttribute("aria-describedby", error.id);
  input.addEventListener("input", () => setProblem(input, ""));
}

function setProblem(input, text) {
  $(`${input.id}-error`).textContent = text;
  if (text) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

function problemWith(input) {
  const name = input.labels[0].textContent;
  if (input.validity.valueMissing || !input.value.trim()) return `${name} is required.`;
  if (input.validity.typeMismatch) return "Enter a full email address, like you@example.com.";
  if (input.validity.tooShort) return `Use at least ${input.minLength} characters.`;
  if (input.name === "confirm" && input.value !== input.form.elements.password.value) {
    return "The two passwords are not the same.";
  }
  return "";
}

// Shows what is wrong in each field and moves to the first one. The server checks everything again.
function isValid(form) {
  const wrong = [...form.querySelectorAll(".auth-field input")].filter((input) => {
    const problem = problemWith(input);
    setProblem(input, problem);
    return problem;
  });
  wrong[0]?.focus();
  return wrong.length === 0;
}

// ---- Signing in ----

// Signs in, saves the session, and opens the dashboard of the account's role.
// portal is "customer" or "staff". The server refuses an account of the other kind.
async function signIn(portal, { email, password }, remember = true) {
  const { access_token, role, full_name } = await request("POST", "/api/auth/login", { email, password, portal });
  saveSession({ token: access_token, role, name: full_name }, remember);
  location.href = homePage(role);
}

function onSubmit(formId, buttonId, messageId, work) {
  $(formId).addEventListener("submit", (e) => {
    e.preventDefault();
    clearMessage(messageId);
    if ($(buttonId).disabled || !isValid(e.target)) return;
    whileBusy($(buttonId), async () => {
      try {
        await work(formData(e.target));
      } catch (err) {
        // fetch() throws a TypeError when it gets no answer at all.
        const text = err instanceof TypeError ? "The server did not answer. Please try again in a moment." : err.message;
        showMessage(messageId, text, "error");
      }
    });
  });
}

onSubmit("sign-in-form", "sign-in-btn", "sign-in-message", (form) => signIn("customer", form, $("remember").checked));

onSubmit("admin-form", "admin-btn", "admin-message", (form) => signIn("staff", form));

onSubmit("sign-up-form", "sign-up-btn", "sign-up-message", async (form) => {
  await request("POST", "/api/auth/register", form);
  await signIn("customer", form);
});

onSubmit("first-admin-form", "first-admin-btn", "first-admin-message", async ({ confirm: _, ...form }) => {
  await request("POST", "/api/auth/first-admin", form);
  await signIn("staff", form);
});

$("forgot-btn").addEventListener("click", () => {
  const note = $("forgot-note");
  note.hidden = !note.hidden;
  $("forgot-btn").setAttribute("aria-expanded", String(!note.hidden));
});

try {
  const { needed } = await request("GET", "/api/auth/first-admin");
  $("first-admin-section").hidden = !needed;
  $("first-admin-section").open = needed;
} catch {
  // Signing in still works without this check.
}
