const $ = (id) => document.getElementById(id);
let toastTimer;

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
}

async function api(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.success === false) {
    throw new Error(data.error || `Request failed (${response.status})`);
  }
  return data;
}

function showView(name) {
  document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
  document.querySelectorAll(".nav-link").forEach(b => b.classList.toggle("active", b.dataset.view === name));
  const target = $(`view-${name}`);
  if (target) target.classList.add("active");
  if (name === "overview") loadDashboard();
  if (name === "history") loadHistory();
  if (name === "saved") loadSaved();
  window.scrollTo({top: 0, behavior: "smooth"});
}

document.querySelectorAll("[data-view]").forEach(btn => btn.addEventListener("click", () => showView(btn.dataset.view)));
document.querySelectorAll("[data-go]").forEach(btn => btn.addEventListener("click", () => showView(btn.dataset.go)));

function riskClass(level) {
  if ((level || "").toLowerCase().includes("high")) return "high";
  if ((level || "").toLowerCase().includes("suspicious") || (level || "").toLowerCase().includes("medium")) return "medium";
  return "low";
}
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
}
function resultMarkup(data, title = "Opportunity screening result") {
  const cls = riskClass(data.risk_level);
  const color = cls === "high" ? "#fb7185" : cls === "medium" ? "#fbbf24" : "#6ee7b7";
  const indicators = (data.indicators || []).map(item =>
    `<div class="indicator ${escapeHtml(item.severity)}">${escapeHtml(item.message)}${item.evidence?.length ? `<small>Matched text: ${escapeHtml(item.evidence.join(", "))}</small>` : ""}</div>`
  ).join("");
  const clauses = data.clauses?.length ? `<div class="result-box"><h4>CLAUSES TO REVIEW</h4><ul>${data.clauses.map(x => `<li>${escapeHtml(x)}</li>`).join("")}</ul></div>` : "";
  const ai = data.ai_explanation ? `<div class="ai-box"><h4>${data.ai_status === "available" ? "AI REVIEW" : "AI REVIEW STATUS"}</h4><p>${escapeHtml(data.ai_explanation)}</p></div>` : "";
  return `<div class="result-top"><div><h3>${escapeHtml(title)}</h3><p>${escapeHtml(data.risk_level || data.label || "Review")} · Preliminary screening</p></div><div class="score-ring" style="--score:${Number(data.risk_score ?? data.score ?? 0)};--ring-color:${color}"><div><strong>${Number(data.risk_score ?? data.score ?? 0)}</strong><small>RISK / 100</small></div></div></div>
  <div class="result-columns"><div class="result-box"><h4>WARNING INDICATORS</h4>${indicators || "<p>No indicators returned.</p>"}</div><div class="result-box"><h4>RECOMMENDED ACTION</h4><p>${escapeHtml(data.recommendation || data.disclaimer || "Review the details independently.")}</p><p>${escapeHtml(data.explanation || "")}</p></div>${clauses}</div>${ai}`;
}

$("analyze-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const description = $("job-description").value.trim();
  if (description.length < 20) return toast("Please enter at least 20 characters in the description.");
  const btn = $("analyze-submit");
  btn.disabled = true; btn.textContent = "Analyzing…";
  try {
    const data = await api("/api/analyze", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        title: $("job-title").value.trim(),
        company: $("job-company").value.trim(),
        description
      })
    });
    const panel = $("analysis-result");
    panel.innerHTML = resultMarkup(data);
    panel.insertAdjacentHTML("beforeend", `<div class="result-actions"><button class="save-btn" id="save-current" data-id="${data.id}">☆ Save this analysis</button></div>`);
    panel.classList.remove("hidden");
    $("save-current").addEventListener("click", async (e) => {
      try {
        const saved = await api(`/api/analyses/${e.currentTarget.dataset.id}/save`, {method: "POST"});
        e.currentTarget.textContent = saved.saved ? "★ Saved" : "☆ Save this analysis";
        toast(saved.saved ? "Analysis saved." : "Analysis removed from saved.");
        loadDashboard();
      } catch (err) { toast(err.message); }
    });
    panel.scrollIntoView({behavior: "smooth", block: "start"});
    toast("Opportunity analysis completed.");
    loadDashboard();
  } catch (err) { toast(err.message); }
  finally { btn.disabled = false; btn.textContent = "✦ Analyze opportunity"; }
});

$("company-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const btn = event.submitter; if (btn) {btn.disabled = true; btn.textContent = "Checking…";}
  try {
    const data = await api("/api/company-check", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        company: $("company-name").value.trim(),
        website: $("company-website").value.trim(),
        email: $("company-email").value.trim(),
        recruiter: $("recruiter-name").value.trim()
      })
    });
    const checks = data.checks.map(c => `<div class="indicator ${c.status === "warning" ? "high" : c.status === "positive" ? "low" : ""}"><b>${escapeHtml(c.label)}</b><small>${escapeHtml(c.detail)}</small></div>`).join("");
    $("company-result").innerHTML = `<div class="result-top"><div><h3>${escapeHtml(data.company)}</h3><p>${escapeHtml(data.label)}</p></div><div class="score-ring" style="--score:${data.score};--ring-color:#a78bfa"><div><strong>${data.score}</strong><small>CONSISTENCY</small></div></div></div><div class="result-box" style="margin-top:16px"><h4>DETAIL CHECKS</h4>${checks}<p>${escapeHtml(data.disclaimer)}</p></div>`;
    $("company-result").classList.remove("hidden");
    $("company-result").scrollIntoView({behavior:"smooth",block:"start"});
  } catch(err) { toast(err.message); }
  finally { if(btn){btn.disabled=false;btn.textContent="Check company details";} }
});

$("offer-file").addEventListener("change", () => {
  $("file-name").textContent = $("offer-file").files[0]?.name || "Select or browse a PDF, DOCX or TXT file";
});
$("offer-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = $("offer-file").files[0];
  if (!file) return toast("Choose an offer letter file first.");
  const btn = event.submitter; if(btn){btn.disabled=true;btn.textContent="Scanning document…";}
  try {
    const form = new FormData(); form.append("offer_file", file);
    const data = await api("/api/offer-analyze", {method:"POST",body:form});
    $("offer-result").innerHTML = resultMarkup(data, `Offer letter review: ${data.filename}`);
    $("offer-result").classList.remove("hidden");
    $("offer-result").scrollIntoView({behavior:"smooth",block:"start"});
  } catch(err) { toast(err.message); }
  finally { if(btn){btn.disabled=false;btn.textContent="Scan offer letter";} }
});

$("report-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const btn = event.submitter; if(btn){btn.disabled=true;btn.textContent="Submitting…";}
  try {
    const data = await api("/api/report", {
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({
        company:$("report-company").value.trim(),
        contact:$("report-contact").value.trim(),
        details:$("report-details").value.trim()
      })
    });
    $("report-result").innerHTML = `<div class="result-box"><h4>REPORT SAVED</h4><p>${escapeHtml(data.message)}</p></div>`;
    $("report-result").classList.remove("hidden");
    $("report-form").reset();
    toast("Your report has been saved locally.");
    loadDashboard();
  } catch(err) { toast(err.message); }
  finally { if(btn){btn.disabled=false;btn.textContent="Submit report";} }
});

function tableMarkup(items) {
  if (!items.length) return `<div class="empty-state">Nothing here yet.</div>`;
  return `<table class="data-table"><thead><tr><th>OPPORTUNITY</th><th>RISK</th><th>SCORE</th><th>DATE</th><th>SAVED</th></tr></thead><tbody>${items.map(item => `<tr><td><b>${escapeHtml(item.title || "Untitled opportunity")}</b><br><small>${escapeHtml(item.company || "Company not provided")}</small></td><td><span class="risk-pill ${riskClass(item.risk_level)}">${escapeHtml(item.risk_level)}</span></td><td>${item.risk_score}/100</td><td>${escapeHtml(item.created_at || "")}</td><td><button class="save-btn" data-save-id="${item.id}">${item.saved ? "★ Saved" : "☆ Save"}</button></td></tr>`).join("")}</tbody></table>`;
}
async function bindSaveButtons(container) {
  container.querySelectorAll("[data-save-id]").forEach(btn => btn.addEventListener("click", async () => {
    try {
      const result = await api(`/api/analyses/${btn.dataset.saveId}/save`, {method:"POST"});
      toast(result.saved ? "Analysis saved." : "Analysis unsaved.");
      if (container.id === "saved-list") loadSaved(); else if (container.id === "history-list") loadHistory();
      loadDashboard();
    } catch(err) {toast(err.message);}
  }));
}
async function loadDashboard() {
  try {
    const data = await api("/api/dashboard");
    $("stat-total").textContent = data.stats.total;
    $("stat-high").textContent = data.stats.high_risk;
    $("stat-saved").textContent = data.stats.saved;
    $("stat-reports").textContent = data.stats.reports;
    $("overview-recent").innerHTML = tableMarkup(data.recent);
    bindSaveButtons($("overview-recent"));
  } catch(err) { console.error(err); }
}
async function loadHistory() {
  try {
    const data = await api("/api/history");
    $("history-list").innerHTML = tableMarkup(data.items);
    bindSaveButtons($("history-list"));
  } catch(err) { $("history-list").innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`; }
}
async function loadSaved() {
  try {
    const data = await api("/api/saved");
    $("saved-list").innerHTML = tableMarkup(data.items);
    bindSaveButtons($("saved-list"));
  } catch(err) { $("saved-list").innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`; }
}

loadDashboard();
