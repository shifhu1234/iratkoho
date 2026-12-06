const API_BASE = "/api/v1";

let templatesCache = [];
let selectedImageFile = null;
let selectedPdfFile = null;

function showToast(message, isError = false) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.add("hidden"), 4000);
}

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "–";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatTime(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("hu-HU", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function apiFetch(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

async function refreshHealth() {
  const pill = document.getElementById("healthIndicator");
  const label = document.getElementById("healthText");
  if (!pill || !label) return;
  try {
    const res = await fetch("/health/ready");
    if (res.ok) {
      pill.classList.remove("degraded");
      pill.classList.add("ok");
      label.textContent = "Rendszer online";
    } else {
      pill.classList.remove("ok");
      pill.classList.add("degraded");
      label.textContent = "Részleges hiba";
    }
  } catch (_) {
    pill.classList.remove("ok");
    pill.classList.add("degraded");
    label.textContent = "Kapcsolat megszakadt";
  }
}

async function loadTemplates() {
  try {
    templatesCache = await apiFetch("/templates");
    const select = document.getElementById("pdfTemplate");
    templatesCache.forEach((tpl) => {
      const opt = document.createElement("option");
      opt.value = tpl.slug;
      opt.textContent = `${tpl.name} (${tpl.category})`;
      select.appendChild(opt);
    });
    if (templatesCache.length > 0) {
      const defaultTpl = templatesCache.find((t) => t.slug === "heti-devops-riport") || templatesCache[0];
      select.value = defaultTpl.slug;
      document.getElementById("pdfTitle").value = defaultTpl.name;
      document.getElementById("pdfContent").value = defaultTpl.default_markdown;
    }
  } catch (err) {
    showToast(`Sablonok betöltése sikertelen: ${err.message}`, true);
  }
}

async function refreshStats() {
  try {
    const s = await apiFetch("/stats");
    document.getElementById("statTotal").textContent = s.total_jobs;
    document.getElementById("statQueue").textContent = `Várólista: ${s.queue_length}`;
    document.getElementById("statDone").textContent = s.done_jobs;
    document.getElementById("statActive").textContent = `Folyamatban: ${s.pending_jobs + s.processing_jobs}`;
    document.getElementById("statDlq").textContent = s.dead_letter_jobs + s.failed_jobs;
    document.getElementById("statFailed").textContent = `DLQ: ${s.dead_letter_jobs} • Hibás: ${s.failed_jobs}`;
    document.getElementById("statSaved").textContent = `${s.total_saved_mb.toFixed(2)} MB`;
    document.getElementById("statRatio").textContent = `Átlagos tömörítés: ${s.avg_compression_ratio_pct.toFixed(1)}%`;
  } catch (_) {}
}

async function refreshJobs() {
  const statusFilter = document.getElementById("statusFilter").value;
  const qs = statusFilter ? `?status=${encodeURIComponent(statusFilter)}&limit=50` : "?limit=50";
  try {
    const data = await apiFetch(`/jobs${qs}`);
    const tbody = document.getElementById("jobsTableBody");
    if (!data.items.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-cell">Még nincs feladat. Küldj be egy riportot vagy képet fent!</td></tr>';
      return;
    }

    tbody.innerHTML = data.items
      .map((job) => {
        const sizeText = job.optimized_size_bytes != null
          ? `${formatBytes(job.original_size_bytes)} → ${formatBytes(job.optimized_size_bytes)}`
          : formatBytes(job.original_size_bytes);
        const ratioVal = job.compression_ratio_pct;
        const ratioText = ratioVal != null ? `${ratioVal.toFixed(1)}%` : "–";
        const ratioClass = ratioVal != null && ratioVal > 0 ? "mono-cell ratio-positive" : "mono-cell";

        const downloadBtn = job.status === "DONE"
          ? `<a class="btn btn-primary btn-sm" href="${API_BASE}/jobs/${job.id}/download">Letöltés</a>`
          : "";
        const retryBtn = (job.status === "DEAD_LETTER" || job.status === "FAILED")
          ? `<button class="btn btn-warning btn-sm" data-retry="${job.id}" type="button">Újrapróbálás</button>`
          : "";

        return `
          <tr>
            <td>
              <div class="job-title">${escapeHtml(job.title || job.original_filename)}</div>
              <div class="job-sub">${escapeHtml(job.id.slice(0, 8))} &bull; próba: ${job.retry_count}/${job.max_retries}</div>
            </td>
            <td><span class="type-pill">${escapeHtml(job.job_type)}</span></td>
            <td><span class="badge badge-${escapeHtml(job.status)}">${escapeHtml(job.status)}</span></td>
            <td class="mono-cell">${sizeText}</td>
            <td class="${ratioClass}">${ratioText}</td>
            <td class="mono-cell">${formatTime(job.created_at)}</td>
            <td>
              <div class="actions-cell">
                ${downloadBtn}
                ${retryBtn}
                <button class="btn btn-ghost btn-sm" data-events="${job.id}" type="button">Napló</button>
              </div>
            </td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    showToast(`Feladatlista frissítési hiba: ${err.message}`, true);
  }
}

async function openEventModal(jobId) {
  try {
    const job = await apiFetch(`/jobs/${jobId}`);
    document.getElementById("modalTitle").textContent = `Eseménynapló – ${job.title || job.id.slice(0, 8)}`;
    document.getElementById("modalMeta").innerHTML = `
      <strong>ID:</strong> <code>${escapeHtml(job.id)}</code> &nbsp;|&nbsp;
      <strong>Státusz:</strong> <span class="badge badge-${escapeHtml(job.status)}">${escapeHtml(job.status)}</span> &nbsp;|&nbsp;
      <strong>Correlation ID:</strong> <code>${escapeHtml(job.correlation_id || "–")}</code>
      ${job.error_message ? `<br/><strong>Utolsó hiba:</strong> ${escapeHtml(job.error_message)}` : ""}
    `;
    const eventsEl = document.getElementById("modalEvents");
    eventsEl.innerHTML = job.events
      .map(
        (ev) => `
        <div class="timeline-item">
          <div class="timeline-top">
            <strong>${escapeHtml(ev.event_type)}</strong>
            <span>${formatTime(ev.created_at)}</span>
          </div>
          <div>${escapeHtml(ev.message)}</div>
        </div>
      `
      )
      .join("");
    document.getElementById("eventModal").classList.remove("hidden");
  } catch (err) {
    showToast(`Napló betöltése sikertelen: ${err.message}`, true);
  }
}

async function retryJob(jobId) {
  try {
    await apiFetch(`/jobs/${jobId}/retry`, { method: "POST" });
    showToast("Feladat visszatéve a sorba újrapróbálásra!");
    await Promise.all([refreshJobs(), refreshStats()]);
  } catch (err) {
    showToast(`Újrapróbálás sikertelen: ${err.message}`, true);
  }
}

function setupTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-content").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      document.querySelector(`[data-panel="${btn.dataset.tab}"]`).classList.add("active");
    });
  });
}

function setupForms() {
  document.getElementById("pdfTemplate").addEventListener("change", (e) => {
    const tpl = templatesCache.find((t) => t.slug === e.target.value);
    if (tpl) {
      document.getElementById("pdfTitle").value = tpl.name;
      document.getElementById("pdfContent").value = tpl.default_markdown;
    }
  });

  document.getElementById("pdfForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        title: document.getElementById("pdfTitle").value.trim(),
        content: document.getElementById("pdfContent").value,
        content_format: "markdown",
        template_slug: document.getElementById("pdfTemplate").value || null,
        optimization_profile: document.getElementById("pdfProfile").value,
        simulate_failure: document.getElementById("pdfSimulateFailure").checked,
      };
      const job = await apiFetch("/jobs/pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showToast(`PDF feladat sorba állítva (${job.id.slice(0, 8)})`);
      await Promise.all([refreshJobs(), refreshStats()]);
    } catch (err) {
      showToast(`PDF beküldési hiba: ${err.message}`, true);
    }
  });

  // PDF Tömörítő & PDF -> Markdown feltöltő
  const pdfDropzone = document.getElementById("pdfDropzone");
  const pdfFileInput = document.getElementById("pdfUploadFile");
  const pdfFileInfo = document.getElementById("pdfUploadFileInfo");
  const pdfToolMode = document.getElementById("pdfToolMode");
  const pdfToolProfileWrap = document.getElementById("pdfToolProfileWrap");
  const pdfToolMdOptsWrap = document.getElementById("pdfToolMdOptsWrap");
  const pdfToolSubmitBtn = document.getElementById("pdfToolSubmitBtn");

  const setSelectedPdfFile = (file) => {
    selectedPdfFile = file;
    pdfFileInfo.textContent = file
      ? `Kiválasztva: ${file.name} (${formatBytes(file.size)})`
      : "Meglévő PDF tömörítése vagy szöveg kinyerése Markdown (.md) fájlba (max. 25 MB)";
  };

  pdfDropzone.addEventListener("click", () => pdfFileInput.click());
  pdfDropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pdfFileInput.click();
    }
  });
  pdfFileInput.addEventListener("change", () => setSelectedPdfFile(pdfFileInput.files[0] || null));
  pdfDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    pdfDropzone.classList.add("dragover");
  });
  pdfDropzone.addEventListener("dragleave", () => pdfDropzone.classList.remove("dragover"));
  pdfDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    pdfDropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setSelectedPdfFile(e.dataTransfer.files[0]);
  });

  pdfToolMode.addEventListener("change", () => {
    const isMd = pdfToolMode.value === "to-markdown";
    pdfToolProfileWrap.classList.toggle("hidden", isMd);
    pdfToolMdOptsWrap.classList.toggle("hidden", !isMd);
    pdfToolSubmitBtn.textContent = isMd ? "Konvertálás Markdownba (.md)" : "PDF tömörítése";
  });

  document.getElementById("pdfToolsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!selectedPdfFile) {
      showToast("Kérlek válassz ki egy .pdf fájlt!", true);
      return;
    }
    const isMd = pdfToolMode.value === "to-markdown";
    try {
      const form = new FormData();
      form.append("file", selectedPdfFile);
      form.append("simulate_failure", String(document.getElementById("pdfToolSimulateFailure").checked));
      let endpoint = "/jobs/pdf/optimize";
      if (isMd) {
        endpoint = "/jobs/pdf/to-markdown";
        form.append("include_page_headers", String(document.getElementById("pdfIncludePageHeaders").checked));
      } else {
        form.append("optimization_profile", document.getElementById("pdfUploadProfile").value);
      }
      const job = await apiFetch(endpoint, { method: "POST", body: form });
      showToast(
        isMd
          ? `PDF → Markdown feladat sorba állítva (${job.id.slice(0, 8)})`
          : `PDF tömörítés sorba állítva (${job.id.slice(0, 8)})`
      );
      await Promise.all([refreshJobs(), refreshStats()]);
    } catch (err) {
      showToast(`PDF feltöltési hiba: ${err.message}`, true);
    }
  });

  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("imageFile");
  const fileInfo = document.getElementById("imageFileInfo");

  const setSelectedFile = (file) => {
    selectedImageFile = file;
    fileInfo.textContent = file
      ? `Kiválasztva: ${file.name} (${formatBytes(file.size)})`
      : "Támogatott: PNG, JPG, WebP, BMP, TIFF (max. 25 MB)";
  };

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => setSelectedFile(fileInput.files[0] || null));
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setSelectedFile(e.dataTransfer.files[0]);
  });

  const slider = document.getElementById("targetSizeKb");
  slider.addEventListener("input", () => {
    document.getElementById("targetSizeValue").textContent = `${slider.value} KB`;
  });

  document.getElementById("imageForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!selectedImageFile) {
      showToast("Kérlek válassz ki egy képfájlt!", true);
      return;
    }
    try {
      const form = new FormData();
      form.append("file", selectedImageFile);
      form.append("target_size_kb", slider.value);
      form.append("output_format", document.getElementById("outputFormat").value);
      form.append("watermark_text", document.getElementById("watermarkText").value.trim());
      form.append("simulate_failure", String(document.getElementById("imageSimulateFailure").checked));
      const job = await apiFetch("/jobs/image", { method: "POST", body: form });
      showToast(`Képoptimalizálás sorba állítva (${job.id.slice(0, 8)})`);
      await Promise.all([refreshJobs(), refreshStats()]);
    } catch (err) {
      showToast(`Képfeltöltési hiba: ${err.message}`, true);
    }
  });

  document.getElementById("batchForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const files = document.getElementById("batchFiles").files;
    if (!files.length) {
      showToast("Válassz ki legalább egy fájlt!", true);
      return;
    }
    try {
      const form = new FormData();
      form.append("title", document.getElementById("batchTitle").value.trim());
      for (const f of files) form.append("files", f);
      const job = await apiFetch("/jobs/batch", { method: "POST", body: form });
      showToast(`Kötegelt feladat (${files.length} fájl) sorba állítva!`);
      await Promise.all([refreshJobs(), refreshStats()]);
    } catch (err) {
      showToast(`Kötegelt beküldési hiba: ${err.message}`, true);
    }
  });
}

function setupTableActions() {
  document.getElementById("jobsTableBody").addEventListener("click", (e) => {
    const retryBtn = e.target.closest("[data-retry]");
    if (retryBtn) return retryJob(retryBtn.dataset.retry);
    const eventsBtn = e.target.closest("[data-events]");
    if (eventsBtn) return openEventModal(eventsBtn.dataset.events);
  });

  document.getElementById("statusFilter").addEventListener("change", refreshJobs);
  document.getElementById("refreshBtn").addEventListener("click", () => {
    refreshJobs();
    refreshStats();
    refreshHealth();
  });

  const modal = document.getElementById("eventModal");
  const closeModal = () => modal.classList.add("hidden");
  document.getElementById("closeModalBtn").addEventListener("click", closeModal);
  modal.querySelector(".modal-backdrop").addEventListener("click", closeModal);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) closeModal();
  });
}

function setupTheme() {
  const toggle = document.getElementById("themeToggle");
  const root = document.documentElement;
  const saved = localStorage.getItem("iratkoho-theme");
  const initial = saved === "dark" || saved === "light" ? saved : "light";

  const applyTheme = (theme) => {
    root.setAttribute("data-theme", theme);
    toggle.textContent = theme === "dark" ? "Világos mód" : "Sötét mód";
    localStorage.setItem("iratkoho-theme", theme);
  };

  applyTheme(initial);
  toggle.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  setupTabs();
  setupForms();
  setupTableActions();
  setupTheme();
  await Promise.all([loadTemplates(), refreshHealth(), refreshStats(), refreshJobs()]);
  setInterval(() => {
    refreshStats();
    refreshJobs();
    refreshHealth();
  }, 3000);
});
