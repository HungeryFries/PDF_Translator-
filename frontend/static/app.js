(() => {
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  const fileLabel = document.getElementById("fileLabel");
  const direction = document.getElementById("direction");
  const translateBtn = document.getElementById("translateBtn");
  const pauseBtn = document.getElementById("pauseBtn");
  const resumeBtn = document.getElementById("resumeBtn");
  const downloadBtn = document.getElementById("downloadBtn");
  const clearLogBtn = document.getElementById("clearLogBtn");
  const consoleEl = document.getElementById("console");
  const stageLabel = document.getElementById("stageLabel");
  const percentLabel = document.getElementById("percentLabel");
  const progressFill = document.getElementById("progressFill");
  const etaLabel = document.getElementById("etaLabel");

  let currentJobId = null;
  let selectedFile = null;
  let eventSource = null;
  let currentStatus = "idle";

  const ACTIVE = new Set([
    "extracting",
    "detecting_chapters",
    "translating",
    "rebuilding",
    "saving",
  ]);

  function log(message, isError = false) {
    const line = document.createElement("div");
    if (isError) line.className = "err";
    const stamp = new Date().toLocaleTimeString();
    line.textContent = `[${stamp}] ${message}`;
    consoleEl.appendChild(line);
    consoleEl.scrollTop = consoleEl.scrollHeight;
  }

  function setProgress(percent, stage, message, etaSeconds) {
    const value = Math.max(0, Math.min(100, Number(percent) || 0));
    progressFill.style.width = `${value}%`;
    percentLabel.textContent = `${Math.round(value)}%`;
    stageLabel.textContent = message || stage || "Working...";
    if (etaSeconds == null) {
      etaLabel.textContent = "ETA: —";
    } else {
      const s = Math.max(0, Math.round(etaSeconds));
      etaLabel.textContent =
        s < 60 ? `ETA: ~${s}s` : `ETA: ~${Math.floor(s / 60)}m ${s % 60}s`;
    }
  }

  function updateControlButtons(status) {
    currentStatus = status || currentStatus;
    const running = ACTIVE.has(currentStatus);
    const paused = currentStatus === "paused";
    const done = currentStatus === "completed" || currentStatus === "failed";

    pauseBtn.disabled = !running;
    resumeBtn.disabled = !paused;
    translateBtn.disabled = running || paused || !selectedFile || done && !selectedFile;
    if (selectedFile && !running && !paused && currentStatus !== "completed") {
      translateBtn.disabled = false;
    }
    if (done && currentStatus === "completed") {
      translateBtn.disabled = false;
    }
  }

  function closeEvents() {
    if (eventSource) {
      eventSource.close();
      eventSource = null;
    }
  }

  function subscribe(jobId) {
    closeEvents();
    eventSource = new EventSource(`/api/jobs/${jobId}/events`);

    const handlePayload = (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch {
        return;
      }

      if (payload.status) {
        updateControlButtons(payload.status);
      }

      if (payload.progress) {
        setProgress(
          payload.progress.percent,
          payload.progress.stage,
          payload.progress.message,
          payload.progress.eta_seconds
        );
      }

      if (payload.type === "log" && payload.event) {
        log(payload.event.message, payload.event.level === "ERROR");
      }

      if (payload.type === "snapshot" && Array.isArray(payload.logs)) {
        if (!consoleEl.childElementCount) {
          payload.logs.forEach((entry) => log(entry.message, entry.level === "ERROR"));
        }
      }

      if (payload.status === "completed") {
        downloadBtn.dataset.jobId = jobId;
        downloadBtn.href = `/api/jobs/${jobId}/download`;
        downloadBtn.classList.remove("hidden");
        updateControlButtons("completed");
        log("Finished. You can download the PDF.");
        closeEvents();
      }

      if (payload.status === "failed") {
        updateControlButtons("failed");
        log(payload.error || "Translation failed.", true);
        closeEvents();
      }
    };

    eventSource.addEventListener("snapshot", handlePayload);
    eventSource.addEventListener("progress", handlePayload);
    eventSource.addEventListener("log", handlePayload);
    eventSource.onerror = () => {};
  }

  async function ensureJob() {
    if (currentJobId) return currentJobId;
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ direction: direction.value }),
    });
    if (!res.ok) throw new Error("Could not create job");
    const data = await res.json();
    currentJobId = data.id;
    subscribe(currentJobId);
    return currentJobId;
  }

  async function uploadFile(file) {
    selectedFile = file;
    fileLabel.textContent = file.name;
    translateBtn.disabled = true;
    pauseBtn.disabled = true;
    resumeBtn.disabled = true;
    downloadBtn.classList.add("hidden");
    setProgress(0, "uploading", "Uploading...", null);
    log(`Selected ${file.name}`);

    const jobId = await ensureJob();
    const form = new FormData();
    form.append("file", file);
    form.append("direction", direction.value);

    const res = await fetch(`/api/jobs/${jobId}/upload`, {
      method: "POST",
      body: form,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Upload failed");
    }
    const data = await res.json();
    log(`Found ${data.page_count} pages.`);
    currentStatus = "pending";
    updateControlButtons("pending");
    setProgress(8, "uploaded", "Ready to translate", null);
  }

  async function startTranslation() {
    if (!selectedFile || !currentJobId) {
      log("Upload a PDF first.", true);
      return;
    }
    translateBtn.disabled = true;
    downloadBtn.classList.add("hidden");
    subscribe(currentJobId);
    const res = await fetch(`/api/jobs/${currentJobId}/translate`, { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      translateBtn.disabled = false;
      throw new Error(err.detail || "Could not start translation");
    }
    updateControlButtons("translating");
    log("Translation started.");
  }

  async function pauseTranslation() {
    if (!currentJobId) return;
    pauseBtn.disabled = true;
    const res = await fetch(`/api/jobs/${currentJobId}/pause`, { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      pauseBtn.disabled = false;
      throw new Error(err.detail || "Could not pause");
    }
    updateControlButtons("paused");
  }

  async function resumeTranslation() {
    if (!currentJobId) return;
    resumeBtn.disabled = true;
    const res = await fetch(`/api/jobs/${currentJobId}/resume`, { method: "POST" });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      resumeBtn.disabled = false;
      throw new Error(err.detail || "Could not resume");
    }
    updateControlButtons("translating");
  }

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") fileInput.click();
  });

  ["dragenter", "dragover"].forEach((name) => {
    dropzone.addEventListener(name, (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    dropzone.addEventListener(name, (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
    });
  });
  dropzone.addEventListener("drop", async (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (!file) return;
    try {
      currentJobId = null;
      await uploadFile(file);
    } catch (err) {
      log(String(err.message || err), true);
    }
  });

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files?.[0];
    if (!file) return;
    try {
      currentJobId = null;
      await uploadFile(file);
    } catch (err) {
      log(String(err.message || err), true);
    }
  });

  translateBtn.addEventListener("click", async () => {
    try {
      await startTranslation();
    } catch (err) {
      log(String(err.message || err), true);
    }
  });

  pauseBtn.addEventListener("click", async () => {
    try {
      await pauseTranslation();
    } catch (err) {
      log(String(err.message || err), true);
      updateControlButtons(currentStatus);
    }
  });

  resumeBtn.addEventListener("click", async () => {
    try {
      await resumeTranslation();
    } catch (err) {
      log(String(err.message || err), true);
      updateControlButtons(currentStatus);
    }
  });

  downloadBtn.addEventListener("click", async (e) => {
    e.preventDefault();
    const jobId = downloadBtn.dataset.jobId || currentJobId;
    const url = jobId
      ? `/api/jobs/${jobId}/download`
      : "/api/outputs/latest";
    try {
      const res = await fetch(url);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        // Fallback: newest file in output/
        if (jobId) {
          log("Job download failed; trying latest file in output/...", true);
          const latest = await fetch("/api/outputs/latest");
          if (latest.ok) {
            await saveBlobResponse(latest);
            return;
          }
        }
        throw new Error(err.detail || `Download failed (${res.status})`);
      }
      await saveBlobResponse(res);
      log("Download started.");
    } catch (err) {
      log(String(err.message || err), true);
      log("You can also open the project output/ folder and copy the PDF.", true);
    }
  });

  async function saveBlobResponse(res) {
    const blob = await res.blob();
    const disposition = res.headers.get("Content-Disposition") || "";
    const match = /filename=\"?([^\";]+)\"?/i.exec(disposition);
    const name = match ? match[1] : "translated.pdf";
    const objectUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(objectUrl);
  }

  clearLogBtn.addEventListener("click", () => {
    consoleEl.innerHTML = "";
  });

  log("Ready. Drop a PDF to begin.");
})();
