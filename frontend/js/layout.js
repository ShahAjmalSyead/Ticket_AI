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

const current = location.pathname.split("/").pop() || "index.html";
const sidebar = document.getElementById("sidebar");

sidebar.innerHTML = `
  <div class="bar">
    <div class="brand"><a href="index.html">AI Customer Support Tickets</a></div>
    <button type="button" class="menu-btn" aria-expanded="false" aria-controls="main-nav">Menu</button>
  </div>
  <nav id="main-nav" aria-label="Main">
    ${NAVIGATION.map(([group, pages]) => `
      <h2>${group}</h2>
      ${pages.map(([file, label]) =>
        `<a href="${file}" ${file === current ? 'aria-current="page"' : ""}>${label}</a>`).join("")}
    `).join("")}
  </nav>`;

const menuButton = sidebar.querySelector(".menu-btn");
menuButton.addEventListener("click", () => {
  const open = sidebar.querySelector("nav").classList.toggle("open");
  menuButton.setAttribute("aria-expanded", String(open));
});
