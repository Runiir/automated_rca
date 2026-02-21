const runForm = document.getElementById("run-form");
const runBtn = document.getElementById("run-btn");
const runStatus = document.getElementById("run-status");
const prevStepBtn = document.getElementById("prev-step");
const nextStepBtn = document.getElementById("next-step");
const journeyLinksEl = document.getElementById("journey-links");

const mAlerts = document.getElementById("m-alerts");
const mIncidents = document.getElementById("m-incidents");
const mSwitches = document.getElementById("m-switches");
const mTime = document.getElementById("m-time");

const dashboardStageEl = document.getElementById("dashboard-stage");
const unifiedStageEl = document.getElementById("unified-stage");
const dashboardTitleEl = document.getElementById("dashboard-title");
const dashboardDescriptionEl = document.getElementById("dashboard-description");
const dashboardFeedLinkEl = document.getElementById("dashboard-feed-link");
const dashboardErrorsEl = document.getElementById("dashboard-errors");
const activeSourcesEl = document.getElementById("active-sources");
const duplicatesEl = document.getElementById("duplicates");
const queueEl = document.getElementById("queue");
const reportEl = document.getElementById("report-md");

const dashboardFeedCache = new Map();
let currentState = null;
let steps = [];
let activeStepIndex = 0;
let renderToken = 0;

function setStatus(text, isError = false) {
  runStatus.textContent = text;
  runStatus.style.color = isError ? "#b32822" : "";
}

function formatHours(minutes) {
  return `${(minutes / 60).toFixed(1)}h`;
}

function severityClass(value) {
  return `sev sev-${String(value || "low").toLowerCase()}`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderInline(text) {
  const escaped = escapeHtml(text);
  return escaped.replace(/`([^`]+)`/g, "<code>$1</code>");
}

function markdownToHtml(md) {
  if (!md || !md.trim()) {
    return '<p class="empty">No centralized report generated yet.</p>';
  }
  const lines = md.split(/\r?\n/);
  const html = [];
  let inList = false;

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      continue;
    }

    if (trimmed.startsWith("### ")) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      html.push(`<h3>${renderInline(trimmed.slice(4))}</h3>`);
      continue;
    }
    if (trimmed.startsWith("## ")) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      html.push(`<h2>${renderInline(trimmed.slice(3))}</h2>`);
      continue;
    }
    if (trimmed.startsWith("# ")) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      html.push(`<h1>${renderInline(trimmed.slice(2))}</h1>`);
      continue;
    }
    if (trimmed.startsWith("- ")) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${renderInline(trimmed.slice(2))}</li>`);
      continue;
    }
    if (inList) {
      html.push("</ul>");
      inList = false;
    }
    html.push(`<p>${renderInline(trimmed)}</p>`);
  }

  if (inList) {
    html.push("</ul>");
  }
  return html.join("");
}

async function getDashboardFeed(feedUrl) {
  if (dashboardFeedCache.has(feedUrl)) {
    return dashboardFeedCache.get(feedUrl);
  }
  const response = await fetch(feedUrl);
  if (!response.ok) {
    throw new Error(`Failed to load dashboard feed: ${feedUrl}`);
  }
  const payload = await response.json();
  dashboardFeedCache.set(feedUrl, payload);
  return payload;
}

function buildSteps(state) {
  const dashboards = [...(state.dashboards || [])].sort((a, b) => b.alert_count - a.alert_count);
  const dashboardSteps = dashboards.map((d, idx) => ({
    type: "dashboard",
    label: `${idx + 1}. ${d.dashboard} (${d.alert_count})`,
    data: d,
  }));
  return [
    ...dashboardSteps,
    {
      type: "unified",
      label: `Final. Unified Dashboard (${state.aggregate?.unique_incidents || 0})`,
      data: null,
    },
  ];
}

function buildJourneyLinks() {
  if (!steps.length) {
    journeyLinksEl.innerHTML = '<div class="empty">No incident data yet.</div>';
    prevStepBtn.disabled = true;
    nextStepBtn.disabled = true;
    return;
  }

  journeyLinksEl.innerHTML = steps
    .map((step, idx) => {
      const classes = ["journey-link"];
      return `<button type="button" data-step="${idx}" class="${classes.join(" ")}">${step.label}</button>`;
    })
    .join("");

  journeyLinksEl.querySelectorAll("[data-step]").forEach((el) => {
    el.addEventListener("click", () => {
      void setActiveStep(Number(el.dataset.step));
    });
  });

  updateJourneyLinksState();
}

function updateJourneyLinksState() {
  const links = journeyLinksEl.querySelectorAll("[data-step]");
  links.forEach((el, idx) => {
    el.classList.toggle("active", idx === activeStepIndex);
    el.classList.toggle("done", idx < activeStepIndex);
  });
  prevStepBtn.disabled = !steps.length || activeStepIndex <= 0;
  nextStepBtn.disabled = !steps.length || activeStepIndex >= steps.length - 1;
}

function renderDuplicates(rows) {
  if (!rows || rows.length === 0) {
    duplicatesEl.innerHTML = '<div class="empty">No duplicates detected.</div>';
    return;
  }
  const body = rows
    .map(
      (r) => `
      <tr>
        <td>${escapeHtml(r.error_type)}</td>
        <td>${r.alerts_collapsed}</td>
        <td>${r.dashboards.length}</td>
        <td>${escapeHtml(r.dashboards.join(", "))}</td>
      </tr>
    `
    )
    .join("");
  duplicatesEl.innerHTML = `
    <table>
      <thead>
        <tr><th>Error</th><th>Alerts</th><th>Dashboards</th><th>Sources</th></tr>
      </thead>
      <tbody>${body}</tbody>
    </table>
  `;
}

function renderQueue(rows) {
  if (!rows || rows.length === 0) {
    queueEl.innerHTML = '<div class="empty">Unified queue will appear after data generation.</div>';
    return;
  }
  const body = rows
    .map(
      (r) => `
      <tr>
        <td>${escapeHtml(r.error_type)}</td>
        <td><span class="${severityClass(r.severity)}">${escapeHtml(r.severity)}</span></td>
        <td>${r.alerts_collapsed}</td>
        <td>${escapeHtml(r.owner)}</td>
      </tr>
    `
    )
    .join("");
  queueEl.innerHTML = `
    <table>
      <thead>
        <tr><th>Error</th><th>Severity</th><th>Collapsed</th><th>Owner</th></tr>
      </thead>
      <tbody>${body}</tbody>
    </table>
  `;
}

function renderActiveSources(names) {
  if (!names || names.length === 0) {
    activeSourcesEl.innerHTML = '<div class="empty">No active dashboard sources.</div>';
    return;
  }
  activeSourcesEl.innerHTML = `<div class="source-list">${names
    .map((name) => `<span class="source-chip">${name}</span>`)
    .join("")}</div>`;
}

async function renderDashboardStage(step) {
  const token = ++renderToken;
  const dashboard = step.data;
  dashboardStageEl.classList.remove("hidden");
  unifiedStageEl.classList.add("hidden");

  dashboardTitleEl.textContent = `${dashboard.dashboard} (${dashboard.alert_count} alerts)`;
  dashboardDescriptionEl.textContent = dashboard.description || "";
  dashboardFeedLinkEl.href = dashboard.feed_url;
  dashboardFeedLinkEl.textContent = `Open ${dashboard.dashboard} feed JSON`;
  if (!dashboardErrorsEl.innerHTML.trim()) {
    dashboardErrorsEl.innerHTML = '<div class="empty">Loading dashboard errors...</div>';
  }

  try {
    const feed = await getDashboardFeed(dashboard.feed_url);
    if (token !== renderToken) {
      return;
    }
    const alerts = feed.alerts || [];
    const topRows = alerts
      .slice(0, 14)
      .map(
        (a) => `
        <tr>
          <td>${escapeHtml(a.error_type || "UnknownError")}</td>
          <td><span class="${severityClass(a.severity)}">${escapeHtml(a.severity || "low")}</span></td>
          <td>${escapeHtml(a.order_id || "")}</td>
          <td>${escapeHtml(a.error_message || "")}</td>
        </tr>
      `
      )
      .join("");
    const topErrors = Object.entries(
      alerts.reduce((acc, alert) => {
        const key = alert.error_type || "UnknownError";
        acc[key] = (acc[key] || 0) + 1;
        return acc;
      }, {})
    )
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5);

    dashboardErrorsEl.innerHTML = `
      <div class="mini-kpi">
        <span>alerts: <strong>${feed.alert_count || alerts.length}</strong></span>
        <span>unique incidents: <strong>${feed.unique_incidents || 0}</strong></span>
      </div>
      <div class="chip-row">
        ${topErrors.map(([name, count]) => `<span class="chip">${escapeHtml(name)} (${count})</span>`).join("")}
      </div>
      <table>
        <thead>
          <tr><th>Error</th><th>Severity</th><th>Order</th><th>Message</th></tr>
        </thead>
        <tbody>${topRows}</tbody>
      </table>
    `;
  } catch (error) {
    dashboardErrorsEl.innerHTML = `<div class="empty">Unable to load dashboard feed: ${error.message}</div>`;
  }
}

function renderUnifiedStage() {
  dashboardStageEl.classList.add("hidden");
  unifiedStageEl.classList.remove("hidden");
  const aggregate = currentState?.aggregate || {};
  renderActiveSources(aggregate.active_dashboards || []);
  renderDuplicates(aggregate.duplicates || []);
  renderQueue(aggregate.unified_queue || []);
  reportEl.innerHTML = markdownToHtml(currentState?.central_report_markdown || "");
}

async function renderCurrentStep() {
  if (!steps.length) {
    dashboardStageEl.classList.remove("hidden");
    dashboardTitleEl.textContent = "No dashboard data yet";
    dashboardDescriptionEl.textContent = "Run the pipeline to generate dashboards and the unified report.";
    dashboardFeedLinkEl.removeAttribute("href");
    dashboardFeedLinkEl.textContent = "";
    dashboardErrorsEl.innerHTML = '<div class="empty">No data.</div>';
    unifiedStageEl.classList.add("hidden");
    return;
  }

  const step = steps[activeStepIndex];
  if (step.type === "dashboard") {
    await renderDashboardStage(step);
  } else {
    renderUnifiedStage();
  }
}

async function setActiveStep(index) {
  const clamped = Math.max(0, Math.min(index, steps.length - 1));
  const scrollY = window.scrollY;
  activeStepIndex = clamped;
  updateJourneyLinksState();
  await renderCurrentStep();
  window.requestAnimationFrame(() => {
    window.scrollTo({ top: scrollY, left: 0, behavior: "auto" });
  });
}

function renderState(state, resetStep = true) {
  currentState = state;
  if (resetStep) {
    steps = buildSteps(state);
    activeStepIndex = 0;
    buildJourneyLinks();
  } else {
    updateJourneyLinksState();
  }
  const aggregate = state.aggregate || {};
  mAlerts.textContent = aggregate.total_alerts || 0;
  mIncidents.textContent = aggregate.unique_incidents || 0;
  mSwitches.textContent = Math.round(aggregate.switches_avoided || 0);
  mTime.textContent = formatHours(aggregate.minutes_saved || 0);

  renderCurrentStep();
}

async function loadState() {
  const response = await fetch("/api/state");
  const state = await response.json();
  if (state.error) {
    throw new Error(state.error);
  }
  renderState(state, true);
  if (state.last_run && state.last_run.generated_at) {
    setStatus(`Last run: ${state.last_run.generated_at}`);
  }
}

async function runPipeline(event) {
  event.preventDefault();
  runBtn.disabled = true;
  setStatus("Running pipeline...");
  try {
    const requests = Number(document.getElementById("requests").value);
    const seed = Number(document.getElementById("seed").value);
    const top = Number(document.getElementById("top").value);

    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requests, seed, top }),
    });
    const payload = await response.json();
    if (!payload.ok) {
      throw new Error(payload.error || "Pipeline failed.");
    }
    dashboardFeedCache.clear();
    renderState(payload.state, true);
    setStatus(`Run complete: ${payload.run.generated_at}`);
  } catch (error) {
    setStatus(`Error: ${error.message}`, true);
  } finally {
    runBtn.disabled = false;
  }
}

runForm.addEventListener("submit", runPipeline);
prevStepBtn.addEventListener("click", () => {
  void setActiveStep(activeStepIndex - 1);
});
nextStepBtn.addEventListener("click", () => {
  void setActiveStep(activeStepIndex + 1);
});
loadState().catch((error) => setStatus(`Error loading state: ${error.message}`, true));
