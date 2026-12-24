import { esc, isStaff, session, signOut } from "./common.js";

// The navigation shown on every page. To add a page, add one line here.
const NAVIGATION = [
  ["Tickets", [
    ["index.html", "All tickets"],
    ["new-ticket.html", "New ticket"],
    ["analyze.html", "Ticket analysis"],
    ["assist.html", "Grounded replies"],
  ]],
  ["Knowledge base", [
    ["documents.html", "Documents"],
    ["search.html", "Search"],
  ]],
  ["AI quality", [
    ["evaluation.html", "Evaluation"],
    ["traces.html", "Request traces"],
    ["metrics.html", "Usage metrics"],
  ]],
  ["Settings", [
    ["settings.html", "AI providers"],
  ]],
];

// Customers only get their own tickets and the new-ticket form. The server enforces this too;
// hiding the other pages here is only for clarity.
const CUSTOMER_PAGES = {
  "index.html": "My tickets",
  "new-ticket.html": "New ticket",
};

const ROLE_NAMES = { customer: "Customer", support_agent: "Support agent", admin: "Administrator" };

const current = location.pathname.split("/").pop() || "index.html";
const sidebar = document.getElementById("sidebar");
const user = session();

if (!user) {
  location.replace("login.html");
} else {
  const groups = isStaff()
    ? NAVIGATION
    : [["Tickets", Object.entries(CUSTOMER_PAGES)]];

  sidebar.innerHTML = `
    <div class="bar">
      <div class="brand"><a href="index.html">AI Customer Support Tickets</a></div>
      <button type="button" class="menu-btn" aria-expanded="false" aria-controls="main-nav">Menu</button>
    </div>
    <nav id="main-nav" aria-label="Main">
      ${groups.map(([group, pages]) => `
        <h2>${group}</h2>
        ${pages.map(([file, label]) =>
          `<a href="${file}" ${file === current ? 'aria-current="page"' : ""}>${esc(label)}</a>`).join("")}
      `).join("")}
      <div class="account">
        <p>${esc(user.name || "Signed in")}<br /><small>${esc(ROLE_NAMES[user.role] || "")}</small></p>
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
