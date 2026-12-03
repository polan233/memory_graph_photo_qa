import json
import os
import subprocess
from pathlib import Path

MARKDOWN = Path(__file__).resolve().parents[1] / "web" / "markdown.js"

_NODE = r"""
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(process.env.MARKDOWN_JS, "utf8");

class Fragment {
  constructor() {
    this.nodeName = "#document-fragment";
    this.parentNode = null;
    this.childNodes = [];
  }
  append(node) {
    node.parentNode = this;
    this.childNodes.push(node);
  }
}
class TextNode {
  constructor(value) {
    this.nodeName = "#text";
    this.nodeValue = value;
    this.parentNode = null;
    this.childNodes = [];
  }
  replaceWith(frag) {
    const parent = this.parentNode;
    const index = parent.childNodes.indexOf(this);
    for (const child of frag.childNodes) child.parentNode = parent;
    parent.childNodes.splice(index, 1, ...frag.childNodes);
  }
}
class Element {
  constructor(name) {
    this.nodeName = name.toUpperCase();
    this.parentNode = null;
    this.childNodes = [];
    this.className = "";
    this.dataset = {};
    this.textContent = "";
  }
  append(node) {
    node.parentNode = this;
    this.childNodes.push(node);
  }
}
function walkTexts(node, out) {
  if (node.nodeName === "#text") out.push(node);
  for (const child of node.childNodes || []) walkTexts(child, out);
}
const document = {
  createDocumentFragment: () => new Fragment(),
  createTextNode: (value) => new TextNode(value),
  createElement: (name) => new Element(name),
  createTreeWalker(root) {
    const texts = [];
    walkTexts(root, texts);
    let index = 0;
    return {
      currentNode: null,
      nextNode() {
        if (index >= texts.length) return null;
        this.currentNode = texts[index++];
        return this.currentNode;
      },
    };
  },
};
const context = { document, NodeFilter: { SHOW_TEXT: 4 }, window: {}, console };
vm.createContext(context);
vm.runInContext(src, context);

function render(text, refs) {
  const root = document.createDocumentFragment();
  root.append(document.createTextNode(text));
  context.window.linkCitations(root, refs);
  return root.childNodes.map((node) => (
    node.className === "cite"
      ? { chip: node.dataset.ref, text: node.textContent, className: node.className }
      : node.nodeValue
  ));
}

const refs = { photoIds: [1, 2, 102, 110, 111, 116], knowledgeCount: 4 };
const got = {
  single: render("[P1]", refs),
  adjacent: render("见 [P1][P2]", refs),
  commas: render("[P102, P110, P111, P116]", refs),
  ideographic: render("[P1，P2]", refs),
  enumeration: render("[P1、P2]", refs),
  spaces: render("[ P1 , P2 ]", refs),
  knowledge: render("[K1, K3, K4]", refs),
  mixed: render("先 [K2] 再 [P1, P9]", refs),
  unknown: render("[P9, P8]", refs),
};
const code = new Element("code");
code.append(document.createTextNode("[P1, P2]"));
const fenced = document.createDocumentFragment();
fenced.append(code);
context.window.linkCitations(fenced, refs);
got.code = code.childNodes[0].nodeValue;
console.log(JSON.stringify(got));
"""


def test_markdown_renders_grouped_citations_as_chips():
    result = subprocess.run(
        ["node", "-e", _NODE],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "MARKDOWN_JS": str(MARKDOWN)},
    )
    got = json.loads(result.stdout)
    chip = lambda label: {"chip": label, "text": label, "className": "cite"}
    assert got["single"] == [chip("P1")]
    assert got["adjacent"] == ["见 ", chip("P1"), chip("P2")]
    assert got["commas"] == [chip("P102"), chip("P110"), chip("P111"), chip("P116")]
    assert got["ideographic"] == [chip("P1"), chip("P2")]
    assert got["enumeration"] == [chip("P1"), chip("P2")]
    assert got["spaces"] == [chip("P1"), chip("P2")]
    assert got["knowledge"] == [chip("K1"), chip("K3"), chip("K4")]
    assert got["mixed"] == ["先 ", chip("K2"), " 再 ", chip("P1"), "P9"]
    assert got["unknown"] == ["[P9, P8]"]
    assert got["code"] == "[P1, P2]"
