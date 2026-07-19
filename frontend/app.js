const API_BASE = "/api/v1";

document.addEventListener("DOMContentLoaded", () => {
    initTabs();
    initModals();
    loadDashboardData();
    loadRegistryData();
});

// 1. Tab Navigation
function initTabs() {
    const navItems = document.querySelectorAll(".nav-item");
    const tabPanes = document.querySelectorAll(".tab-pane");

    navItems.forEach(item => {
        item.addEventListener("click", () => {
            const targetTab = item.getAttribute("data-tab");
            
            navItems.forEach(nav => nav.classList.remove("active"));
            tabPanes.forEach(pane => pane.classList.remove("active"));

            item.classList.add("active");
            document.getElementById(`tab-${targetTab}`).classList.add("active");
            
            // Reload data specific to tabs
            if (targetTab === "analytics") {
                loadDashboardData();
            } else if (targetTab === "runs") {
                loadRunsTimeline();
            } else if (targetTab === "registry") {
                loadRegistryData();
            } else if (targetTab === "recommendations") {
                loadRecommendations();
            }
        });
    });
}

// 2. Modals Management
function initModals() {
    const runModal = document.getElementById("run-modal");
    const openBtn = document.getElementById("open-run-modal");
    const closeBtn = document.getElementById("close-run-modal");
    const runForm = document.getElementById("run-form");
    
    const outputModal = document.getElementById("output-modal");
    const closeOutputBtn = document.getElementById("close-output-modal");

    openBtn.addEventListener("click", () => {
        runModal.style.display = "flex";
    });

    closeBtn.addEventListener("click", () => {
        runModal.style.display = "none";
    });

    closeOutputBtn.addEventListener("click", () => {
        outputModal.style.display = "none";
    });

    // Handle trigger submit
    runForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const submitBtn = document.getElementById("submit-run-btn");
        submitBtn.disabled = true;
        submitBtn.innerText = "Running Evaluations...";

        const promptSelect = document.getElementById("modal-prompt-select").value.split(":");
        const datasetSelect = document.getElementById("modal-dataset-select").value;
        const budget = parseFloat(document.getElementById("modal-budget").value);

        try {
            const response = await fetch(`${API_BASE}/evaluations/run`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    prompt_name: promptSelect[0],
                    prompt_version: parseInt(promptSelect[1]),
                    dataset_name: datasetSelect,
                    initiator: "engineer_ui",
                    cost_budget: budget
                })
            });
            const data = await response.json();
            
            runModal.style.display = "none";
            alert(`Evaluation completed!\nReadiness Score: ${data.readiness_score}\nDecision: ${data.deployment_decision}`);
            loadDashboardData();
        } catch (err) {
            console.error(err);
            alert("Error triggering evaluation execution.");
        } finally {
            submitBtn.disabled = false;
            submitBtn.innerText = "Execute Plan";
        }
    });
}

// 3. Load Analytics & Dashboard data
async function loadDashboardData() {
    try {
        const res = await fetch(`${API_BASE}/dashboard/analytics`);
        const data = await res.json();

        renderSpeedometer(data.readiness);
        renderLeaderboard(data.leaderboard);
        renderTrendsChart(data.trends);
        renderHeatmap(data.heatmap);
        
        // Update badge count
        const badge = document.getElementById("rec-badge");
        badge.innerText = data.recommendations.length;
    } catch (err) {
        console.error("Error loading dashboard metrics:", err);
    }
}

// 4. Render speedometer gauge
function renderSpeedometer(readiness) {
    const score = readiness.score;
    const decision = readiness.decision;
    const violations = readiness.violations;

    document.getElementById("readiness-score").innerText = `${score}%`;
    const decisionPill = document.getElementById("readiness-decision");
    decisionPill.innerText = decision;
    decisionPill.className = `decision-pill ${decision.toLowerCase()}`;

    // Adjust gauge stroke offset (circumference of semi-circle radius 40 is ~125.6)
    const circumference = 125.6;
    const offset = circumference - (score / 100) * circumference;
    document.getElementById("gauge-progress").style.strokeDashoffset = offset;

    // Violations list
    const container = document.getElementById("readiness-violations");
    container.innerHTML = "";
    if (violations && violations.length > 0) {
        violations.forEach(v => {
            const el = document.createElement("div");
            el.innerText = v;
            container.appendChild(el);
        });
    } else {
        container.innerHTML = "<div>No quality policy violations detected. Build is green.</div>";
    }
}

// 5. Render Leaderboard table
function renderLeaderboard(models) {
    const tbody = document.getElementById("leaderboard-body");
    tbody.innerHTML = "";

    if (!models || models.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="placeholder">No models registered.</td></tr>`;
        return;
    }

    models.forEach(m => {
        const getScoreClass = (s) => s >= 0.9 ? "high" : s >= 0.8 ? "medium" : "low";
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td><strong>${m.model_name}</strong> <span style="font-size:10px;color:var(--text-secondary)">(${m.provider})</span></td>
            <td><span class="score-badge ${getScoreClass(m.groundedness)}">${m.groundedness.toFixed(2)}</span></td>
            <td><span class="score-badge ${getScoreClass(m.faithfulness)}">${m.faithfulness.toFixed(2)}</span></td>
            <td><span class="score-badge ${getScoreClass(m.tool_success_rate)}">${(m.tool_success_rate * 100).toFixed(0)}%</span></td>
            <td>${m.latency_ms.toFixed(0)}ms</td>
            <td>$${m.cost_per_1k_runs.toFixed(4)}</td>
        `;
        tbody.appendChild(tr);
    });
}

// 6. Draw Latency Trend SVG Chart
function renderTrendsChart(trends) {
    const container = document.getElementById("trend-chart");
    container.innerHTML = "";

    if (!trends || trends.length === 0) {
        container.innerHTML = "<div class='placeholder'>No timeline data found.</div>";
        return;
    }

    const width = 450;
    const height = 150;
    const padding = 25;

    // Latency points mapping
    const latencies = trends.map(t => t.avg_latency);
    const costs = trends.map(t => t.total_cost);
    const dates = trends.map(t => t.date_day);

    const minLat = Math.min(...latencies) * 0.9;
    const maxLat = Math.max(...latencies) * 1.1;
    
    // Convert to pixel coords
    const points = trends.map((t, idx) => {
        const x = padding + (idx / (trends.length - 1)) * (width - 2 * padding);
        const y = height - padding - ((t.avg_latency - minLat) / (maxLat - minLat)) * (height - 2 * padding);
        return { x, y };
    });

    let pathD = `M ${points[0].x} ${points[0].y}`;
    for (let i = 1; i < points.length; i++) {
        pathD += ` L ${points[i].x} ${points[i].y}`;
    }

    let svgContent = `
        <svg class="trend-svg" viewBox="0 0 ${width} ${height}">
            <defs>
                <linearGradient id="chart-grad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stop-color="var(--primary)" stop-opacity="0.2"/>
                    <stop offset="100%" stop-color="var(--primary)" stop-opacity="0"/>
                </linearGradient>
            </defs>
            <!-- Grid lines -->
            <line x1="${padding}" y1="${padding}" x2="${width - padding}" y2="${padding}" class="chart-axis" />
            <line x1="${padding}" y1="${height - padding}" x2="${width - padding}" y2="${height - padding}" class="chart-axis" />
            
            <!-- Area fill -->
            <path d="${pathD} L ${points[points.length-1].x} ${height - padding} L ${points[0].x} ${height - padding} Z" fill="url(#chart-grad)" />
            
            <!-- Primary Line -->
            <path d="${pathD}" class="chart-line" />
            
            <!-- Nodes -->
            ${points.map((p, i) => `<circle cx="${p.x}" cy="${p.y}" r="4" fill="var(--primary)" />`).join("")}
            
            <!-- Text Labels -->
            <text x="${padding}" y="${height - 5}" class="chart-text">${dates[0]}</text>
            <text x="${width - padding - 40}" y="${height - 5}" class="chart-text">${dates[dates.length-1]}</text>
            <text x="${padding - 10}" y="${padding + 5}" class="chart-text" text-anchor="end">${Math.round(maxLat)}ms</text>
            <text x="${padding - 10}" y="${height - padding}" class="chart-text" text-anchor="end">${Math.round(minLat)}ms</text>
        </svg>
    `;
    container.innerHTML = svgContent;
}

// 7. Render Heatmap grid
function renderHeatmap(heatmap) {
    const container = document.getElementById("heatmap-container");
    container.innerHTML = "";

    if (!heatmap || heatmap.length === 0) {
        container.innerHTML = "<div class='placeholder'>No evaluation results.</div>";
        return;
    }

    const grid = document.createElement("div");
    grid.className = "heatmap-grid";

    heatmap.forEach(h => {
        const rate = h.hallucination_rate;
        // Determine color based on rate (0 to 1)
        // Greenish/Cyan for low hallucination, Red/Purple for high
        let bgColor = "rgba(16, 185, 129, 0.1)";
        let textColor = "var(--success)";
        let border = "1px solid rgba(16, 185, 129, 0.3)";

        if (rate > 0.25) {
            bgColor = "rgba(239, 68, 68, 0.15)";
            textColor = "var(--danger)";
            border = "1px solid rgba(239, 68, 68, 0.4)";
        } else if (rate > 0.1) {
            bgColor = "rgba(245, 158, 11, 0.15)";
            textColor = "var(--warning)";
            border = "1px solid rgba(245, 158, 11, 0.4)";
        }

        const cell = document.createElement("div");
        cell.className = "heatmap-cell";
        cell.style.background = bgColor;
        cell.style.color = textColor;
        cell.style.border = border;
        
        cell.innerHTML = `
            <div style="font-size:9px;opacity:0.8">${h.prompt}</div>
            <div style="font-size:10px;font-weight:bold;margin:2px 0">${h.model}</div>
            <span>${(rate * 100).toFixed(0)}%</span>
        `;
        grid.appendChild(cell);
    });

    container.appendChild(grid);
    
    const label = document.createElement("div");
    label.className = "heatmap-label";
    label.innerHTML = "Note: Hallucination rate calculated as average (1 - groundedness score). Cells display prompt vs. target evaluator models.";
    container.appendChild(label);
}

// 8. Load Timeline of runs
async function loadRunsTimeline() {
    try {
        const res = await fetch(`${API_BASE}/evaluations/runs`);
        const runs = await res.json();
        
        const tbody = document.getElementById("runs-body");
        tbody.innerHTML = "";

        if (runs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" class="placeholder">No execution runs recorded yet.</td></tr>`;
            return;
        }

        runs.forEach(r => {
            const tr = document.createElement("tr");
            tr.style.cursor = "pointer";
            tr.addEventListener("click", () => showRunDetails(r.id));
            
            const start = new Date(r.started_at);
            const dateStr = start.toLocaleString();
            
            const duration = r.completed_at ? `${Math.round((new Date(r.completed_at) - start) / 1000)}s` : "--";
            const readiness = r.metadata.readiness_score !== undefined ? `${r.metadata.readiness_score}%` : "Pending";
            
            let statusBadge = `<span style="color:var(--warning)">${r.status}</span>`;
            if (r.status === "COMPLETED") statusBadge = `<span style="color:var(--success)">${r.status}</span>`;
            if (r.status === "FAILED") statusBadge = `<span style="color:var(--danger)">${r.status}</span>`;

            tr.innerHTML = `
                <td><code>${r.id.substring(0,8)}...</code></td>
                <td><span style="font-size:11px;color:var(--text-secondary)">${r.initiator}</span></td>
                <td>${statusBadge}</td>
                <td><strong>${readiness}</strong></td>
                <td>${r.pipeline_name || "Custom Run"} (Commit: <code>${r.metadata.git_commit || "n/a"}</code>)</td>
                <td>${dateStr}</td>
                <td>${duration}</td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error(err);
    }
}

// 9. Show details of particular Run
async function showRunDetails(runId) {
    try {
        const res = await fetch(`${API_BASE}/evaluations/runs/${runId}/results`);
        const results = await res.json();

        document.getElementById("detail-run-id").innerText = runId;
        const tbody = document.getElementById("run-details-body");
        tbody.innerHTML = "";

        results.forEach(item => {
            const tr = document.createElement("tr");
            const querySnippet = item.input_payload.query.length > 50 ? item.input_payload.query.substring(0, 50) + "..." : item.input_payload.query;
            
            const g = item.groundedness !== null ? item.groundedness.toFixed(2) : "--";
            const f = item.faithfulness !== null ? item.faithfulness.toFixed(2) : "--";
            
            tr.innerHTML = `
                <td><code>${item.trace_id}</code></td>
                <td><strong>${item.model_name}</strong></td>
                <td><span title="${item.input_payload.query}">${querySnippet}</span></td>
                <td><span class="score-badge ${g >= 0.85 ? 'high' : 'low'}">${g}</span></td>
                <td><span class="score-badge ${f >= 0.85 ? 'high' : 'low'}">${f}</span></td>
                <td>${item.latency_ms}ms</td>
                <td>$${item.token_cost.toFixed(5)}</td>
                <td><button class="btn btn-secondary btn-sm" id="btn-trace-${item.id}">Inspect</button></td>
            `;
            tbody.appendChild(tr);
            
            document.getElementById(`btn-trace-${item.id}`).addEventListener("click", (e) => {
                e.stopPropagation();
                showTraceModal(item);
            });
        });

        document.getElementById("run-detail-panel").style.display = "block";
        document.getElementById("run-detail-panel").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
        console.error(err);
    }
}

// 10. Trace inspection detail popup
function showTraceModal(trace) {
    document.getElementById("output-query").innerText = trace.input_payload.query;
    document.getElementById("output-context").innerText = JSON.stringify(trace.actual_context, null, 2);
    document.getElementById("output-text").innerText = trace.actual_output;
    document.getElementById("output-tools").innerText = JSON.stringify(trace.actual_tools, null, 2);

    document.getElementById("output-modal").style.display = "flex";
}

// 11. Load prompts & datasets registry explorer
async function loadRegistryData() {
    try {
        // Prompts
        const promptsRes = await fetch(`${API_BASE}/registry/prompts`);
        const prompts = await promptsRes.json();
        
        const promptsBody = document.getElementById("prompts-body");
        promptsBody.innerHTML = "";
        
        // Populate modal select
        const modalPromptSelect = document.getElementById("modal-prompt-select");
        modalPromptSelect.innerHTML = "";

        prompts.forEach(p => {
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td><strong>${p.name}</strong></td>
                <td><code>v${p.version}</code></td>
                <td><pre style="font-size:10px;max-height:60px;overflow-y:auto;white-space:pre-wrap;color:var(--text-secondary)">${p.template}</pre></td>
                <td>${new Date(p.created_at).toLocaleString()}</td>
            `;
            promptsBody.appendChild(tr);

            // Add select item
            const opt = document.createElement("option");
            opt.value = `${p.name}:${p.version}`;
            opt.innerText = `${p.name} (v${p.version})`;
            modalPromptSelect.appendChild(opt);
        });

        // Datasets
        const datasetsRes = await fetch(`${API_BASE}/registry/datasets`);
        const datasets = await datasetsRes.json();
        
        const datasetsBody = document.getElementById("datasets-body");
        datasetsBody.innerHTML = "";
        
        const modalDatasetSelect = document.getElementById("modal-dataset-select");
        modalDatasetSelect.innerHTML = "";

        datasets.forEach(d => {
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td><strong>${d.name}</strong></td>
                <td><code>${d.created_by}</code></td>
                <td>${d.description}</td>
                <td>
                    <button class="btn btn-secondary btn-sm" id="btn-ds-${d.id}">View Cases</button>
                    <button class="btn btn-secondary btn-sm" id="btn-ds-gen-${d.id}">Auto Synth</button>
                </td>
            `;
            datasetsBody.appendChild(tr);
            
            document.getElementById(`btn-ds-${d.id}`).addEventListener("click", () => showDatasetEntries(d.id, d.name));
            document.getElementById(`btn-ds-gen-${d.id}`).addEventListener("click", () => triggerAutoSynthesis(d.id));

            const opt = document.createElement("option");
            opt.value = d.name;
            opt.innerText = d.name;
            modalDatasetSelect.appendChild(opt);
        });
    } catch (err) {
        console.error(err);
    }
}

// 12. Show dataset entries
async function showDatasetEntries(datasetId, datasetName) {
    try {
        const res = await fetch(`${API_BASE}/registry/datasets/${datasetId}/entries`);
        const entries = await res.json();
        
        document.getElementById("detail-dataset-name").innerText = datasetName;
        const tbody = document.getElementById("dataset-entries-body");
        tbody.innerHTML = "";

        entries.forEach(e => {
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td><code>${e.input_payload.query}</code></td>
                <td><span style="font-size:11px;color:var(--text-secondary)">${e.expected_output || "n/a"}</span></td>
                <td><pre style="font-size:10px;color:#a5b4fc">${JSON.stringify(e.reference_documents, null, 2)}</pre></td>
                <td><code>${JSON.stringify(e.expected_tools)}</code></td>
                <td>${e.tags.map(t => `<span class="score-badge medium" style="font-size:9px;margin:2px">${t}</span>`).join("")}</td>
            `;
            tbody.appendChild(tr);
        });

        document.getElementById("dataset-entries-panel").style.display = "block";
        document.getElementById("dataset-entries-panel").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
        console.error(err);
    }
}

// 13. Trigger Dataset Synthesis dynamically
async function triggerAutoSynthesis(datasetId) {
    if (!confirm("Run Autonomous Dataset Generation Agent to parse logs and create adversarial cases?")) return;
    
    try {
        const res = await fetch(`${API_BASE}/registry/datasets/gen`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ dataset_id: datasetId, count: 2 })
        });
        const data = await res.json();
        alert(data.message);
        loadRegistryData();
    } catch (err) {
        console.error(err);
        alert("Failed to synthesize dataset entries.");
    }
}

// 14. Load Reflection reports & recommendations
async function loadRecommendations() {
    try {
        const res = await fetch(`${API_BASE}/dashboard/analytics`);
        const data = await res.json();
        
        const container = document.getElementById("recommendations-list");
        container.innerHTML = "";

        if (data.recommendations.length === 0) {
            container.innerHTML = `
                <div class="card">
                    <div class="card-body" style="text-align:center;color:var(--text-secondary)">
                        No reflection recommendations active. System status is stable.
                    </div>
                </div>
            `;
            return;
        }

        data.recommendations.forEach(r => {
            const card = document.createElement("div");
            card.className = "card reflection-card";
            card.innerHTML = `
                <div class="card-body">
                    <div class="reflection-title-group">
                        <span class="score-badge low">FAILURE METRIC REGRESSION</span>
                        <span style="font-size:12px;color:var(--text-secondary)">Detected in Run ${r.run_id.substring(0,8)}... (Commit: <code>${r.run_metadata.git_commit}</code>)</span>
                    </div>
                    <h3 style="margin-bottom:10px;color:var(--primary)">${r.failure_cluster}</h3>
                    <p style="font-size:13px;line-height:1.6;margin-bottom:14px">
                        <strong>Root Cause Diagnosis:</strong><br>
                        ${r.root_cause.replace(/\n/g, "<br>")}
                    </p>
                    <div class="reflection-recs">
                        <strong>Recommended Platform Fixes:</strong><br>
                        <span style="font-size:13px;line-height:1.6">${r.recommended_fix.replace(/\n/g, "<br>")}</span>
                        <div style="margin-top:10px;">
                            <span class="recs-tag">Predicted Best Model: ${r.predicted_best_model}</span>
                            <span class="recs-tag" style="background:rgba(0,240,255,0.05);border-color:rgba(0,240,255,0.2);color:var(--primary)">Recommendation Status: ${r.status}</span>
                        </div>
                    </div>
                </div>
            `;
            container.appendChild(card);
        });
    } catch (err) {
        console.error(err);
    }
}
