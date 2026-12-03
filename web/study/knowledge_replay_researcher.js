(() => {
  function layerName(layer) {
    if (layer == null || layer === "") return "—";
    if (layer === "none") return "无时间";
    return `第 ${layer} 段`;
  }

  window.annotateKnowledge = function annotateKnowledge(session, root) {
    const data = JSON.parse(document.getElementById("replay-data").textContent);
    if (data.means && data.means.length && !root.querySelector(".means")) {
      const line = data.means
        .map((row) => `${row.label}平均 ${row.mean}（${row.count} 条）`)
        .join("；");
      const note = document.createElement("p");
      note.className = "means";
      note.textContent = line;
      root.prepend(note);
    }
    const cards = root.querySelectorAll("article.k-item");
    session.items.forEach((item, position) => {
      const card = cards[position];
      if (!card) return;
      const detail = document.createElement("p");
      detail.className = "detail";
      detail.textContent = [
        item.kind_label,
        layerName(item.layer),
        item.source,
        item.knowledge_id,
      ].filter((part) => part != null && part !== "").join(" · ");
      const original = document.createElement("p");
      original.className = "original";
      original.textContent = item.original_text || "";
      card.append(detail, original);
    });
  };
})();
