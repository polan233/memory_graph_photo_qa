const METHOD_LABELS = { graph: "Memory graph", baseline: "OmniQuery baseline" };
const SLOT_AB = { left: "A", right: "B" };
const PREF_LABEL = { left: "A 更好", right: "B 更好", tie: "差不多" };

let events = [];
let index = 0;
let runId = null;

function $(id) {
  return document.getElementById(id);
}

function sessionIdFromPath() {
  const m = location.pathname.match(/\/study\/replay\/([^/]+)\/?$/);
  return m ? decodeURIComponent(m[1]) : null;
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatTs(ts) {
  if (!ts) return "—";
  const d = new Date(ts);
  const t = d.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  return t;
}

function turnAt(events, idx) {
  let turn = null;
  for (let i = 0; i <= idx; i++) {
    if (events[i].turn != null) turn = events[i].turn;
  }
  return turn;
}

function questionForTurn(events, idx, turn) {
  for (let i = 0; i <= idx; i++) {
    const e = events[i];
    if (e.type === "question_submitted" && e.turn === turn) return e.question;
  }
  return null;
}

function answerShownAt(events, idx, turn) {
  for (let i = 0; i <= idx; i++) {
    const e = events[i];
    if (e.type === "answer_shown" && e.turn === turn) return e;
  }
  return null;
}

function draftAt(events, idx, turn) {
  const draft = {
    left: { upa: null, upc: null },
    right: { upa: null, upc: null },
    preference: null,
    comment: "",
  };
  for (let i = 0; i <= idx; i++) {
    const e = events[i];
    if (e.type !== "rating_changed" || e.turn !== turn) continue;
    const { field, slot, value } = e;
    if (field === "upa" || field === "upc") draft[slot][field] = value;
    else draft[field] = value;
  }
  return draft;
}

function turnOutcomeAt(events, idx, turn) {
  for (let i = 0; i <= idx; i++) {
    const e = events[i];
    if (e.turn !== turn) continue;
    if (e.type === "turn_submitted" || e.type === "turn_skipped") return e;
  }
  return null;
}

function sessionCreated(events) {
  return events.find((e) => e.type === "session_created") || null;
}

function photoUrl(photoId) {
  if (!runId) return "";
  return `/media/${encodeURIComponent(runId)}/photo/${photoId}`;
}

function renderMethodPanel(target, method, slot, panel, highlight) {
  target.replaceChildren();
  const ab = SLOT_AB[slot] || slot;
  target.append(el("h3", "", `${METHOD_LABELS[method] || method}（参与者看到的 ${ab}）`));
  if (panel.error) target.append(el("p", "ask-error", panel.error));
  const answer = el("div", "ask-answer");
  const photos = panel.photos || [];
  const knowledge = panel.knowledge || [];
  if (panel.answer) {
    answer.replaceChildren(
      renderAnswer(panel.answer, {
        photoIds: photos.map((p) => p.photo_id),
        knowledgeCount: knowledge.length,
      }),
    );
  } else if (!panel.error) {
    answer.textContent = "（无回答）";
  }
  target.append(answer);
  const cited = new Set(panel.cited_photo_ids || []);
  const grid = el("div", "grid");
  for (const p of photos) {
    const classes = [p.expanded ? "expanded" : "", cited.has(p.photo_id) ? "cited" : ""].filter(Boolean).join(" ");
    const fig = el("figure", classes);
    fig.dataset.ref = `P${p.photo_id}`;
    const img = document.createElement("img");
    img.src = p.url || photoUrl(p.photo_id);
    img.alt = `P${p.photo_id}`;
    img.loading = "lazy";
    const via = (p.via || []).map((v) => `${v.edge}←P${v.from_photo_id}`).join(", ");
    const domains = Object.keys(p.matched_domains || {}).join(",");
    const label = p.expanded
      ? `P${p.photo_id} 图谱扩展 ${via}`
      : `P${p.photo_id}${domains ? ` ${domains}` : ""}`;
    fig.append(img, el("figcaption", "", label));
    if (highlight?.ref === `P${p.photo_id}` && highlight.slot === slot) fig.classList.add("ui-highlight");
    grid.append(fig);
  }
  target.append(grid);
  const citedKnowledge = new Set(panel.cited_knowledge_ids || []);
  const details = el("details", "ask-knowledge");
  details.append(el("summary", "", `知识 ${knowledge.length} 条`));
  const list = el("ol");
  knowledge.forEach((k, i) => {
    const li = el(
      "li",
      citedKnowledge.has(k.id) ? "cited" : "",
      `[${k.knowledge_type}] ${k.title}：${k.summary} (${k.score})`,
    );
    li.dataset.ref = `K${i + 1}`;
    if (highlight?.ref === `K${i + 1}` && highlight.slot === slot) li.classList.add("ui-highlight");
    list.append(li);
  });
  details.append(list);
  target.append(details);
  const debug = el("details", "");
  debug.append(el("summary", "", "prompt / raw_reply"));
  debug.append(el("pre", "", panel.prompt || "（无）"));
  debug.append(el("pre", "", panel.raw_reply || "（无）"));
  target.append(debug);
  bindCitations(target);
  if (highlight?.action === "click_citation" && highlight.ref && highlight.slot === slot) {
    for (const node of target.querySelectorAll(`.cite[data-ref="${CSS.escape(highlight.ref)}"]`)) {
      node.classList.add("ui-highlight");
    }
  }
}

function bindCitations(panel) {
  panel.addEventListener("mouseover", (event) => {
    const cite = event.target.closest?.(".cite");
    if (!cite || !panel.contains(cite)) return;
    setHighlight(panel, cite.dataset.ref, true);
  });
  panel.addEventListener("mouseout", (event) => {
    const cite = event.target.closest?.(".cite");
    if (!cite || !panel.contains(cite)) return;
    if (event.relatedTarget && cite.contains(event.relatedTarget)) return;
    setHighlight(panel, cite.dataset.ref, false);
  });
}

function setHighlight(panel, ref, on) {
  if (!ref) return;
  for (const node of panel.querySelectorAll(`[data-ref="${CSS.escape(ref)}"]:not(.cite)`)) {
    node.classList.toggle("highlight", on);
  }
}

function slotsLine(slots) {
  if (!slots) return "";
  const left = slots.left || "—";
  const right = slots.right || "—";
  return `左 = ${left}，右 = ${right}`;
}

function ratingTable(draft, highlightField, highlightSlot) {
  const table = el("table");
  const head = document.createElement("tr");
  head.append(el("th", "", ""), el("th", "", "UPA"), el("th", "", "UPC"));
  table.append(head);
  for (const slot of ["left", "right"]) {
    const row = document.createElement("tr");
    const slotHdr = el("th", "", `侧 ${SLOT_AB[slot]}（${slot}）`);
    if (highlightField && (highlightField === "upa" || highlightField === "upc") && highlightSlot === slot) {
      slotHdr.classList.add("highlight");
    }
    row.append(slotHdr);
    for (const field of ["upa", "upc"]) {
      const td = el("td", "", draft[slot][field] != null ? String(draft[slot][field]) : "—");
      if (highlightField === field && highlightSlot === slot) td.classList.add("highlight");
      row.append(td);
    }
    table.append(row);
  }
  return table;
}

function renderDetail() {
  const root = $("detailRoot");
  root.replaceChildren();
  if (!events.length) {
    root.append(el("p", "", "暂无事件。请从控制台打开回放，或拖入 .jsonl 文件。"));
    return;
  }
  const created = sessionCreated(events);
  if (created) {
    runId = created.run_id;
    const meta = el("div", "replay-meta");
    meta.append(el("h2", "", "Session"));
    const dl = document.createElement("dl");
    const rows = [
      ["参与者", created.participant_id],
      ["Session", created.session_id],
      ["Run", created.run_id],
      ["Seed", String(created.seed)],
    ];
    for (const [k, v] of rows) {
      dl.append(el("dt", "", k), el("dd", "", v));
    }
    meta.append(dl);
    const env = el("details", "");
    env.append(el("summary", "", "环境快照"));
    env.append(el("pre", "", JSON.stringify(created.environment, null, 2)));
    meta.append(env);
    root.append(meta);
  }
  const event = events[index];
  const turn = turnAt(events, index);
  if (turn != null) {
    const section = el("section", "replay-turn");
    section.append(el("h2", "", `第 ${turn} 题`));
    const q = questionForTurn(events, index, turn);
    if (q) section.append(el("p", "", q));
    const shown = answerShownAt(events, index, turn);
    if (shown) {
      section.append(el("p", "replay-slots", slotsLine(shown.slots)));
      const panels = el("div", "ask-panels");
      const slots = shown.slots || {};
      const methods = shown.methods || {};
      let uiHighlight = null;
      if (event.type === "ui") {
        uiHighlight = {
          action: event.action,
          slot: event.slot,
          ref: event.ref,
        };
      }
      for (const slot of ["left", "right"]) {
        const method = slots[slot];
        const panel = methods[method];
        if (!panel) continue;
        const wrap = el("div", "ask-panel replay-panel");
        wrap.dataset.slot = slot;
        renderMethodPanel(wrap, method, slot, panel, uiHighlight);
        panels.append(wrap);
      }
      const plan = el("details", "");
      plan.append(el("summary", "", "plan / plan_call"));
      plan.append(el("pre", "", JSON.stringify(shown.plan, null, 2)));
      plan.append(el("pre", "", JSON.stringify(shown.plan_call, null, 2)));
      section.append(panels, plan);
    }
    const ratings = el("section", "replay-ratings");
    ratings.append(el("h3", "", "打分（截至当前事件）"));
    const draft = draftAt(events, index, turn);
    let hField = null;
    let hSlot = null;
    if (event.type === "rating_changed" && event.turn === turn) {
      hField = event.field;
      hSlot = event.slot;
    }
    ratings.append(ratingTable(draft, hField, hSlot));
    const pref = el("p", "", `偏好：${draft.preference ? PREF_LABEL[draft.preference] || draft.preference : "—"}`);
    if (event.type === "rating_changed" && event.field === "preference" && event.turn === turn) {
      pref.classList.add("highlight");
    }
    ratings.append(pref);
    if (draft.comment) ratings.append(el("p", "", `备注：${draft.comment}`));
    const outcome = turnOutcomeAt(events, index, turn);
    if (outcome) {
      const tag = outcome.type === "turn_submitted" ? "已提交" : `已跳过（${outcome.reason}）`;
      ratings.append(el("p", "replay-outcome", `本题结果：${tag}`));
      if (outcome.type === "turn_submitted" && outcome.ratings) {
        ratings.append(el("pre", "", JSON.stringify(outcome.ratings, null, 2)));
      }
      if (outcome.note) ratings.append(el("p", "", `跳过说明：${outcome.note}`));
    }
    root.append(section, ratings);
  }
  const jsonBlock = el("section", "replay-event-json");
  jsonBlock.append(el("h3", "", `事件 #${event.seq} · ${event.type}`));
  jsonBlock.append(el("pre", "", JSON.stringify(event, null, 2)));
  root.append(jsonBlock);
}

function renderTimeline() {
  const list = $("timeline");
  list.replaceChildren();
  events.forEach((e, i) => {
    const li = el("li", i === index ? "active" : "");
    const turn = e.turn != null ? ` T${e.turn}` : "";
    li.textContent = `#${e.seq}  ${formatTs(e.ts)}  ${e.type}${turn}`;
    li.addEventListener("click", () => {
      index = i;
      sync();
    });
    list.append(li);
  });
  const active = list.querySelector("li.active");
  if (active) active.scrollIntoView({ block: "nearest" });
}

function sync() {
  $("posLabel").textContent = events.length
    ? `事件 ${index + 1} / ${events.length}（← → 切换）`
    : "—";
  $("btnPrev").disabled = index <= 0;
  $("btnNext").disabled = !events.length || index >= events.length - 1;
  renderTimeline();
  renderDetail();
}

function setEvents(parsed) {
  events = parsed;
  index = 0;
  const created = sessionCreated(events);
  runId = created?.run_id ?? null;
  sync();
}

async function loadFromApi(sid) {
  const res = await fetch(`/api/study/sessions/${encodeURIComponent(sid)}/events`);
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || res.statusText);
  const data = await res.json();
  setEvents(data.events || []);
}

function parseJsonl(text) {
  const lines = text.split(/\r?\n/).filter((line) => line.trim());
  return lines.map((line) => JSON.parse(line));
}

function loadFile(file) {
  const reader = new FileReader();
  reader.onload = () => {
    setEvents(parseJsonl(String(reader.result)));
  };
  reader.readAsText(file, "utf-8");
}

function bindDrop() {
  const stop = (e) => {
    e.preventDefault();
    e.stopPropagation();
  };
  document.addEventListener("dragenter", stop);
  document.addEventListener("dragover", stop);
  document.addEventListener("drop", (e) => {
    stop(e);
    const file = e.dataTransfer?.files?.[0];
    if (file) loadFile(file);
  });
}

$("btnPrev").addEventListener("click", () => {
  if (index > 0) {
    index -= 1;
    sync();
  }
});

$("btnNext").addEventListener("click", () => {
  if (index < events.length - 1) {
    index += 1;
    sync();
  }
});

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select")) return;
  if (e.key === "ArrowLeft") $("btnPrev").click();
  if (e.key === "ArrowRight") $("btnNext").click();
});

$("btnPickFile").addEventListener("click", () => $("fileInput").click());
$("fileInput").addEventListener("change", () => {
  const file = $("fileInput").files?.[0];
  if (file) loadFile(file);
});

bindDrop();

const sid = sessionIdFromPath();
if (sid) {
  loadFromApi(sid).catch((err) => {
    $("detailRoot").append(el("p", "study-error", String(err.message || err)));
  });
} else {
  sync();
}
