(() => {
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function markPhotos(article, panel) {
    for (const fig of article.querySelectorAll(".grid figure")) {
      const photo = (panel.photos || []).find((item) => `P${item.photo_id}` === fig.dataset.ref);
      if (!photo) continue;
      const cap = fig.querySelector("figcaption");
      if (!cap || cap.dataset.marked === "1") continue;
      cap.dataset.marked = "1";
      if (photo.expanded) {
        fig.classList.add("expanded");
        cap.append(el("span", "meta", "联想"));
        for (const hop of photo.via || []) {
          cap.append(el("span", "meta", `${hop.edge || ""} ← P${hop.from_photo_id}`));
        }
        if (typeof photo.in_pool === "boolean") {
          cap.append(el("span", "meta", photo.in_pool ? "in_pool 是" : "in_pool 否"));
        }
      }
      const domains = photo.matched_domains || {};
      const parts = Object.keys(domains).map((name) => `${name} ${domains[name]}`);
      if (parts.length) cap.append(el("span", "meta", parts.join(" · ")));
    }
  }

  function knowledgeList(panel) {
    const box = document.createElement("details");
    box.className = "extra-block";
    box.append(el("summary", "", "知识"));
    const rows = panel.knowledge || [];
    if (!rows.length) {
      box.append(el("p", "meta", "无"));
      return box;
    }
    const list = document.createElement("ol");
    for (const row of rows) {
      const li = document.createElement("li");
      li.append(el("strong", "", row.title || ""));
      li.append(el("p", "", row.summary || ""));
      if (row.knowledge_type) li.append(el("span", "meta", row.knowledge_type));
      list.append(li);
    }
    box.append(list);
    return box;
  }

  window.qaDecorate = (article, panel) => {
    const heading = article.querySelector("h3");
    if (heading && panel.method && !heading.querySelector(".name-tag")) {
      heading.append(el("span", "ask-meta name-tag", panel.method));
    }
    markPhotos(article, panel);
    if (!article.querySelector(".extra-block")) article.append(knowledgeList(panel));
  };

  window.qaDecorateTurn = (root, item) => {
    if (root.querySelector(".plan-block")) return;
    const plan = item.turn.plan;
    if (plan == null) return;
    const box = document.createElement("details");
    box.className = "plan-block";
    box.append(el("summary", "", "拆解"));
    const pre = document.createElement("pre");
    pre.textContent = JSON.stringify(plan, null, 2);
    box.append(pre);
    root.append(box);
  };
})();
