import { $, ago, dateTime, esc, homePage, isAdmin, overview, session, signOut } from "./common.js";
import { icon } from "./icons.js";

const ADMIN = ["admin"];
const AGENT = ["support_agent"];
const CUSTOMER = ["customer"];
const STAFF = [...ADMIN, ...AGENT];
const EVERYONE = [...STAFF, ...CUSTOMER];

// The navigation shown on every page, and the roles that see each page. To add a page, add one line here:
// file, name, icon (see icons.js), roles. This is only for clarity: the server checks the role again for every request.
const NAVIGATION = [
  ["Dashboard", [
    ["admin.html", "Overview", "grid", ADMIN],
    ["agent.html", "My dashboard", "grid", AGENT],
  ]],
  ["Tickets", [
    ["my-tickets.html", "My tickets", "ticket", CUSTOMER],
    ["index.html", isAdmin() ? "All tickets" : "Assigned tickets", "ticket", STAFF],
    ["new-ticket.html", "New ticket", "plus", EVERYONE],
    ["analyze.html", "Ticket analysis", "spark", STAFF],
    ["assist.html", "Grounded replies", "pen", STAFF],
    ["workflow.html", "Agent workflow", "flow", STAFF],
  ]],
  ["Assistant", [
    ["chat.html", "Support chat", "chat", EVERYONE],
  ]],
  ["Accounts", [
    ["users.html", "Manage accounts", "users", ADMIN],
  ]],
  ["Knowledge base", [
    ["documents.html", "Documents", "book", STAFF],
    ["search.html", "Search", "search", STAFF],
  ]],
  ["AI quality", [
    ["evaluation.html", "Evaluation", "target", ADMIN],
    ["traces.html", "Request traces", "list", STAFF],
    ["metrics.html", "Usage metrics", "chart", ADMIN],
  ]],
  ["Settings", [
    ["settings.html", "AI providers", "gear", ADMIN],
  ]],
];

const ROLE_BADGES = { customer: "Customer", support_agent: "Support agent", admin: "Admin" };

// Why a ticket is in the notifications (see GET /api/overview).
const REASONS = {
  escalated: "Escalated to a person",
  new_message: "New message",
  draft_ready: "AI draft ready to review",
  waiting_acceptance: "Waiting for you to accept",
  unassigned: "No agent yet",
  needs_information: "We need more information from you",
};

const current = location.pathname.split("/").pop() || "index.html";
const sidebar = $("sidebar");
const user = session();
const groups = NAVIGATION
  .map(([group, pages]) => [group, pages.filter(([, , , roles]) => roles.includes(user?.role))])
  .filter(([, pages]) => pages.length);
const page = groups.flatMap(([, pages]) => pages).find(([file]) => file === current);

if (!user) {
  location.replace("login.html");
} else if (!page) {
  location.replace(homePage(user.role));  // this page is for another role
} else {
  drawSidebar();
  drawTopBar();
  connectMenu();
  connectNotifications();
}

function drawSidebar() {
  sidebar.innerHTML = `
    <a class="brand" href="${homePage(user.role)}">
      <span class="brand-mark">${icon("ticket")}</span>
      <span>AI Customer Support Tickets</span>
    </a>
    <nav id="main-nav" aria-label="Main">
      ${groups.map(([group, pages]) => `
        <h2>${group}</h2>
        ${pages.map(([file, label, image]) =>
          `<a href="${file}" ${file === current ? 'aria-current="page"' : ""}>${icon(image)}${esc(label)}</a>`).join("")}
      `).join("")}
    </nav>
    <div class="account">
      <span class="avatar" aria-hidden="true">${esc((user.name || "?").trim().charAt(0).toUpperCase())}</span>
      <div class="account-user">
        <div class="account-name">${esc(user.name || "Signed in")}</div>
        <div class="account-role">${esc(ROLE_BADGES[user.role])}</div>
      </div>
      <button type="button" id="sign-out" aria-label="Sign out" title="Sign out">${icon("logout")}</button>
    </div>`;
  $("sign-out").addEventListener("click", signOut);
}

function drawTopBar() {
  const bar = document.createElement("div");
  bar.className = "topbar";
  bar.innerHTML = `
    <button type="button" class="icon-btn menu-btn" aria-label="Menu" aria-expanded="false" aria-controls="sidebar">${icon("menu")}</button>
    <p class="topbar-title" aria-hidden="true">${esc(page[1])}</p>
    <button type="button" class="icon-btn search-btn" aria-label="Search tickets" aria-expanded="false" aria-controls="global-search">${icon("search")}</button>
    <form id="global-search" class="search-box" role="search" action="${user.role === "customer" ? "my-tickets.html" : "index.html"}">
      ${icon("search")}
      <input type="search" name="q" maxlength="200" aria-label="Search tickets" placeholder="Search tickets" />
    </form>
    <div class="bell">
      <button type="button" class="icon-btn" id="bell-btn" aria-label="Notifications" aria-expanded="false" aria-controls="notices">
        ${icon("bell")}<span id="bell-count" class="bell-count" hidden></span>
      </button>
      <div id="notices" class="notices" hidden></div>
    </div>
    <span class="role-badge">${esc(ROLE_BADGES[user.role])}</span>`;
  sidebar.after(bar);

  const searchButton = bar.querySelector(".search-btn");  // only on small screens
  searchButton.addEventListener("click", () => {
    const open = bar.classList.toggle("searching");
    searchButton.setAttribute("aria-expanded", String(open));
    if (open) bar.querySelector("#global-search input").focus();
  });
}

// On small screens the menu is a drawer that slides in over the page.
function connectMenu() {
  const button = document.querySelector(".menu-btn");
  const backdrop = document.createElement("div");
  backdrop.className = "backdrop";
  document.body.append(backdrop);
  const small = matchMedia("(max-width: 900px)");

  function toggle(open) {
    sidebar.classList.toggle("open", open);
    backdrop.classList.toggle("open", open);
    sidebar.inert = small.matches && !open;  // the Tab key must not reach a menu that nobody sees
    button.setAttribute("aria-expanded", String(open));
  }
  button.addEventListener("click", () => {
    toggle(true);
    sidebar.querySelector("nav a").focus();
  });
  backdrop.addEventListener("click", () => toggle(false));
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !sidebar.classList.contains("open")) return;
    toggle(false);
    button.focus();
  });
  small.addEventListener("change", () => toggle(false));
  toggle(false);
}

function connectNotifications() {
  const button = $("bell-btn");
  const list = $("notices");
  const show = (open) => {
    list.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  };
  button.addEventListener("click", () => show(list.hidden));
  document.addEventListener("click", (e) => { if (!e.target.closest(".bell")) show(false); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || list.hidden) return;
    show(false);
    button.focus();
  });

  async function fill(loading) {
    try {
      const { attention, attention_total: total } = await loading;
      const ticketPage = user.role === "customer" ? "my-tickets.html" : "index.html";
      $("bell-count").hidden = !total;
      $("bell-count").textContent = total > 99 ? "99+" : total;
      button.setAttribute("aria-label", `Notifications: ${total}`);
      list.innerHTML = `<h2>Needs your attention</h2>` + (attention.map(a => `
        <a href="${ticketPage}?ticket=${a.ticket_id}">
          <strong>${esc(REASONS[a.kind])}</strong>
          <span>#${a.ticket_id} ${esc(a.subject)}</span>
          <small title="${esc(dateTime(a.at))}">${esc(ago(a.at))}</small>
        </a>`).join("") || `<p class="muted">Nothing is waiting for you.</p>`) +
        (total > attention.length ? `<p class="muted">The newest ${attention.length} of ${total} are shown.</p>` : "");
    } catch {
      list.innerHTML = `<h2>Needs your attention</h2><p class="muted">This could not be loaded. Refresh the page to try again.</p>`;
    }
  }
  // Dashboards load the overview again after a change. The notifications then change with it.
  document.addEventListener("overview", (e) => fill(e.detail));
  fill(overview());
}
