const form = document.querySelector("#ticket");
const reportBody = document.querySelector("#report-body");
const empty = document.querySelector("#empty");
const formError = document.querySelector("#form-error");
let gold = null;
let current = null;

function badge(text, kind) {
  return `<span class="badge ${kind || ""}">${escapeHtml(text)}</span>`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function readJson(response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return body;
}

function showError(message) {
  formError.hidden = !message;
  formError.textContent = message || "";
}

async function loadStats() {
  const stats = document.querySelector("#stats");
  try {
    const health = await readJson(await fetch("/health"));
    let evalText = "Evaluation has not been run.";
    const evalResponse = await fetch("/api/eval/latest");
    if (evalResponse.ok) {
      const latest = await evalResponse.json();
      const percent = Math.round(latest.triage_accuracy * 1000) / 10;
      evalText = `Triage accuracy ${percent}% on ${latest.n} held-out incidents.`;
    }
    stats.textContent = `${health.engine} engine · ${health.runbooks} runbooks · ${health.log_chunks} log chunks · ${evalText}`;
  } catch (error) {
    stats.textContent = error.message;
  }
}

async function loadExamples() {
  const data = await readJson(await fetch("/api/examples"));
  const host = document.querySelector("#examples");
  host.innerHTML = "";
  for (const example of data.examples) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    const short = example.title.length > 34 ? `${example.title.slice(0, 34)}…` : example.title;
    button.textContent = example.difficulty === "misleading" ? `Hard · ${short}` : short;
    button.addEventListener("click", () => {
      form.title.value = example.title;
      form.description.value = example.description;
      form.service.value = example.service;
      form.environment.value = example.environment;
      form.logs.value = example.logs;
      gold = example;
      showError("");
    });
    host.appendChild(button);
  }
}

async function loadGuards() {
  const data = await readJson(await fetch("/api/guardrails/self-check"));
  const host = document.querySelector("#guards");
  host.innerHTML = data.checks.map((check) => `
    <div>
      <span>${escapeHtml(check.agent)} → ${escapeHtml(check.tool)}</span>
      ${badge(check.status, check.status === "blocked" ? "ok" : "bad")}
    </div>
  `).join("");
}

async function loadRecent() {
  const data = await readJson(await fetch("/api/incidents"));
  const host = document.querySelector("#recent");
  if (!data.incidents.length) {
    host.innerHTML = `<p class="empty">No saved incidents yet.</p>`;
    return;
  }
  host.innerHTML = data.incidents.map((item) => `
    <button type="button" data-id="${escapeHtml(item.id)}">
      <span>${escapeHtml(item.id)} · ${escapeHtml(item.title)}</span>
      ${badge(item.status, item.status === "approved" ? "ok" : item.status === "rejected" ? "bad" : "")}
    </button>
  `).join("");
  host.querySelectorAll("button").forEach((button) => {
    button.addEventListener("click", async () => {
      const incident = await readJson(await fetch(`/api/incidents/${button.dataset.id}`));
      gold = null;
      renderReport(incident);
    });
  });
}

function renderReport(incident) {
  current = incident;
  empty.hidden = true;
  reportBody.hidden = false;
  const changed = incident.classifier_runbook_id && incident.classifier_runbook_id !== incident.runbook_id;
  const steps = (incident.steps || []).map((step) => `
    <li>
      ${escapeHtml(step.action)}
      ${step.requires_approval ? badge(step.suggested_tool ? `approval · ${step.suggested_tool}` : "approval", "high") : badge("read", "ok")}
    </li>
  `).join("");
  const trace = (incident.tool_trace || []).map((call) => `
    <div>
      <span>${escapeHtml(call.agent)} · ${escapeHtml(call.tool)}</span>
      ${badge(call.status, call.status === "ok" ? "ok" : "bad")}
    </div>
  `).join("");
  const execution = (incident.execution_log || []).map((item) => `
    <div><span>${escapeHtml(item.tool || "manual")} · ${escapeHtml(item.result || item.reason || "")}</span></div>
  `).join("");
  let comparison = "";
  if (gold) {
    const match = gold.expected_runbook_id === incident.runbook_id && gold.expected_severity === incident.severity;
    comparison = `<p class="compare">Sample expectation: ${escapeHtml(gold.expected_runbook_id)}, ${escapeHtml(gold.expected_category)}, ${escapeHtml(gold.expected_severity)}. ${match ? "This run matches." : "This run does not match."}</p>`;
  }
  const awaiting = incident.status === "awaiting_approval";
  reportBody.innerHTML = `
    <div class="meta">
      ${badge(incident.severity, incident.severity)}
      ${badge(incident.category)}
      ${badge(incident.status, incident.status === "approved" ? "ok" : incident.status === "rejected" ? "bad" : "")}
      <strong>${escapeHtml(incident.id)}</strong>
    </div>
    ${changed ? `<div class="banner">Log analysis moved the runbook from ${escapeHtml(incident.classifier_runbook_id)} to ${escapeHtml(incident.runbook_id)}.</div>` : ""}
    <div class="prose">
      <p><strong>${escapeHtml(incident.runbook_title || "No runbook")}</strong> · ${escapeHtml(incident.runbook_id || "")}</p>
      <p>${escapeHtml(incident.root_cause || "")}</p>
      <p>${escapeHtml(incident.severity_rationale || "")}</p>
      <p>${escapeHtml(incident.log_summary || "")}</p>
    </div>
    ${comparison}
    <h3>Steps</h3>
    <ol class="steps">${steps || "<li>No steps.</li>"}</ol>
    ${awaiting ? `<div class="decision"><button type="button" id="approve">Approve simulated actions</button><button type="button" id="reject" class="danger">Reject</button></div>` : ""}
    <h3>Evidence</h3>
    <pre>${escapeHtml((incident.evidence || []).join("\n\n") || "No archive excerpt.")}</pre>
    <h3>Tool trace</h3>
    <div class="trace">${trace || "<p class='empty'>No tool calls.</p>"}</div>
    ${execution ? `<h3>Execution log</h3><div class="trace">${execution}</div>` : ""}
    ${(incident.notes || []).length ? `<p class="compare">${escapeHtml(incident.notes.join(" "))}</p>` : ""}
  `;
  const approve = document.querySelector("#approve");
  const reject = document.querySelector("#reject");
  if (approve) approve.addEventListener("click", () => submitDecision("approve"));
  if (reject) reject.addEventListener("click", () => submitDecision("reject"));
}

async function submitDecision(decision) {
  if (!current) return;
  showError("");
  const headers = { "Content-Type": "application/json" };
  if (form.token.value) headers["X-Approval-Token"] = form.token.value;
  try {
    const updated = await readJson(await fetch(`/api/incidents/${current.id}/approval`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        decision,
        approver: form.approver.value || "oncall.lead",
        note: decision === "approve" ? "Approved from the console." : "Rejected from the console.",
      }),
    }));
    renderReport(updated);
    await loadRecent();
  } catch (error) {
    showError(error.message);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("");
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    const payload = {
      title: form.title.value,
      description: form.description.value,
      service: form.service.value,
      environment: form.environment.value,
      logs: form.logs.value,
    };
    if (form.engine.value) payload.engine = form.engine.value;
    const incident = await readJson(await fetch("/api/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }));
    renderReport(incident);
    await loadRecent();
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#run-eval").addEventListener("click", async () => {
  const button = document.querySelector("#run-eval");
  button.disabled = true;
  showError("");
  try {
    await readJson(await fetch("/api/eval/run", { method: "POST" }));
    await loadStats();
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
});

loadStats();
loadExamples();
loadGuards();
loadRecent();
