(() => {
  const sid = location.pathname.split("/").filter(Boolean).pop();
  const base = `/api/study/knowledge/sessions/${encodeURIComponent(sid || "")}`;

  let rubric = null;
  let view = null;
  let busy = false;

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
      showError(data.error || "请求失败");
      return null;
    }
    clearError();
    return data;
  }

  function scaleTable() {
    const block = el("div", "scale-block");
    const table = el("table");
    for (let n = 1; n <= 5; n += 1) {
      const tr = el("tr");
      tr.append(el("th", "", String(n)), el("td", "", rubric.levels[String(n)]));
      table.append(tr);
    }
    block.append(table);
    return block;
  }

  function currentItem() {
    const items = view.items || [];
    return items.find((item) => item.order === view.cursor) || items[0];
  }

  function render() {
    const screen = $("screen");
    screen.replaceChildren();
    if (!view || !rubric) return;
    if (view.step === "intro") screen.append(intro());
    else if (view.step === "naming") screen.append(naming());
    else if (view.step === "rating") screen.append(rating());
    else screen.append(done());
  }

  function intro() {
    const wrap = el("article", "intro");
    wrap.append(el("h1", "", "这些句子符合你的情况吗"));
    wrap.append(el("p", "lead", rubric.prompt));
    wrap.append(scaleTable());
    const button = el("button", "", "开始");
    button.addEventListener("click", () => act(async () => {
      const next = await send(`${base}/start`, {});
      if (!next) return;
      await showStep(next);
    }));
    wrap.append(button);
    return wrap;
  }

  function naming() {
    const wrap = el("article", "intro");
    wrap.append(el("h1", "", "先认人"));
    wrap.append(el("p", "lead", "这些是句子里会提到的人。认得出就填一个称呼，认不出就留空。称呼只用来把句子读通顺。"));
    const inputs = [];
    for (const person of view.persons) {
      const card = el("section", "person-card");
      const faces = el("div", "faces");
      for (const url of person.faces) {
        const img = el("img");
        img.src = url;
        img.alt = "人脸";
        faces.append(img);
      }
      const input = el("input");
      input.type = "text";
      input.maxLength = 16;
      input.placeholder = "称呼，认不出就留空";
      input.setAttribute("aria-label", "称呼");
      card.append(faces, input);
      wrap.append(card);
      inputs.push({ p: person.p, input });
    }
    const button = el("button", "", "开始打分");
    button.addEventListener("click", () => act(async () => {
      const names = inputs.map(({ p, input }) => ({ p, name: input.value }));
      const next = await send(`${base}/names`, { names });
      if (!next) return;
      await showStep(next);
    }));
    wrap.append(button);
    return wrap;
  }

  function rating() {
    const item = currentItem();
    const wrap = el("article", "intro");
    wrap.append(el("p", "progress", `第 ${item.order} / ${view.total} 条 · 已打分 ${view.rated}`));
    wrap.append(el("p", "note", rubric.prompt));
    wrap.append(el("p", "sentence", item.text));
    const scale = el("div", "scale");
    for (let n = 1; n <= 5; n += 1) {
      const label = el("label");
      const input = el("input");
      input.type = "radio";
      input.name = "score";
      input.value = String(n);
      if (item.score === n) input.checked = true;
      const span = el("span", "", String(n));
      span.title = rubric.levels[String(n)];
      label.append(input, span);
      input.addEventListener("change", () => act(() => choose(item.order, n)));
      scale.append(label);
    }
    wrap.append(scale);
    const nav = el("div", "actions");
    if (item.order > 1) {
      const back = el("button", "ghost", "上一条");
      back.addEventListener("click", () => act(() => go(item.order - 1)));
      nav.append(back);
    }
    const last = item.order === view.total;
    const forward = el("button", "", last ? "完成" : "下一条");
    forward.disabled = item.score == null;
    forward.addEventListener("click", () => act(() => (last ? finish() : go(item.order + 1))));
    nav.append(forward);
    wrap.append(nav);
    return wrap;
  }

  function done() {
    const wrap = el("article", "intro");
    wrap.append(el("h1", "", view.submitted ? "已经记完。谢谢。" : "这次打分已经结束。"));
    return wrap;
  }

  async function act(task) {
    if (busy) return;
    busy = true;
    try {
      await task();
    } finally {
      busy = false;
    }
  }

  async function showStep(next) {
    view = next;
    if (next.step === "rating") {
      const shown = await send(`${base}/shown`, { order: next.cursor || 1 });
      if (shown) view = shown;
    }
    render();
  }

  async function choose(order, score) {
    const next = await send(`${base}/rating`, { order, score });
    if (!next) return;
    view = next;
    render();
  }

  async function go(order) {
    const next = await send(`${base}/shown`, { order });
    if (!next) return;
    view = next;
    render();
  }

  async function finish() {
    const next = await send(`${base}/submit`, {});
    if (!next) return;
    view = next;
    render();
  }

  async function boot() {
    const fitData = await send("/api/study/rubric");
    const data = await send(`${base}/view`);
    if (!fitData || !data) {
      if (!data) $("screen").replaceChildren(el("p", "loading", "找不到这次打分"));
      return;
    }
    rubric = fitData.fit;
    await showStep(data);
  }

  boot();
})();
