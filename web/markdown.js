function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderInline(text, refs) {
  const photoIds = new Set((refs.photoIds || []).map((id) => Number(id)));
  const knowledgeCount = Number(refs.knowledgeCount) || 0;
  const codes = [];
  let html = text.replace(/`([^`]+)`/g, (_, code) => {
    codes.push(code);
    return `\u0000${codes.length - 1}\u0000`;
  });
  html = html.replace(/\[P(\d+)\]/g, (all, digits) => {
    const n = Number(digits);
    if (!photoIds.has(n)) return all;
    const ref = `P${n}`;
    return `<span class="cite" data-ref="${ref}">${ref}</span>`;
  });
  html = html.replace(/\[K(\d+)\]/g, (all, digits) => {
    const n = Number(digits);
    if (n < 1 || n > knowledgeCount) return all;
    const ref = `K${n}`;
    return `<span class="cite" data-ref="${ref}">${ref}</span>`;
  });
  html = html.replace(/\*\*(.+?)\*\*/g, (_, inner) => `<strong>${inner}</strong>`);
  html = html.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, (_, inner) => `<em>${inner}</em>`);
  return html.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[Number(i)]}</code>`);
}

function headingOf(line) {
  return /^(#{1,3}) (.+)$/.exec(line);
}

function renderAnswer(text, refs) {
  if (text == null || text === "") return "";
  const lines = escapeHtml(text).split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim() === "") {
      i += 1;
      continue;
    }
    const heading = headingOf(line);
    if (heading) {
      const level = heading[1].length + 2;
      blocks.push(`<h${level}>${renderInline(heading[2], refs || {})}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^[-*] /.test(line)) {
      const items = [];
      while (i < lines.length && /^[-*] /.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].slice(2), refs || {})}</li>`);
        i += 1;
      }
      blocks.push(`<ul>${items.join("")}</ul>`);
      continue;
    }
    if (/^\d+\. /.test(line)) {
      const items = [];
      while (i < lines.length && /^\d+\. /.test(lines[i])) {
        items.push(`<li>${renderInline(lines[i].replace(/^\d+\. /, ""), refs || {})}</li>`);
        i += 1;
      }
      blocks.push(`<ol>${items.join("")}</ol>`);
      continue;
    }
    const parts = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !headingOf(lines[i]) &&
      !/^[-*] /.test(lines[i]) &&
      !/^\d+\. /.test(lines[i])
    ) {
      parts.push(renderInline(lines[i], refs || {}));
      i += 1;
    }
    blocks.push(`<p>${parts.join("<br>")}</p>`);
  }
  return blocks.join("");
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { renderAnswer, escapeHtml };
}
if (typeof window !== "undefined") {
  window.renderAnswer = renderAnswer;
}
