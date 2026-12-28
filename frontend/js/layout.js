import { ROLE_NAMES, esc, homePage, isAdmin, session, signOut } from "./common.js";

const ADMIN = ["admin"];
const AGENT = ["support_agent"];
const CUSTOMER = ["customer"];
const STAFF = [...ADMIN, ...AGENT];
const EVERYONE = [...STAFF, ...CUSTOMER];

// The navigation shown on every page, and the roles that see each page. To add a page, add one line here.
// This is only for clarity: the server checks the role again for every request.
const NAVIGATION = [
  ["Dashboard", [
    ["admin.html", "Overview", ADMIN],
    ["agent.html", "My dashboard", AGENT],
  ]],
  ["Assistant", [
    ["chat.html", "Support chat", EVERYONE],
  ]],
  ["Tickets", [
    ["my-tickets.html", "My tickets", CUSTOMER],
    ["index.html", isAdmin() ? "All tickets" : "Assigned tickets", STAFF],
    ["new-ticket.html", "New ticket", EVERYONE],
    ["analyze.html", "Ticket analysis", STAFF],
    ["assist.html", "Grounded replies", STAFF],
    ["workflow.html", "Agent workflow", STAFF],
  ]],
  ["Accounts", [
    ["users.html", "Manage accounts", ADMIN],
  ]],
  ["Knowledge base", [
    ["documents.html", "Documents", STAFF],
    ["search.html", "Search", STAFF],
  ]],
  ["AI quality", [
    ["evaluation.html", "Evaluation", ADMIN],
    ["traces.html", "Request traces", STAFF],
    ["metrics.html", "Usage metrics", ADMIN],
  ]],
  ["Settings", [
    ["settings.html", "AI providers", ADMIN],
  ]],
];

const current = location.pathname.split("/").pop() || "index.html";
const sidebar = document.getElementById("sidebar");
const user = session();
const groups = NAVIGATION
  .map(([group, pages]) => [group, pages.filter(([, , roles]) => roles.includes(user?.role))])
  .filter(([, pages]) => pages.length);

if (!user) {
  location.replace("login.html");
} else if (!groups.some(([, pages]) => pages.some(([file]) => file === current))) {
  location.replace(homePage(user.role));  // this page is for another role
} else {
  sidebar.innerHTML = `
    <div class="bar">
      <div class="brand"><a href="${homePage(user.role)}">AI Customer Support Tickets</a></div>
      <button type="button" class="menu-btn" aria-expanded="false" aria-controls="main-nav">Menu</button>
    </div>
    <nav id="main-nav" aria-label="Main">
      ${groups.map(([group, pages]) => `
        <h2>${group}</h2>
        ${pages.map(([file, label]) =>
          `<a href="${file}" ${file === current ? 'aria-current="page"' : ""}>${esc(label)}</a>`).join("")}
      `).join("")}
      <div class="account">
        <div class="account-user">
          <div class="account-name">${esc(user.name || "Signed in")}</div>
          <div class="account-role">${esc(ROLE_NAMES[user.role] || "")}</div>
        </div>
        <button type="button" id="sign-out">Sign out</button>
      </div>
    </nav>`;

  const menuButton = sidebar.querySelector(".menu-btn");
  menuButton.addEventListener("click", () => {
    const open = sidebar.querySelector("nav").classList.toggle("open");
    menuButton.setAttribute("aria-expanded", String(open));
  });
  sidebar.querySelector("#sign-out").addEventListener("click", signOut);
}
