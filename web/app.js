(() => {
  const $ = (id) => document.getElementById(id);
  let currentRunId = null;
  let progressTimer = null;

  function setOut(el, data) {
    el.textContent = typeof data === "string" ? data : JSON.stringify(data, null, 2);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let body;
    try {
      body = text ? JSON.parse(text) : null;
    } catch {
      body = { raw: text };
    }
    if (!res.ok) {
      throw new Error(body?.error || res.statusText || String(res.status));
    }
    return body;
  }

  function activeRunId() {
    return $("runSelect").value || currentRunId;
  }

  async function refreshRuns(selectId) {
    const data = await api("/api/runs");
    const sel = $("runSelect");
    const prev = selectId || sel.value;
    sel.innerHTML = "";
    for (const r of data.runs || []) {
      const opt = document.createElement("option");
      opt.value = r.run_id;
      opt.textContent = `${r.run_id.slice(0, 8)}… (${r.photo_count}) [${r.status}]`;
      sel.appendChild(opt);
    }
    if (prev && [...sel.options].some((o) => o.value === prev)) {
      sel.value = prev;
    }
    currentRunId = sel.value || null;
    $("runStatus").textContent = currentRunId ? `run=${currentRunId}` : "no run";
  }

  async function loadConfig() {
    const cfg = await api("/api/config");
    $("photoDir").value = cfg.default_photo_dir || "";
  }

  async function refreshProgress() {
    const runId = activeRunId();
    if (!runId) return;
    const p = await api(`/api/runs/${runId}/progress`);
    setOut($("progressOut"), p);
    $("progressFill").style.width = `${Math.max(0, Math.min(100, p.percent || 0))}%`;
    if (p.phase === "done" || p.error) {
      if (progressTimer) {
        clearInterval(progressTimer);
        progressTimer = null;
      }
      await refreshRuns(runId);
    }
  }

  document.querySelectorAll(".tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tabs button").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  $("runSelect").addEventListener("change", () => {
    currentRunId = $("runSelect").value;
    $("runStatus").textContent = `run=${currentRunId}`;
  });

  $("btnCreateRun").addEventListener("click", async () => {
    try {
      const body = {
        photo_dir: $("photoDir").value,
        limit: Number($("limit").value) || undefined,
        seed: Number($("seed").value),
      };
      const created = await api("/api/runs", { method: "POST", body: JSON.stringify(body) });
      setOut($("datasetOut"), created);
      await refreshRuns(created.run_id);
    } catch (err) {
      setOut($("datasetOut"), String(err));
    }
  });

  $("btnRunAll").addEventListener("click", async () => {
    const runId = activeRunId();
    if (!runId) {
      setOut($("progressOut"), "Select a run first");
      return;
    }
    try {
      const started = await api(`/api/runs/${runId}/pipeline`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setOut($("progressOut"), started);
      if (progressTimer) clearInterval(progressTimer);
      progressTimer = setInterval(refreshProgress, 800);
      await refreshProgress();
    } catch (err) {
      setOut($("progressOut"), String(err));
    }
  });

  $("btnRefreshProgress").addEventListener("click", () => refreshProgress().catch(console.error));

  $("btnLoadIntermediate").addEventListener("click", async () => {
    const runId = activeRunId();
    const photoId = Number($("photoId").value);
    if (!runId) return;
    try {
      const data = await api(`/api/runs/${runId}/photos/${photoId}/intermediate`);
      setOut($("intermediateOut"), data);
      const img = $("intermediateImg");
      img.hidden = false;
      img.src = `/media/${runId}/photo/${photoId}?t=${Date.now()}`;
    } catch (err) {
      setOut($("intermediateOut"), String(err));
    }
  });

  $("btnGraphStats").addEventListener("click", async () => {
    const runId = activeRunId();
    if (!runId) return;
    try {
      setOut($("graphOut"), await api(`/api/runs/${runId}/graph/stats`));
    } catch (err) {
      setOut($("graphOut"), String(err));
    }
  });

  $("btnGraphExpand").addEventListener("click", async () => {
    const runId = activeRunId();
    if (!runId) return;
    const params = new URLSearchParams({
      seed_photo_id: $("seedPhotoId").value,
      edge_types: $("edgeTypes").value,
    });
    try {
      setOut($("graphOut"), await api(`/api/runs/${runId}/graph/expand?${params}`));
    } catch (err) {
      setOut($("graphOut"), String(err));
    }
  });

  $("btnLoadKnowledge").addEventListener("click", async () => {
    const runId = activeRunId();
    if (!runId) return;
    const params = new URLSearchParams();
    if ($("knowledgeType").value) params.set("knowledge_type", $("knowledgeType").value);
    if ($("knowledgeSource").value) params.set("source", $("knowledgeSource").value);
    const q = params.toString() ? `?${params}` : "";
    try {
      setOut($("knowledgeOut"), await api(`/api/runs/${runId}/knowledge${q}`));
    } catch (err) {
      setOut($("knowledgeOut"), String(err));
    }
  });

  $("btnRetrieve").addEventListener("click", async () => {
    const runId = activeRunId();
    if (!runId) return;
    try {
      const data = await api(`/api/runs/${runId}/retrieve`, {
        method: "POST",
        body: JSON.stringify({ nl_description: $("nlQuery").value }),
      });
      setOut($("retrieveOut"), data);
      const grid = $("retrieveGrid");
      grid.innerHTML = "";
      for (const hit of data.results || []) {
        const fig = document.createElement("figure");
        const img = document.createElement("img");
        img.src = `/media/${runId}/photo/${hit.photo_id}`;
        img.alt = String(hit.photo_id);
        const cap = document.createElement("figcaption");
        cap.textContent = `#${hit.photo_id} ${Object.keys(hit.matched_domains || {}).join(",")}`;
        fig.append(img, cap);
        grid.appendChild(fig);
      }
    } catch (err) {
      setOut($("retrieveOut"), String(err));
    }
  });

  loadConfig()
    .then(() => refreshRuns())
    .catch((err) => setOut($("datasetOut"), String(err)));
})();
