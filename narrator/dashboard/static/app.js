/* ============================================================
   Narrator Dashboard — Client Application
   ============================================================ */

(function () {
  "use strict";

  // ------------------------------------------------------------------
  // Tab Switching
  // ------------------------------------------------------------------

  const tabs = document.querySelectorAll(".tab");
  const panels = document.querySelectorAll(".tab-panel");

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.tab;

      tabs.forEach((t) => t.classList.remove("active"));
      panels.forEach((p) => p.classList.remove("active"));

      tab.classList.add("active");
      document.getElementById("panel-" + target).classList.add("active");

      // Load data when switching tabs
      if (target === "history") loadHistory();
    });
  });

  // ------------------------------------------------------------------
  // File List
  // ------------------------------------------------------------------

  const fileList = document.getElementById("file-list");
  const fileCount = document.getElementById("file-count");
  const selectAll = document.getElementById("select-all");
  const btnProcess = document.getElementById("btn-process");

  /** Format bytes to human-readable size. */
  function formatSize(bytes) {
    if (bytes === 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    const i = Math.floor(Math.log(bytes) / Math.log(1024));
    const size = (bytes / Math.pow(1024, i)).toFixed(i > 0 ? 1 : 0);
    return size + " " + units[i];
  }

  /** Render the file list from API data. */
  function renderFiles(files) {
    if (files.length === 0) {
      fileList.innerHTML =
        '<div class="empty-files">No pending files found. Add transcript files to the input directory.</div>';
      fileCount.textContent = "";
      return;
    }

    fileCount.textContent = files.length + " file" + (files.length !== 1 ? "s" : "");

    fileList.innerHTML = files
      .map(
        (f) => `
      <div class="file-item">
        <label>
          <input type="checkbox" class="file-checkbox" value="${escapeHtml(f.name)}">
          <span class="file-name">${escapeHtml(f.name)}</span>
        </label>
        <div class="file-meta">
          <span class="file-format">${escapeHtml(f.format)}</span>
          <span class="file-size">${formatSize(f.size)}</span>
        </div>
      </div>`
      )
      .join("");

    // Attach checkbox listeners
    document.querySelectorAll(".file-checkbox").forEach((cb) => {
      cb.addEventListener("change", updateProcessButton);
    });
  }

  /** Update the Process button enabled state. */
  function updateProcessButton() {
    const checked = document.querySelectorAll(".file-checkbox:checked");
    btnProcess.disabled = checked.length === 0;
    btnProcess.textContent =
      checked.length > 0
        ? "Process Selected (" + checked.length + ")"
        : "Process Selected";

    // Update Select All state
    const all = document.querySelectorAll(".file-checkbox");
    if (all.length === 0) {
      selectAll.checked = false;
      selectAll.indeterminate = false;
    } else if (checked.length === all.length) {
      selectAll.checked = true;
      selectAll.indeterminate = false;
    } else if (checked.length > 0) {
      selectAll.checked = false;
      selectAll.indeterminate = true;
    } else {
      selectAll.checked = false;
      selectAll.indeterminate = false;
    }
  }

  // Select All handler
  selectAll.addEventListener("change", () => {
    const checkboxes = document.querySelectorAll(".file-checkbox");
    checkboxes.forEach((cb) => {
      cb.checked = selectAll.checked;
    });
    updateProcessButton();
  });

  /** Fetch file list from API. */
  async function loadFiles() {
    try {
      const resp = await fetch("/api/files");
      const files = await resp.json();
      renderFiles(files);
    } catch (err) {
      fileList.innerHTML =
        '<div class="empty-files">Failed to load files. Is the server running?</div>';
    }
  }

  // ------------------------------------------------------------------
  // Process Flow
  // ------------------------------------------------------------------

  const processIdle = document.getElementById("process-idle");
  const processRunning = document.getElementById("process-running");
  const progressCards = document.getElementById("progress-cards");
  const btnCancel = document.getElementById("btn-cancel");

  /** Get selected file names. */
  function getSelectedFiles() {
    return Array.from(document.querySelectorAll(".file-checkbox:checked")).map(
      (cb) => cb.value
    );
  }

  /** Build a progress card element. */
  function createProgressCard(fileName) {
    const card = document.createElement("div");
    card.className = "progress-card state-queued";
    card.dataset.file = fileName;
    card.innerHTML = `
      <div class="progress-card-header">
        <span class="progress-file-name">${escapeHtml(fileName)}</span>
        <span class="progress-status status-queued">Queued</span>
      </div>
      <div class="progress-pass">&nbsp;</div>
      <div class="progress-bar-container">
        <div class="progress-bar" style="width: 0%"></div>
      </div>
    `;
    return card;
  }

  /** Transition to running state. */
  function showRunningState(files) {
    progressCards.innerHTML = "";
    files.forEach((f) => {
      progressCards.appendChild(createProgressCard(f));
    });
    processIdle.classList.add("hidden");
    processRunning.classList.remove("hidden");
  }

  /** Transition back to idle state. */
  function showIdleState() {
    processRunning.classList.add("hidden");
    processIdle.classList.remove("hidden");
    loadFiles();
  }

  // Process button handler
  btnProcess.addEventListener("click", async () => {
    const files = getSelectedFiles();
    if (files.length === 0) return;

    btnProcess.disabled = true;

    try {
      const resp = await fetch("/api/process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ files: files, force: false }),
      });

      if (!resp.ok) {
        const err = await resp.json();
        alert("Failed to start processing: " + (err.detail || resp.statusText));
        btnProcess.disabled = false;
        return;
      }

      showRunningState(files);
      connectSSE();
    } catch (err) {
      alert("Failed to start processing: " + err.message);
      btnProcess.disabled = false;
    }
  });

  // Cancel button handler
  btnCancel.addEventListener("click", () => {
    if (window._sseSource) {
      window._sseSource.close();
      window._sseSource = null;
    }
    showIdleState();
  });

  // ------------------------------------------------------------------
  // SSE Event Stream
  // ------------------------------------------------------------------

  /** Connect to the SSE event stream. */
  function connectSSE() {
    if (window._sseSource) {
      window._sseSource.close();
    }

    const source = new EventSource("/api/events");
    window._sseSource = source;

    source.addEventListener("file_started", (e) => {
      const data = JSON.parse(e.data);
      updateCard(data.file, {
        state: "running",
        status: "Running",
        pass: "Pass " + data.pass_number + "/" + data.total_passes + " - " + capitalize(data.pass_name),
        progress: ((data.pass_number - 1) / data.total_passes) * 100,
      });
    });

    source.addEventListener("file_pass", (e) => {
      const data = JSON.parse(e.data);
      updateCard(data.file, {
        state: "running",
        status: "Running",
        pass: "Pass " + data.pass_number + "/" + data.total_passes + " - " + capitalize(data.pass_name),
        progress: (data.pass_number / data.total_passes) * 100,
      });
    });

    source.addEventListener("file_completed", (e) => {
      const data = JSON.parse(e.data);
      updateCard(data.file, {
        state: "complete",
        status: "Complete",
        progress: 100,
        output: data.output_path,
      });
    });

    source.addEventListener("file_failed", (e) => {
      const data = JSON.parse(e.data);
      updateCard(data.file, {
        state: "failed",
        status: "Failed",
        progress: 100,
        error: data.error,
      });
    });

    source.addEventListener("run_completed", (e) => {
      const data = JSON.parse(e.data);
      source.close();
      window._sseSource = null;
      showRunSummary(data);
    });

    source.onerror = () => {
      // SSE will auto-reconnect; we just log quietly
      console.warn("SSE connection error");
    };
  }

  /** Update a progress card by file name. */
  function updateCard(fileName, opts) {
    const card = document.querySelector(
      '.progress-card[data-file="' + CSS.escape(fileName) + '"]'
    );
    if (!card) return;

    // Update state class
    card.className = "progress-card state-" + opts.state;

    // Update status badge
    const statusEl = card.querySelector(".progress-status");
    statusEl.className = "progress-status status-" + opts.state;
    statusEl.textContent = opts.status;

    // Update pass text
    if (opts.pass) {
      card.querySelector(".progress-pass").textContent = opts.pass;
    }

    // Update progress bar
    if (opts.progress !== undefined) {
      card.querySelector(".progress-bar").style.width = opts.progress + "%";
    }

    // Show output path on completion
    if (opts.output) {
      removeExtra(card);
      const outputEl = document.createElement("div");
      outputEl.className = "progress-output";
      outputEl.textContent = "Output: " + opts.output;
      card.appendChild(outputEl);
    }

    // Show error on failure
    if (opts.error) {
      removeExtra(card);
      const errorEl = document.createElement("div");
      errorEl.className = "progress-error";
      errorEl.textContent = "Error: " + opts.error;
      card.appendChild(errorEl);
    }
  }

  /** Remove extra output/error divs from a card. */
  function removeExtra(card) {
    card.querySelectorAll(".progress-output, .progress-error").forEach((el) =>
      el.remove()
    );
  }

  /** Show the run summary banner. */
  function showRunSummary(data) {
    const existing = document.querySelector(".run-summary");
    if (existing) existing.remove();

    const div = document.createElement("div");
    div.className = "run-summary";

    if (data.failed === 0) {
      div.classList.add("summary-success");
      div.textContent =
        "All " + data.total + " file" + (data.total !== 1 ? "s" : "") + " processed successfully.";
    } else if (data.succeeded > 0) {
      div.classList.add("summary-partial");
      div.textContent =
        data.succeeded + " of " + data.total + " files succeeded. " + data.failed + " failed.";
    } else {
      div.classList.add("summary-failed");
      div.textContent = "All " + data.total + " file" + (data.total !== 1 ? "s" : "") + " failed.";
    }

    progressCards.parentNode.insertBefore(div, progressCards.nextSibling);

    // Change Cancel button to "Back to Files"
    btnCancel.textContent = "Back to Files";
  }

  // ------------------------------------------------------------------
  // History
  // ------------------------------------------------------------------

  const historyBody = document.getElementById("history-body");
  const historyTable = document.getElementById("history-table");
  const historyEmpty = document.getElementById("history-empty");

  /** Load history from API. */
  async function loadHistory() {
    try {
      const resp = await fetch("/api/history");
      const runs = await resp.json();
      renderHistory(runs);
    } catch (err) {
      historyTable.classList.add("hidden");
      historyEmpty.classList.remove("hidden");
    }
  }

  /** Render history table. */
  function renderHistory(runs) {
    if (runs.length === 0) {
      historyTable.classList.add("hidden");
      historyEmpty.classList.remove("hidden");
      return;
    }

    historyEmpty.classList.add("hidden");
    historyTable.classList.remove("hidden");

    historyBody.innerHTML = runs
      .map(
        (run) => `
      <tr>
        <td>${formatDate(run.started_at)}</td>
        <td>${run.file_count} file${run.file_count !== 1 ? "s" : ""}</td>
        <td><span class="status-badge status-${escapeHtml(run.status)}">${capitalize(run.status)}</span></td>
        <td><button class="btn btn-secondary btn-sm" onclick="reprocess('${escapeHtml(run.id)}')">Reprocess</button></td>
      </tr>`
      )
      .join("");
  }

  // ------------------------------------------------------------------
  // Settings
  // ------------------------------------------------------------------

  const settingsForm = document.getElementById("settings-form");

  /** Load current settings from status API. */
  async function loadSettings() {
    try {
      const resp = await fetch("/api/status");
      const data = await resp.json();

      // Populate what we can from the status endpoint
      const modelInput = document.getElementById("setting-llm-model");
      const providerInput = document.getElementById("setting-llm-provider");
      if (modelInput) modelInput.value = data.model || "";
      if (providerInput) providerInput.value = data.provider || "openai";
    } catch (err) {
      // Non-critical, settings form stays with placeholders
    }
  }

  settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();

    const formData = new FormData(settingsForm);
    const settings = {};
    formData.forEach((value, key) => {
      settings[key] = value;
    });

    try {
      const resp = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });

      if (resp.ok) {
        alert("Settings saved.");
      } else {
        alert("Failed to save settings.");
      }
    } catch (err) {
      alert("Failed to save settings: " + err.message);
    }
  });

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------

  /** Escape HTML entities. */
  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  /** Capitalize first letter. */
  function capitalize(str) {
    if (!str) return "";
    return str.charAt(0).toUpperCase() + str.slice(1);
  }

  /** Format ISO date string. */
  function formatDate(iso) {
    if (!iso) return "-";
    const d = new Date(iso);
    return d.toLocaleDateString() + " " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  /** Reprocess a historical run (placeholder). */
  window.reprocess = function (runId) {
    alert("Reprocess for run " + runId + " not yet implemented.");
  };

  // ------------------------------------------------------------------
  // Init
  // ------------------------------------------------------------------

  loadFiles();
  loadSettings();
})();
