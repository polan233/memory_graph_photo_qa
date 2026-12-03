const ANSWER_TAGS = [
  "p", "br", "hr",
  "h1", "h2", "h3", "h4", "h5", "h6",
  "ul", "ol", "li",
  "strong", "em", "del",
  "code", "pre",
  "blockquote",
  "table", "thead", "tbody", "tr", "th", "td",
  "a",
];

function citationAllowed(kind, n, photoIds, knowledgeCount) {
  if (kind === "P") return photoIds.has(n);
  return n >= 1 && n <= knowledgeCount;
}

function insideCode(node) {
  for (let parent = node.parentNode; parent; parent = parent.parentNode) {
    if (parent.nodeName === "CODE" || parent.nodeName === "PRE") return true;
  }
  return false;
}

function linkCitations(root, refs) {
  const photoIds = new Set((refs.photoIds || []).map((id) => Number(id)));
  const knowledgeCount = Number(refs.knowledgeCount) || 0;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const textNodes = [];
  while (walker.nextNode()) textNodes.push(walker.currentNode);
  for (const textNode of textNodes) {
    if (insideCode(textNode)) continue;
    const value = textNode.nodeValue;
    if (!value || !value.includes("[")) continue;
    const pattern = /\[\s*((?:[PK]\d+\s*[,，、]\s*)*[PK]\d+)\s*\]/g;
    const itemPattern = /([PK])(\d+)/g;
    const next = document.createDocumentFragment();
    let cursor = 0;
    let replaced = false;
    for (const match of value.matchAll(pattern)) {
      const items = [...match[1].matchAll(itemPattern)];
      if (!items.some((item) => citationAllowed(item[1], Number(item[2]), photoIds, knowledgeCount))) continue;
      replaced = true;
      if (match.index > cursor) next.append(document.createTextNode(value.slice(cursor, match.index)));
      for (const item of items) {
        const n = Number(item[2]);
        if (!citationAllowed(item[1], n, photoIds, knowledgeCount)) {
          next.append(document.createTextNode(item[0]));
          continue;
        }
        const chip = document.createElement("span");
        chip.className = "cite";
        const label = `${item[1]}${n}`;
        chip.dataset.ref = label;
        chip.textContent = label;
        next.append(chip);
      }
      cursor = match.index + match[0].length;
    }
    if (!replaced) continue;
    if (cursor < value.length) next.append(document.createTextNode(value.slice(cursor)));
    textNode.replaceWith(next);
  }
}

function renderAnswer(text, refs) {
  if (text == null || text === "") return document.createDocumentFragment();
  const html = marked.parse(text, { gfm: true, breaks: true });
  const fragment = DOMPurify.sanitize(html, {
    ALLOWED_TAGS: ANSWER_TAGS,
    ALLOWED_ATTR: ["href"],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    RETURN_DOM_FRAGMENT: true,
  });
  for (const link of fragment.querySelectorAll("a")) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  linkCitations(fragment, refs || {});
  return fragment;
}

if (typeof window !== "undefined") {
  window.renderAnswer = renderAnswer;
  window.linkCitations = linkCitations;
}
