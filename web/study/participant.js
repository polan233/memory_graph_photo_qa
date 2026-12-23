(() => {
  const SLOTS = ["A", "B"];
  const SCORES = ["upa", "upc"];
  const INDEPENDENT_QA_NOTE = "本页不支持多轮对话，每次问答相互独立。请在一个问题中写清时间、地点、人物等完整条件。";
  const SKIP_REASONS = [
    ["typo", "问题打错了"],
    ["unrelated", "与照片无关"],
    ["system_error", "系统出错"],
    ["other", "其他"],
  ];

  const PREFIX = (() => {
    const path = location.pathname;
    const idx = path.indexOf("/study/");
    return idx > 0 ? path.slice(0, idx) : "";
  })();
  const sid = location.pathname.split("/").filter(Boolean).pop();
  const base = `${PREFIX}/api/study/sessions/${encodeURIComponent(sid || "")}`;

  let rubric = null;
  let view = null;
  let epoch = 0;
  let shownTurn = null;
  let justEnded = false;
  let askingLocal = false;
  let submitting = false;
  let commentSent = "";
  let commentDebounce = 0;
  let waitTimer = 0;
  let pollTimer = 0;
  let waitStarted = 0;
  let lightbox = null;
  let photoPopover = null;
  const expanded = { A: false, B: false };
  const panels = { A: null, B: null };
  const dirty = new Set();
  let ratingChain = Promise.resolve();
  let uiChain = Promise.resolve();

  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (tag === "button") node.type = "button";
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function showError(text) {
    const banner = $("banner");
    banner.hidden = false;
    banner.textContent = text;
  }

  function clearError() {
    const banner = $("banner");
    banner.hidden = true;
    banner.textContent = "";
  }

  function stopTimers() {
    clearInterval(waitTimer);
    clearInterval(pollTimer);
    waitTimer = 0;
    pollTimer = 0;
  }

  async function send(path, body) {
    const opts = { headers: { Accept: "application/json" } };
    if (body !== undefined) {
      opts.method = "POST";
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, opts);
    } catch {
      showError("网络错误，请重试");
      return null;
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 502 && data.view) {
        applyView(data.view, { keepQuestion: true, keepError: true });
      }
      showError(data.error || `请求失败（${response.status}）`);
      return null;
    }
    return data;
  }

  function postUi(action, slot, ref) {
    const turn = view && view.current && view.current.turn;
    if (!turn || view.current.status !== "answered") return Promise.resolve(null);
    const run = uiChain.then(() => {
      if (!view.current || view.current.turn !== turn || view.current.status !== "answered") return null;
      return send(`${base}/ui`, { turn, action, slot, ref });
    });
    uiChain = run.then(() => null, () => null);
    return run;
  }

  function postRating(field, slot, value) {
    if (!view.current || view.current.status !== "answered") return;
    const key = `${field}:${slot || ""}`;
    const turn = view.current.turn;
    dirty.add(key);
    const run = ratingChain.then(async () => {
      if (!view.current || view.current.turn !== turn || view.current.status !== "answered") {
        dirty.delete(key);
        return;
      }
      const data = await send(`${base}/rating`, { turn, field, slot, value });
      dirty.delete(key);
      if (!data || !view.current || view.current.turn !== turn || view.status === "ended") return;
      applyView(data);
    });
    ratingChain = run.then(() => null, () => null);
  }

  function appendScales(parent) {
    for (const key of SCORES) {
      const scale = rubric[key];
      const section = el("section", "scale-block");
      section.append(el("h2", "", scale.title));
      const table = document.createElement("table");
      for (let n = 1; n <= 5; n += 1) {
        const tr = document.createElement("tr");
        tr.append(el("th", "", String(n)), el("td", "", scale.levels[String(n)]));
        table.append(tr);
      }
      section.append(table, el("p", "note", scale.note));
      parent.append(section);
    }
    const pref = el("section", "scale-block");
    pref.append(el("h2", "", rubric.preference.title));
    const list = document.createElement("ul");
    for (const key of ["A", "tie", "B"]) list.append(el("li", "", rubric.preference.options[key]));
    pref.append(list);
    parent.append(pref);
  }

  function renderIntro() {
    const screen = $("screen");
    screen.innerHTML = "";
    const wrap = el("article", "intro");
    wrap.append(
      el("h1", "", "照片问答"),
      el("p", "lead", rubric.intro),
      el("p", "note", INDEPENDENT_QA_NOTE),
    );
    appendScales(wrap);
    const start = el("button", "", "开始");
    start.addEventListener("click", async () => {
      start.disabled = true;
      const data = await send(`${base}/start`, {});
      if (data) applyView(data);
      else start.disabled = false;
    });
    wrap.append(start);
    screen.append(wrap);
  }

  function renderEnded(message, exportInfo) {
    const screen = $("screen");
    screen.innerHTML = "";
    screen.append(el("p", "thanks", message));
    if (exportInfo && exportInfo.download_url) {
      const link = el("a", "download-export", "下载参与者数据导出集（ZIP）");
      link.href = exportInfo.download_url;
      screen.append(link);
    }
  }

  function buildAskHints() {
    const hints = rubric && rubric.ask_hints;
    if (!hints) return null;
    const details = document.createElement("details");
    details.className = "ask-hints";
    details.open = true;
    const summary = document.createElement("summary");
    summary.textContent = hints.title;
    const list = document.createElement("ul");
    for (const item of hints.items) {
      const li = document.createElement("li");
      const strong = el("strong", "", `${item.label}：`);
      li.append(strong, document.createTextNode(item.text));
      list.append(li);
    }
    details.append(summary, list, el("p", "hint-footer", hints.footer));
    return details;
  }

  function ensureMain() {
    if ($("askForm")) return;
    const screen = $("screen");
    screen.innerHTML = "";
    const header = document.createElement("header");
    const done = el("p", "count", "");
    done.id = "done";
    const finish = el("button", "ghost", "结束实验");
    finish.id = "finishBtn";
    finish.addEventListener("click", onFinish);
    header.append(done, finish);
    const stage = el("div", "stage");
    stage.id = "stage";
    const form = el("form", "ask-bar");
    form.id = "askForm";
    const hints = buildAskHints();
    const row = el("div", "ask-row");
    const input = document.createElement("input");
    input.id = "askInput";
    input.type = "text";
    input.autocomplete = "off";
    input.placeholder = "问一个关于你照片的问题";
    const sendBtn = el("button", "", "发送");
    sendBtn.id = "askSend";
    sendBtn.type = "submit";
    row.append(input, sendBtn);
    if (hints) form.append(hints);
    form.append(el("p", "hint", INDEPENDENT_QA_NOTE), row);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (askingLocal || (view && view.current)) return;
      const question = input.value.trim();
      if (!question) {
        showError("问题不能为空");
        return;
      }
      ask(question);
    });
    screen.append(header, stage, form);
  }

  function resetAskBox(keepQuestion) {
    stopTimers();
    const stage = $("stage");
    if (stage) stage.innerHTML = "";
    const input = $("askInput");
    if (!input) return;
    input.disabled = false;
    $("askSend").disabled = false;
    if (!keepQuestion) input.value = "";
    input.focus();
  }

  function paintWait() {
    const node = $("waitMsg");
    if (!node) return;
    const seconds = Math.floor((Date.now() - waitStarted) / 1000);
    node.textContent = `正在检索并生成两份回答…（已等待 ${seconds} 秒）`;
  }

  function showWait(question) {
    closePhotoPopover();
    if ($("wait")) {
      const q = $("wait").querySelector(".question");
      if (q) q.textContent = question;
      return;
    }
    stopTimers();
    const stage = $("stage");
    stage.innerHTML = "";
    const box = el("div", "wait");
    box.id = "wait";
    const msg = el("p", "wait-msg", "");
    msg.id = "waitMsg";
    box.append(el("p", "question", question), msg);
    stage.append(box);
    waitStarted = Date.now();
    paintWait();
    waitTimer = setInterval(paintWait, 1000);
  }

  // 本页发出的提问等 POST 返回。轮询只用于刷新后仍在 asking 的恢复，避免慢的 GET 盖掉已返回的回答。
  function startPoll() {
    if (pollTimer) return;
    pollTimer = setInterval(pollView, 2000);
    pollView();
  }

  async function pollView() {
    const token = epoch;
    const data = await send(`${base}/view`);
    if (token !== epoch || !data) return;
    if (data.current && data.current.status === "asking") {
      clearError();
      return;
    }
    applyView(data);
  }

  function selected(name) {
    const input = document.querySelector(`#rating input[name="${name}"]:checked`);
    return input ? Number(input.value) : null;
  }

  function readRatings() {
    const ratings = {
      preference: null,
      comment: $("comment") ? $("comment").value : "",
    };
    for (const slot of SLOTS) {
      ratings[slot] = { upa: selected(`upa-${slot}`), upc: selected(`upc-${slot}`) };
    }
    for (const btn of document.querySelectorAll("#rating .choice")) {
      if (btn.getAttribute("aria-pressed") === "true") ratings.preference = btn.dataset.value;
    }
    return ratings;
  }

  function refreshSubmit() {
    const btn = $("submitBtn");
    if (!btn) return;
    const ratings = readRatings();
    const ready = SLOTS.every((slot) => ratings[slot].upa && ratings[slot].upc) && ratings.preference;
    btn.disabled = !ready;
    btn.title = ready ? "" : "请先完成两份回答的准确度、完整性和整体偏好";
  }

  function paintDraft(draft) {
    for (const slot of SLOTS) {
      for (const field of SCORES) {
        if (dirty.has(`${field}:${slot}`)) continue;
        const input = document.querySelector(`#rating input[name="${field}-${slot}"][value="${draft[slot][field]}"]`);
        if (input) input.checked = true;
      }
    }
    if (!dirty.has("preference:")) {
      for (const btn of document.querySelectorAll("#rating .choice")) {
        btn.setAttribute("aria-pressed", String(btn.dataset.value === draft.preference));
      }
    }
    const comment = $("comment");
    if (comment && !dirty.has("comment:") && document.activeElement !== comment && comment.value === commentSent) {
      comment.value = draft.comment || "";
      commentSent = comment.value;
    }
    refreshSubmit();
  }

  function scoreRow(field, slot, scale) {
    const row = el("div", "score-row");
    row.append(el("span", "score-name", scale.title));
    const group = el("div", "scale");
    for (let n = 1; n <= 5; n += 1) {
      const label = document.createElement("label");
      label.title = scale.levels[String(n)];
      const input = document.createElement("input");
      input.type = "radio";
      input.name = `${field}-${slot}`;
      input.value = String(n);
      input.addEventListener("change", () => {
        refreshSubmit();
        postRating(field, slot, n);
      });
      label.append(input, el("span", "", String(n)));
      group.append(label);
    }
    row.append(group);
    return row;
  }

  function renderFigure(slot, photo) {
    const ref = `P${photo.photo_id}`;
    const fig = el("figure", photo.cited ? "cited" : "");
    fig.dataset.ref = ref;
    const img = document.createElement("img");
    img.src = photo.thumb_url || (photo.url ? photo.url.replace("/photo/", "/thumb/") : photo.url);
    img.alt = ref;
    img.loading = "lazy";
    const cap = document.createElement("figcaption");
    cap.append(el("span", "pid", ref));
    if (photo.time) cap.append(el("span", "meta", photo.time));
    if (photo.location) cap.append(el("span", "meta", photo.location));
    fig.append(img, cap);
    fig.addEventListener("click", () => openPhoto(slot, photo));
    return fig;
  }

  function renderPhotos(article, slot) {
    const panel = panels[slot];
    const grid = article.querySelector(".grid");
    grid.innerHTML = "";
    const photos = expanded[slot] ? panel.photos : panel.photos.filter((p) => p.cited);
    for (const photo of photos) grid.append(renderFigure(slot, photo));
    const toggle = article.querySelector("[data-toggle]");
    const more = panel.photos.some((p) => !p.cited);
    toggle.hidden = !more;
    toggle.textContent = expanded[slot] ? "只看引用的照片" : "查看全部检索照片";
    toggle.setAttribute("aria-expanded", expanded[slot] ? "true" : "false");
  }

  function togglePhotos(slot) {
    expanded[slot] = !expanded[slot];
    const article = document.querySelector(`.ask-panel[data-slot="${slot}"]`);
    renderPhotos(article, slot);
    postUi(expanded[slot] ? "expand_photos" : "collapse_photos", slot, null);
  }

  function cancelPhotoPopoverClose() {
    if (!photoPopover) return;
    clearTimeout(photoPopover.closeTimer);
    photoPopover.closeTimer = 0;
  }

  function closePhotoPopover() {
    const current = photoPopover;
    const box = $("photoPopover");
    if (current) {
      clearTimeout(current.closeTimer);
      current.anchor.removeEventListener("mouseenter", current.onEnter);
      current.anchor.removeEventListener("mouseleave", current.onLeave);
      current.anchor.setAttribute("aria-expanded", "false");
      if (box.contains(document.activeElement)) current.anchor.focus();
    }
    photoPopover = null;
    box.hidden = true;
    box.innerHTML = "";
  }

  function schedulePhotoPopoverClose() {
    cancelPhotoPopoverClose();
    const current = photoPopover;
    if (!current) return;
    current.closeTimer = setTimeout(() => {
      if (photoPopover === current) closePhotoPopover();
    }, 140);
  }

  function positionPhotoPopover() {
    const current = photoPopover;
    if (!current) return;
    if (!current.anchor.isConnected) {
      closePhotoPopover();
      return;
    }
    const box = $("photoPopover");
    const anchor = current.anchor.getBoundingClientRect();
    const card = box.getBoundingClientRect();
    const margin = 12;
    const gap = 8;
    const left = Math.min(
      Math.max(anchor.left, margin),
      Math.max(margin, window.innerWidth - card.width - margin),
    );
    let top = anchor.bottom + gap;
    if (top + card.height > window.innerHeight - margin) top = anchor.top - card.height - gap;
    top = Math.min(
      Math.max(top, margin),
      Math.max(margin, window.innerHeight - card.height - margin),
    );
    box.style.left = `${Math.round(left)}px`;
    box.style.top = `${Math.round(top)}px`;
  }

  function openPhotoPopover(anchor, slot, photo) {
    closePhotoPopover();
    const ref = `P${photo.photo_id}`;
    const current = { anchor, slot, ref, closeTimer: 0, onEnter: null, onLeave: null };
    photoPopover = current;
    current.onEnter = cancelPhotoPopoverClose;
    current.onLeave = schedulePhotoPopoverClose;
    anchor.addEventListener("mouseenter", current.onEnter);
    anchor.addEventListener("mouseleave", current.onLeave);
    anchor.setAttribute("aria-expanded", "true");

    const box = $("photoPopover");
    box.innerHTML = "";
    const close = el("button", "photo-popover-close", "×");
    close.setAttribute("aria-label", "关闭照片预览");
    close.addEventListener("click", closePhotoPopover);
    const preview = el("button", "photo-popover-preview");
    preview.setAttribute("aria-label", `查看 ${ref} 大图`);
    const img = document.createElement("img");
    img.addEventListener("load", () => {
      if (photoPopover === current) positionPhotoPopover();
    });
    img.src = photo.thumb_url || (photo.url ? photo.url.replace("/photo/", "/thumb/") : photo.url);
    img.alt = `照片 ${ref}`;
    preview.append(img);
    preview.addEventListener("click", () => {
      closePhotoPopover();
      openPhoto(slot, photo);
    });
    const caption = el("div", "photo-popover-caption");
    caption.append(el("strong", "", ref));
    if (photo.time) caption.append(el("span", "", photo.time));
    if (photo.location) caption.append(el("span", "", photo.location));
    box.append(close, preview, caption);
    box.hidden = false;
    positionPhotoPopover();
  }

  function onCite(event, slot) {
    const cite = event.target.closest(".cite");
    if (!cite || !cite.dataset.ref || !cite.dataset.ref.startsWith("P")) return;
    const ref = cite.dataset.ref;
    const photo = panels[slot].photos.find((p) => `P${p.photo_id}` === ref);
    postUi("click_citation", slot, ref);
    if (photoPopover && photoPopover.anchor === cite) {
      closePhotoPopover();
      return;
    }
    if (photo) openPhotoPopover(cite, slot, photo);
    else closePhotoPopover();
  }

  function renderPanel(slot, panel) {
    panels[slot] = panel;
    const article = el("article", "ask-panel");
    article.dataset.slot = slot;
    article.append(el("h3", "", `回答 ${slot}`));
    const answer = el("div", "ask-answer");
    if (panel.failed) {
      answer.append(el("p", "ask-error", "回答生成失败"));
    } else {
      answer.append(window.renderAnswer(panel.answer, {
        photoIds: panel.photos.map((p) => p.photo_id),
        knowledgeCount: panel.knowledge_count,
      }));
      for (const cite of answer.querySelectorAll('.cite[data-ref^="P"]')) {
        cite.tabIndex = 0;
        cite.setAttribute("role", "button");
        cite.setAttribute("aria-label", `查看照片 ${cite.dataset.ref}`);
      }
    }
    article.append(answer, el("div", "grid"));
    const toggle = el("button", "ghost", "");
    toggle.dataset.toggle = slot;
    toggle.addEventListener("click", () => togglePhotos(slot));
    article.append(toggle);
    article.addEventListener("click", (event) => onCite(event, slot));
    article.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target.closest('.cite[data-ref^="P"]')) {
        event.preventDefault();
        onCite(event, slot);
      }
    });
    renderPhotos(article, slot);
    return article;
  }

  function openPhoto(slot, photo) {
    closePhotoPopover();
    const ref = `P${photo.photo_id}`;
    if (lightbox && lightbox.slot === slot && lightbox.ref === ref) return;
    const prev = lightbox;
    lightbox = { slot, ref };
    const box = $("lightbox");
    box.innerHTML = "";
    const fig = el("figure", "");
    const img = document.createElement("img");
    img.src = photo.url;
    img.alt = ref;
    const cap = document.createElement("figcaption");
    cap.append(el("strong", "", ref));
    if (photo.time) cap.append(el("span", "", photo.time));
    if (photo.location) cap.append(el("span", "", photo.location));
    cap.append(el("span", "meta", "点击空白处或按 Esc 关闭"));
    fig.append(img, cap);
    fig.addEventListener("click", (event) => event.stopPropagation());
    box.append(fig);
    box.hidden = false;
    box.setAttribute("aria-label", ref);
    if (prev) postUi("close_photo", prev.slot, prev.ref);
    postUi("open_photo", slot, ref);
  }

  function closeLightbox(log) {
    const current = lightbox;
    lightbox = null;
    const box = $("lightbox");
    box.hidden = true;
    box.innerHTML = "";
    if (log && current) return postUi("close_photo", current.slot, current.ref);
    return Promise.resolve(null);
  }

  function renderRating(current) {
    const box = el("section", "rating");
    box.id = "rating";
    const fields = document.createElement("fieldset");
    fields.id = "ratingFields";
    const grid = el("div", "rating-grid");
    for (const slot of SLOTS) {
      const card = el("div", "rating-card");
      card.append(el("h3", "", `回答 ${slot}`));
      for (const field of SCORES) card.append(scoreRow(field, slot, rubric[field]));
      grid.append(card);
    }
    const pref = el("div", "pref");
    pref.append(el("p", "pref-title", rubric.preference.title));
    const choices = el("div", "choices");
    choices.setAttribute("role", "group");
    choices.setAttribute("aria-label", rubric.preference.title);
    for (const key of ["A", "tie", "B"]) {
      const btn = el("button", "choice", rubric.preference.options[key]);
      btn.dataset.value = key;
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("click", () => {
        if (btn.getAttribute("aria-pressed") === "true") return;
        for (const other of choices.querySelectorAll(".choice")) other.setAttribute("aria-pressed", "false");
        btn.setAttribute("aria-pressed", "true");
        refreshSubmit();
        postRating("preference", null, key);
      });
      choices.append(btn);
    }
    pref.append(choices);
    const commentLabel = el("label", "comment-label", "备注");
    commentLabel.setAttribute("for", "comment");
    const comment = document.createElement("textarea");
    comment.id = "comment";
    comment.maxLength = 2000;
    comment.placeholder = "可选";
    comment.value = current.draft.comment || "";
    commentSent = comment.value;
    function saveComment() {
      if (submitting) return;
      const value = comment.value;
      if (value === commentSent) return;
      commentSent = value;
      postRating("comment", null, value);
    }
    comment.addEventListener("input", () => {
      clearTimeout(commentDebounce);
      commentDebounce = setTimeout(saveComment, 800);
    });
    comment.addEventListener("blur", () => {
      clearTimeout(commentDebounce);
      saveComment();
    });
    const actions = el("div", "actions");
    const submit = el("button", "", "提交并进入下一题");
    submit.id = "submitBtn";
    submit.disabled = true;
    submit.addEventListener("mousedown", () => { submitting = true; });
    submit.addEventListener("click", submitTurn);
    const skip = el("button", "ghost", "跳过此题");
    skip.addEventListener("click", () => {
      const panel = $("skipPanel");
      panel.hidden = false;
      panel.scrollIntoView({ block: "nearest" });
    });
    actions.append(submit, skip);
    const details = document.createElement("details");
    details.className = "rubric";
    const summary = document.createElement("summary");
    summary.textContent = "刻度说明";
    details.append(summary);
    appendScales(details);
    fields.append(grid, pref, commentLabel, comment, actions, details, skipPanel());
    box.append(fields);
    return box;
  }

  function skipPanel() {
    const form = el("form", "skip");
    form.id = "skipPanel";
    form.hidden = true;
    form.append(el("p", "", "跳过此题的原因"));
    for (const [value, label] of SKIP_REASONS) {
      const row = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "skip-reason";
      input.value = value;
      row.append(input, document.createTextNode(label));
      form.append(row);
    }
    const note = document.createElement("textarea");
    note.id = "skipNote";
    note.maxLength = 2000;
    note.placeholder = "补充说明（可选）";
    const confirmBtn = el("button", "", "确认");
    confirmBtn.type = "submit";
    const cancel = el("button", "ghost", "取消");
    cancel.addEventListener("click", () => { form.hidden = true; });
    form.append(note, confirmBtn, cancel);
    form.addEventListener("submit", confirmSkip);
    return form;
  }

  async function confirmSkip(event) {
    event.preventDefault();
    const reason = document.querySelector('#skipPanel input[name="skip-reason"]:checked');
    if (!reason) {
      showError("请选择跳过原因");
      return;
    }
    if (!view.current) return;
    const turn = view.current.turn;
    if (lightbox) await closeLightbox(true);
    const data = await send(`${base}/skip`, { turn, reason: reason.value, note: $("skipNote").value });
    if (data) applyView(data);
  }

  async function submitTurn() {
    const turn = view.current && view.current.turn;
    const fields = $("ratingFields");
    if (!turn || !fields) {
      submitting = false;
      return;
    }
    fields.disabled = true;
    if (lightbox) await closeLightbox(true);
    await ratingChain;
    if (!view.current || view.current.turn !== turn) {
      submitting = false;
      return;
    }
    const data = await send(`${base}/submit`, { turn, ratings: readRatings() });
    submitting = false;
    if (data) applyView(data);
    else if (fields.isConnected) fields.disabled = false;
  }

  async function onFinish() {
    if (!confirm("确定结束实验吗？结束后不能再提问。")) return;
    const finish = $("finishBtn");
    if (finish) finish.disabled = true;
    if (lightbox && view.current && view.current.status === "answered") await closeLightbox(true);
    else closeLightbox(false);
    const data = await send(`${base}/finish`, {});
    if (!data) {
      if (finish) finish.disabled = false;
      return;
    }
    justEnded = true;
    applyView(data);
  }

  async function ask(question) {
    askingLocal = true;
    const token = epoch;
    $("askInput").disabled = true;
    $("askSend").disabled = true;
    showWait(question);
    const data = await send(`${base}/questions`, { question });
    askingLocal = false;
    if (token !== epoch) return;
    if (data) applyView(data);
    else if (!view.current) resetAskBox(true);
  }

  function renderAnswered(current) {
    const existing = $("answers");
    if (existing && Number(existing.dataset.turn) === current.turn) {
      paintDraft(current.draft);
      return;
    }
    const stage = $("stage");
    stage.innerHTML = "";
    const columns = el("div", "answers");
    columns.id = "answers";
    columns.dataset.turn = String(current.turn);
    for (const slot of SLOTS) columns.append(renderPanel(slot, current.panels[slot]));
    stage.append(el("p", "question", current.question), columns, renderRating(current));
    paintDraft(current.draft);
  }

  function applyView(next, opts = {}) {
    epoch += 1;
    view = next;
    if (!opts.keepError) clearError();
    if (next.status === "created") {
      stopTimers();
      closePhotoPopover();
      closeLightbox(false);
      renderIntro();
      return;
    }
    if (next.status === "ended") {
      stopTimers();
      closePhotoPopover();
      closeLightbox(false);
      renderEnded(justEnded ? "实验结束，谢谢参与！" : "本次实验已结束，谢谢参与。", next.export);
      return;
    }
    ensureMain();
    let countText = `已完成 ${next.completed} 题`;
    if (next.skipped > 0) countText += `，跳过 ${next.skipped} 题`;
    $("done").textContent = countText;
    const current = next.current;
    if (!current) {
      shownTurn = null;
      expanded.A = false;
      expanded.B = false;
      closePhotoPopover();
      closeLightbox(false);
      resetAskBox(Boolean(opts.keepQuestion));
      return;
    }
    const input = $("askInput");
    input.disabled = true;
    $("askSend").disabled = true;
    if (!input.value) input.value = current.question;
    if (current.turn !== shownTurn) {
      shownTurn = current.turn;
      expanded.A = false;
      expanded.B = false;
      closePhotoPopover();
      closeLightbox(false);
    }
    if (current.status === "asking") {
      showWait(current.question);
      startPoll();
      return;
    }
    stopTimers();
    renderAnswered(current);
  }

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (lightbox) closeLightbox(true);
    else if (photoPopover) closePhotoPopover();
  });
  document.addEventListener("click", (event) => {
    if (!photoPopover) return;
    if (event.target.closest("#photoPopover") || event.target === photoPopover.anchor) return;
    closePhotoPopover();
  });
  document.addEventListener("scroll", positionPhotoPopover, true);
  window.addEventListener("resize", positionPhotoPopover);
  $("photoPopover").addEventListener("mouseenter", cancelPhotoPopoverClose);
  $("photoPopover").addEventListener("mouseleave", schedulePhotoPopoverClose);
  $("lightbox").addEventListener("click", () => closeLightbox(true));

  function flushComment() {
    const comment = $("comment");
    if (!comment || submitting || !view.current || view.current.status !== "answered") return;
    if (comment.value === commentSent) return;
    commentSent = comment.value;
    postRating("comment", null, comment.value);
  }

  document.addEventListener("mouseup", () => {
    setTimeout(() => {
      const fields = $("ratingFields");
      const aborted = submitting && fields && !fields.disabled;
      if (!fields || !fields.disabled) submitting = false;
      if (aborted) flushComment();
    }, 0);
  });

  async function load() {
    const [rubricData, viewData] = await Promise.all([
      send(`${PREFIX}/api/study/rubric`),
      send(`${base}/view`),
    ]);
    if (!rubricData || !viewData) return;
    rubric = rubricData;
    applyView(viewData);
  }

  if (!sid) showError("链接无效");
  else load();
})();
