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

  const METHOD_LABELS = { graph: "Memory graph", baseline: "OmniQuery baseline" };

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderPanel(target, panel) {
    target.innerHTML = "";
    target.append(el("h3", "", METHOD_LABELS[panel.method] || panel.method));
    if (panel.error) target.append(el("p", "ask-error", panel.error));
    const answer = el("div", "ask-answer");
    const photos = panel.photos || [];
    const knowledge = panel.knowledge || [];
    if (panel.answer) {
      answer.replaceChildren(renderAnswer(panel.answer, {
        photoIds: photos.map((p) => p.photo_id),
        knowledgeCount: knowledge.length,
      }));
    } else if (!panel.error) {
      answer.textContent = "（无回答）";
    }
    target.append(answer);
    const cited = new Set(panel.cited_photo_ids || []);
    const grid = el("div", "grid");
    for (const p of photos) {
      const fig = el("figure", [p.expanded ? "expanded" : "", cited.has(p.photo_id) ? "cited" : ""].join(" ").trim());
      fig.setAttribute("data-ref", `P${p.photo_id}`);
      const img = document.createElement("img");
      img.src = p.url;
      img.alt = `P${p.photo_id}`;
      img.loading = "lazy";
      const label = p.expanded
        ? `P${p.photo_id} 图谱扩展 ${(p.via || []).map((v) => `${v.edge}←P${v.from_photo_id}`).join(", ")}`
        : `P${p.photo_id} ${Object.keys(p.matched_domains || {}).join(",")}`;
      fig.append(img, el("figcaption", "", label));
      grid.append(fig);
    }
    target.append(grid);
    const citedKnowledge = new Set(panel.cited_knowledge_ids || []);
    const details = el("details", "ask-knowledge");
    details.append(el("summary", "", `知识 ${knowledge.length} 条`));
    const list = el("ol");
    knowledge.forEach((k, index) => {
      const li = el("li", citedKnowledge.has(k.id) ? "cited" : "", `[${k.knowledge_type}] ${k.title}：${k.summary} (${k.score})`);
      li.setAttribute("data-ref", `K${index + 1}`);
      list.append(li);
    });
    details.append(list);
    const t = panel.timings || {};
    target.append(details, el("p", "ask-meta", `检索 ${t.retrieve_ms ?? "-"} ms · 回答 ${t.answer_ms ?? "-"} ms`));
  }

  function citeEl(event) {
    const node = event.target;
    if (!node || !node.closest) return null;
    return node.closest(".cite");
  }

  function setCiteHighlight(panel, ref, on) {
    if (!ref) return;
    for (const node of panel.querySelectorAll(`[data-ref="${CSS.escape(ref)}"]`)) {
      if (!node.classList.contains("cite")) node.classList.toggle("highlight", on);
    }
  }

  function bindAskCitations(panel) {
    panel.addEventListener("mouseover", (event) => {
      const cite = citeEl(event);
      if (!cite || !panel.contains(cite)) return;
      setCiteHighlight(panel, cite.dataset.ref, true);
    });
    panel.addEventListener("mouseout", (event) => {
      const cite = citeEl(event);
      if (!cite || !panel.contains(cite)) return;
      if (event.relatedTarget && cite.contains(event.relatedTarget)) return;
      setCiteHighlight(panel, cite.dataset.ref, false);
    });
    panel.addEventListener("click", (event) => {
      const cite = citeEl(event);
      if (!cite || !panel.contains(cite)) return;
      const ref = cite.dataset.ref;
      if (!ref) return;
      if (ref.startsWith("K")) {
        const details = panel.querySelector("details.ask-knowledge");
        if (details) details.open = true;
      }
      const target = panel.querySelector(`[data-ref="${CSS.escape(ref)}"]:not(.cite)`);
      if (target) target.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }

  bindAskCitations($("askLeft"));
  bindAskCitations($("askRight"));

  $("askForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const runId = activeRunId();
    const question = $("askInput").value.trim();
    if (!runId || !question) return;
    $("askSend").disabled = true;
    $("askLeft").textContent = "检索中…";
    $("askRight").textContent = "检索中…";
    try {
      const data = await api(`/api/runs/${runId}/ask`, { method: "POST", body: JSON.stringify({ question }) });
      setOut($("askPlan"), data.plan);
      for (const panel of data.panels) {
        renderPanel(panel.slot === "left" ? $("askLeft") : $("askRight"), panel);
      }
    } catch (err) {
      $("askLeft").textContent = String(err);
      $("askRight").textContent = "";
    } finally {
      $("askSend").disabled = false;
    }
  });

  loadConfig()
    .then(() => refreshRuns())
    .catch((err) => setOut($("datasetOut"), String(err)));
})();
