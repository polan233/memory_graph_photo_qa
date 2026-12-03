(() => {
  const data = JSON.parse(document.getElementById("replay-data").textContent);
  const photos = JSON.parse(document.getElementById("replay-photos").textContent);
  const nav = document.getElementById("nav");
  const main = document.getElementById("main");
  const lightbox = document.getElementById("lightbox");
  let index = 0;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (tag === "button") node.type = "button";
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function took(ms) {
    if (ms == null) return "—";
    return `${(ms / 1000).toFixed(1)} 秒`;
  }

  function scoreText(score) {
    return score == null ? "未打分" : String(score);
  }

  function picture(key) {
    const item = photos[key];
    return item ? item.large || item.thumb : "";
  }

  function closeLight() {
    lightbox.hidden = true;
    lightbox.replaceChildren();
  }

  function openLight(key) {
    const url = picture(key);
    lightbox.replaceChildren();
    const figure = el("figure");
    if (url) {
      const img = el("img");
      img.src = url;
      img.alt = "人脸";
      figure.append(img);
    } else {
      figure.append(el("p", "", "没有原图"));
    }
    lightbox.append(figure);
    lightbox.hidden = false;
  }

  function renderPeople(session) {
    const row = el("div", "k-people");
    if (!session.persons.length) {
      row.append(el("p", "who", "这场没有要认的人"));
      return row;
    }
    for (const person of session.persons) {
      const card = el("div");
      card.append(el("p", "who", person.name || "未起称呼"));
      const faces = el("div", "faces");
      for (const key of person.faces) {
        const img = el("img");
        const url = photos[key] && photos[key].thumb;
        if (url) img.src = url;
        img.alt = "人脸";
        img.addEventListener("click", () => openLight(key));
        faces.append(img);
      }
      card.append(faces);
      row.append(card);
    }
    return row;
  }

  function render() {
    const session = data.sessions[index];
    main.replaceChildren(renderPeople(session));
    const list = el("div", "k-list");
    for (const item of session.items) {
      const card = el("article", "k-item");
      card.append(el("p", "order", `第 ${item.order} 条`));
      card.append(el("p", "sentence", item.text));
      card.append(el("p", "meta", `分数 ${scoreText(item.score)} · 用时 ${took(item.rate_ms)}`));
      list.append(card);
    }
    main.append(list);
    if (typeof window.annotateKnowledge === "function") window.annotateKnowledge(session, main);
    for (const button of nav.querySelectorAll("button.item")) {
      button.setAttribute("aria-current", button.dataset.index === String(index) ? "true" : "false");
    }
    closeLight();
  }

  data.sessions.forEach((session, position) => {
    const button = el("button", "item", session.when || session.session_id);
    button.dataset.index = String(position);
    button.addEventListener("click", () => {
      index = position;
      render();
    });
    nav.append(button);
  });

  lightbox.addEventListener("click", (event) => {
    if (event.target === lightbox) closeLight();
  });
  document.addEventListener("keydown", (event) => {
    const tag = document.activeElement && document.activeElement.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (event.key === "Escape") closeLight();
    if (event.key === "ArrowLeft" && index > 0) {
      index -= 1;
      render();
    }
    if (event.key === "ArrowRight" && index < data.sessions.length - 1) {
      index += 1;
      render();
    }
  });

  render();
})();
