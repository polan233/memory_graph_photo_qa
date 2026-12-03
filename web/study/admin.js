const STATUS_LABEL = { created: "已创建", started: "进行中", ended: "已结束" };
const PHASE_LABEL = { practice: "练习", prompt: "情境提示", free: "自由提问" };
const KNOWLEDGE_STEP = { intro: "未开始", naming: "人物命名", rating: "打分中", done: "已结束" };

function $(id) {
  return document.getElementById(id);
}

function runShort(runId) {
  return runId ? String(runId).slice(0, 8) : "—";
}

function formatCreated(ts) {
  if (!ts) return "—";
  try {
    const d = new Date(ts);
    return d.toLocaleString("zh-CN", { hour12: false });
  } catch {
    return ts;
  }
}

async function api(path, options) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function loadRuns() {
  const { runs } = await api("/api/study/runs");
  const ready = runs.filter((r) => r.ready);
  for (const select of document.querySelectorAll("select.js-run")) {
    select.replaceChildren();
    if (!ready.length) {
      select.append(Object.assign(document.createElement("option"), { value: "", textContent: "（无就绪 run）" }));
      continue;
    }
    for (const run of ready) {
      select.append(
        Object.assign(document.createElement("option"), {
          value: run.run_id,
          textContent: `${runShort(run.run_id)} · ${run.photo_count} 张`,
        }),
      );
    }
  }
}

function actionLink(href, text, blank) {
  const a = document.createElement("a");
  a.href = href;
  a.textContent = text;
  a.className = "study-secondary";
  if (blank) a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function actionButton(text, onClick) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.textContent = text;
  btn.className = "study-secondary";
  btn.addEventListener("click", onClick);
  return btn;
}

async function endSession(sessionId) {
  if (!confirm(`结束 session「${sessionId}」？`)) return;
  await api(`/api/study/sessions/${encodeURIComponent(sessionId)}/end`, { method: "POST" });
  await loadSessions();
}

function renderSessions(rows) {
  const body = $("sessionBody");
  body.replaceChildren();
  for (const row of rows) {
    const tr = document.createElement("tr");
    const statusCls = `status-${row.status}`;
    const cells = [
      row.participant_id,
      row.session_id,
      runShort(row.run_id),
      null,
      PHASE_LABEL[row.phase] || "—",
      String(row.completed ?? 0),
      String(row.skipped ?? 0),
      formatCreated(row.created_at),
      row.note || "",
    ];
    for (let i = 0; i < cells.length; i++) {
      const td = document.createElement("td");
      if (i === 3) {
        td.className = statusCls;
        td.textContent = STATUS_LABEL[row.status] || row.status;
      } else {
        td.textContent = cells[i];
      }
      tr.append(td);
    }
    const actions = document.createElement("td");
    actions.className = "actions";
    const wrap = document.createElement("div");
    wrap.className = "actions";
    wrap.append(
      actionLink(`/study/s/${encodeURIComponent(row.session_id)}`, "参与者页", true),
      actionLink(`/study/replay/${encodeURIComponent(row.session_id)}`, "回放", false),
    );
    if (row.status !== "ended") {
      wrap.append(actionButton("结束", () => endSession(row.session_id).catch(showTableError)));
    }
    wrap.append(
      actionLink(`/api/study/sessions/${encodeURIComponent(row.session_id)}/log.jsonl`, "log.jsonl", false),
      actionLink(`/api/study/sessions/${encodeURIComponent(row.session_id)}/ratings.csv`, "ratings.csv", false),
    );
    actions.append(wrap);
    tr.append(actions);
    body.append(tr);
  }
}

function showTableError(err) {
  alert(String(err.message || err));
}

async function loadSessions() {
  const { sessions } = await api("/api/study/sessions");
  renderSessions(sessions);
}

function renderKnowledge(rows) {
  const body = $("knowledgeBody");
  body.replaceChildren();
  for (const row of rows) {
    const tr = document.createElement("tr");
    const cells = [
      row.participant_id,
      row.session_id,
      runShort(row.run_id),
      KNOWLEDGE_STEP[row.step] || row.step,
      `${row.rated ?? 0}/${row.total ?? 0}`,
      formatCreated(row.created_at),
    ];
    for (const value of cells) {
      const td = document.createElement("td");
      td.textContent = value;
      tr.append(td);
    }
    const actions = document.createElement("td");
    const wrap = document.createElement("div");
    wrap.className = "actions";
    wrap.append(actionLink(`/study/k/${encodeURIComponent(row.session_id)}`, "打开", true));
    if (row.status !== "ended") {
      wrap.append(actionButton("结束", () => endKnowledge(row.session_id).catch(showTableError)));
    }
    wrap.append(
      actionLink(`/api/study/knowledge/sessions/${encodeURIComponent(row.session_id)}/log.jsonl`, "log.jsonl", false),
      actionLink(`/api/study/knowledge/sessions/${encodeURIComponent(row.session_id)}/ratings.csv`, "ratings.csv", false),
    );
    actions.append(wrap);
    tr.append(actions);
    body.append(tr);
  }
}

async function endKnowledge(sessionId) {
  if (!confirm(`结束知识打分「${sessionId}」？`)) return;
  await api(`/api/study/knowledge/sessions/${encodeURIComponent(sessionId)}/end`, { method: "POST" });
  await loadKnowledge();
}

async function loadKnowledge() {
  const { sessions } = await api("/api/study/knowledge/sessions");
  renderKnowledge(sessions);
}

async function refreshAll() {
  $("createError").hidden = true;
  $("knowledgeError").hidden = true;
  await Promise.all([loadRuns(), loadSessions(), loadKnowledge()]);
}

$("createForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const errEl = $("createError");
  errEl.hidden = true;
  const run_id = $("runSelect").value;
  const participant_id = $("participantId").value.trim();
  const note = $("sessionNote").value;
  const phase = $("sessionPhase").value;
  if (!run_id) {
    errEl.textContent = "请选择就绪的 run";
    errEl.hidden = false;
    return;
  }
  if (!phase) {
    errEl.textContent = "请选择阶段";
    errEl.hidden = false;
    return;
  }
  try {
    const res = await fetch("/api/study/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id, participant_id, note, phase }),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = data.error || "创建失败";
      errEl.hidden = false;
      return;
    }
    $("participantId").value = "";
    $("sessionNote").value = "";
    $("sessionPhase").value = "";
    await loadSessions();
  } catch (err) {
    errEl.textContent = String(err);
    errEl.hidden = false;
  }
});

$("knowledgeForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const errEl = $("knowledgeError");
  errEl.hidden = true;
  const run_id = $("knowledgeRun").value;
  const participant_id = $("knowledgeParticipant").value.trim();
  if (!run_id) {
    errEl.textContent = "请选择就绪的 run";
    errEl.hidden = false;
    return;
  }
  try {
    const open = await api(
      `/api/study/knowledge/open-qa?run_id=${encodeURIComponent(run_id)}&participant_id=${encodeURIComponent(participant_id)}`,
    );
    const pending = open.open_qa_session_ids || [];
    if (pending.length) {
      const ok = confirm(
        `该参与者还有未结束的问答（${pending.join("、")}）。这次抽样只会排除这些问答里已经引用过的内容。仍要开始知识打分吗？`,
      );
      if (!ok) return;
    }
    const res = await fetch("/api/study/knowledge/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_id, participant_id, note: "" }),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = data.error || "创建失败";
      errEl.hidden = false;
      return;
    }
    $("knowledgeParticipant").value = "";
    await loadKnowledge();
  } catch (err) {
    errEl.textContent = String(err.message || err);
    errEl.hidden = false;
  }
});

$("btnRefresh").addEventListener("click", () => refreshAll().catch(showTableError));

refreshAll().catch(showTableError);
