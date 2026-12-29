import {
  $, AGENT_API, TICKETS_API, clearMessage, definitionList, hours, kpis, overview, request, session, showMessage,
  skeletonCards, whileBusy,
} from "../common.js";
import { connectCards, createQueue, triage } from "../queue.js";

let loaded = false;
const queue = createQueue($("queue"), { onChange: load });
connectCards($("kpis"), queue);
$("greeting").textContent = `Welcome back, ${session()?.name || "agent"}`;
$("kpis").innerHTML = skeletonCards(4);

async function load() {
  clearMessage("page-message");
  try {
    const [stats, tickets, numbers] = await Promise.all([
      request("GET", `${AGENT_API}/dashboard`), request("GET", TICKETS_API), overview(loaded),
    ]);
    loaded = true;
    render(stats, numbers);
    queue.show({ tickets, drafts: numbers.drafts });
    $("triage").innerHTML = triage(tickets);
  } catch (err) {
    if (!loaded) $("kpis").innerHTML = "";
    queue.fail("");
    showMessage("page-message", err.message, "error");
  }
}

function render(stats, numbers) {
  $("kpis").innerHTML = kpis([
    { image: "inbox", label: "My open queue", value: stats.active, note: "Active tickets", only: { status: "active" } },
    { image: "alert", label: "Waiting for acceptance", value: stats.waiting_acceptance, note: "Press Accept to start", only: { owner: "waiting" } },
    {
      image: "spark", label: "AI drafts ready", value: numbers.drafts.filter(d => d.has_text).length,
      note: "Waiting for you to check", only: { ai: "draft" },
    },
    { image: "clock", label: "Avg. first response", value: hours(numbers.first_response_hours), note: "On your tickets" },
  ]);
  $("performance").innerHTML = definitionList([
    ["Resolved or closed", stats.finished],
    ["Finished in the last 7 days", stats.finished_last_7_days],
    ["Average time to finish", hours(stats.average_resolution_hours)],
    ["Messages sent", stats.replies_sent],
  ]);
}

$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));

load();
