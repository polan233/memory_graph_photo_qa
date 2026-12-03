(() => {
  const STATUS = {
    submitted: "已提交",
    skipped: "已跳过",
    failed: "生成失败",
    asking: "未完成",
    answered: "未提交",
  };
  const SKIP = {
    typo: "问题打错了",
    unrelated: "与照片无关",
    system_error: "系统出错",
    other: "其他",
  };
  const PREF = { A: "A 更好", B: "B 更好", tie: "差不多" };
  const SLOTS = ["A", "B"];

  const data = JSON.parse(document.getElementById("replay-data").textContent);
  const blobs = JSON.parse(document.getElementById("replay-photos").textContent);
  const nav = document.getElementById("nav");
  const main = document.getElementById("main");
  const lightbox = document.getElementById("lightbox");

  const items = [];
  for (const group of data.groups || []) {
    for (const session of group.sessions || []) {
      for (const turn of session.turns || []) items.push({ group, session, turn });
    }
  }

  let index = 0;
  let openSlots = { A: false, B: false };

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (tag === "button") node.type = "button";
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function statusText(code) {
    return STATUS[code] || code || "";
  }

  function blob(runId, photoId, kind) {
    const row = blobs[`${runId}:${photoId}`];
    return row ? row[kind] || "" : "";
  }

  function closeBox() {
    lightbox.hidden = true;
    lightbox.innerHTML = "";
    lightbox.removeAttribute("aria-label");
  }

  function openBox(runId, photo) {
    const ref = `P${photo.photo_id}`;
    lightbox.innerHTML = "";
    const fig = el("figure", "");
    const large = blob(runId, photo.photo_id, "large");
    const src = large || blob(runId, photo.photo_id, "thumb");
    if (src) {
      const img = document.createElement("img");
      img.src = src;
      img.alt = ref;
      if (!large) img.className = "enlarged";
      fig.append(img);
    } else {
      fig.append(el("p", "meta", "没有原图"));
    }
    const cap = document.createElement("figcaption");
    cap.append(el("strong", "", ref));
    if (photo.time) cap.append(el("span", "", photo.time));
    if (photo.location) cap.append(el("span", "", photo.location));
    cap.append(el("span", "meta", "点击空白处或按 Esc 关闭"));
    fig.append(cap);
    fig.addEventListener("click", (event) => event.stopPropagation());
    lightbox.append(fig);
    lightbox.hidden = false;
    lightbox.setAttribute("aria-label", ref);
  }

  function renderFigure(runId, photo) {
    const ref = `P${photo.photo_id}`;
    const fig = el("figure", photo.cited ? "cited" : "");
    fig.dataset.ref = ref;
    const thumb = blob(runId, photo.photo_id, "thumb");
    if (thumb) {
      const img = document.createElement("img");
      img.src = thumb;
      img.alt = ref;
      fig.append(img);
    } else {
      fig.append(el("p", "meta", "没有原图"));
    }
    const cap = document.createElement("figcaption");
    cap.append(el("span", "pid", ref));
    if (photo.time) cap.append(el("span", "meta", photo.time));
    if (photo.location) cap.append(el("span", "meta", photo.location));
    fig.append(cap);
    fig.addEventListener("click", () => openBox(runId, photo));
    return fig;
  }

  function renderPhotos(article, runId, panel) {
    const slot = article.dataset.slot;
    const shots = panel.photos || [];
    const grid = article.querySelector(".grid");
    grid.innerHTML = "";
    const visible = openSlots[slot] ? shots : shots.filter((photo) => photo.cited);
    for (const photo of visible) grid.append(renderFigure(runId, photo));
    const toggle = article.querySelector("[data-toggle]");
    const more = shots.some((photo) => !photo.cited);
    toggle.hidden = !more;
    toggle.textContent = openSlots[slot] ? "只看引用的照片" : "查看全部检索照片";
    toggle.setAttribute("aria-pressed", openSlots[slot] ? "true" : "false");
  }

  function highlight(article, ref) {
    for (const fig of article.querySelectorAll("figure")) {
      fig.classList.toggle("highlight", fig.dataset.ref === ref);
    }
    const target = article.querySelector(`figure[data-ref="${CSS.escape(ref)}"]`);
    if (target) target.scrollIntoView({ block: "nearest" });
  }

  function onCite(event, article, runId, panel) {
    const cite = event.target.closest(".cite");
    if (!cite || !cite.dataset.ref || cite.dataset.ref.charAt(0) !== "P") return;
    const ref = cite.dataset.ref;
    const photo = (panel.photos || []).find((item) => `P${item.photo_id}` === ref);
    if (!photo) return;
    const slot = article.dataset.slot;
    if (!photo.cited && !openSlots[slot]) {
      openSlots[slot] = true;
      renderPhotos(article, runId, panel);
      if (window.qaDecorate) window.qaDecorate(article, panel);
    }
    highlight(article, ref);
    openBox(runId, photo);
  }

  function renderPanel(slot, panel, runId) {
    const article = el("article", "ask-panel");
    article.dataset.slot = slot;
    article.append(el("h3", "", `回答 ${slot}`));
    const answer = el("div", "ask-answer");
    if (panel.failed) {
      answer.append(el("p", "ask-error", "回答生成失败"));
    } else {
      answer.append(window.renderAnswer(panel.answer, {
        photoIds: (panel.photos || []).map((photo) => photo.photo_id),
        knowledgeCount: panel.knowledge_count,
      }));
    }
    article.append(answer, el("div", "grid"));
    const toggle = el("button", "ghost", "");
    toggle.dataset.toggle = slot;
    toggle.addEventListener("click", () => {
      openSlots[slot] = !openSlots[slot];
      renderPhotos(article, runId, panel);
      if (window.qaDecorate) window.qaDecorate(article, panel);
    });
    article.append(toggle);
    article.addEventListener("click", (event) => onCite(event, article, runId, panel));
    renderPhotos(article, runId, panel);
    if (window.qaDecorate) window.qaDecorate(article, panel);
    return article;
  }

  function renderScores(turn) {
    const box = el("section", "rating");
    box.append(el("h2", "", "当时的评分"));
    if (turn.skip) {
      const reason = SKIP[turn.skip.reason] || turn.skip.reason || "";
      box.append(el("p", "", `已跳过：${reason}`));
      if (turn.skip.note) box.append(el("p", "", `补充：${turn.skip.note}`));
    }
    const ratings = turn.ratings;
    if (!ratings) {
      if (!turn.skip) box.append(el("p", "meta", "尚未提交评分"));
      return box;
    }
    const grid = el("div", "rating-grid");
    for (const slot of SLOTS) {
      const card = el("div", "rating-card");
      card.append(el("h3", "", `回答 ${slot}`));
      const side = ratings[slot] || {};
      card.append(el("p", "", `准确度（UPA）${side.upa ?? "—"}`));
      card.append(el("p", "", `完整性（UPC）${side.upc ?? "—"}`));
      grid.append(card);
    }
    box.append(grid);
    if (ratings.preference) {
      box.append(el("p", "", `偏好：${PREF[ratings.preference] || ratings.preference}`));
    }
    if (ratings.comment) box.append(el("p", "", `备注：${ratings.comment}`));
    return box;
  }

  function renderNav() {
    nav.innerHTML = "";
    nav.append(el("h2", "", "题目"));
    let lastGroup = null;
    let lastSession = null;
    items.forEach((item, i) => {
      if (item.group !== lastGroup) {
        nav.append(el("h2", "group-label", item.group.label || ""));
        lastGroup = item.group;
        lastSession = null;
      }
      if (item.session !== lastSession) {
        nav.append(el("p", "meta session-when", item.session.when || item.session.session_id || ""));
        lastSession = item.session;
      }
      const btn = el("button", "item");
      btn.title = item.turn.question || "";
      btn.append(el("span", "item-title", `第 ${item.turn.turn} 题 · ${statusText(item.turn.status)}`));
      btn.append(el("span", "q", item.turn.question || ""));
      if (i === index) btn.setAttribute("aria-current", "true");
      btn.addEventListener("click", () => select(i));
      nav.append(btn);
    });
  }

  function renderMain() {
    main.innerHTML = "";
    const item = items[index];
    if (!item) {
      main.append(el("p", "loading", "没有可回放的题目"));
      return;
    }
    const { group, session, turn } = item;
    main.append(el("p", "meta", `${group.label || ""} · ${session.when || ""} · 第 ${turn.turn} 题`));
    main.append(el("h1", "question", turn.question || ""));
    if (!turn.panels) {
      main.append(el("p", "ask-error", statusText(turn.status) || "没有回答"));
    } else {
      const answers = el("div", "answers");
      for (const slot of SLOTS) {
        if (turn.panels[slot]) answers.append(renderPanel(slot, turn.panels[slot], session.run_id));
      }
      main.append(answers);
    }
    main.append(renderScores(turn));
    if (window.qaDecorateTurn) window.qaDecorateTurn(main, item);
    window.scrollTo(0, 0);
  }

  function select(i, force) {
    if (i < 0 || i >= items.length) return;
    if (!force && i === index) return;
    index = i;
    openSlots = { A: false, B: false };
    closeBox();
    renderNav();
    renderMain();
    const current = nav.querySelector('[aria-current="true"]');
    if (current) current.scrollIntoView({ block: "nearest" });
  }

  document.addEventListener("keydown", (event) => {
    const tag = event.target && event.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (event.key === "Escape") {
      closeBox();
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      select(Math.min(items.length - 1, index + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      select(Math.max(0, index - 1));
    }
  });

  lightbox.addEventListener("click", () => closeBox());

  if (!items.length) {
    renderNav();
    renderMain();
  } else {
    select(0, true);
  }
})();
