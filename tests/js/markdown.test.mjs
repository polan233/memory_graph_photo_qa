import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { test } from "node:test";

const require = createRequire(import.meta.url);
const { renderAnswer } = require("../../web/markdown.js");

const none = { photoIds: [], knowledgeCount: 0 };

test("转义 script 与 img，输出不含这些标签", () => {
  const html = renderAnswer("<script>alert(1)</script>\n<img src=x onerror=1>", none);
  assert.equal(html.includes("<script"), false);
  assert.equal(html.includes("<img"), false);
  assert.equal(
    html,
    "<p>&lt;script&gt;alert(1)&lt;/script&gt;<br>&lt;img src=x onerror=1&gt;</p>",
  );
});

test("转义 & < > \" '", () => {
  assert.equal(renderAnswer(`&<>"'`, none), "<p>&amp;&lt;&gt;&quot;&#39;</p>");
});

test("加粗、斜体、行内代码", () => {
  assert.equal(renderAnswer("**加粗**", none), "<p><strong>加粗</strong></p>");
  assert.equal(renderAnswer("*斜体*", none), "<p><em>斜体</em></p>");
  assert.equal(renderAnswer("`代码`", none), "<p><code>代码</code></p>");
  assert.equal(renderAnswer("**a** 和 *b*", none), "<p><strong>a</strong> 和 <em>b</em></p>");
});

test("标题降级为 h4", () => {
  assert.equal(renderAnswer("## 一、日本旅行", none), "<h4>一、日本旅行</h4>");
  assert.equal(renderAnswer("# 大标题", none), "<h3>大标题</h3>");
  assert.equal(renderAnswer("### 小标题", none), "<h5>小标题</h5>");
});

test("无序列表与有序列表，前后段落仍是 p", () => {
  const ul = ["前面", "", "- 一", "- 二", "- 三", "", "后面"].join("\n");
  assert.equal(
    renderAnswer(ul, none),
    "<p>前面</p><ul><li>一</li><li>二</li><li>三</li></ul><p>后面</p>",
  );
  const ol = ["前面", "", "1. 一", "2. 二", "3. 三", "", "后面"].join("\n");
  assert.equal(
    renderAnswer(ol, none),
    "<p>前面</p><ol><li>一</li><li>二</li><li>三</li></ol><p>后面</p>",
  );
});

test("段内换行变成 br，空行分成两个 p", () => {
  assert.equal(renderAnswer("第一行\n第二行\n\n第三行", none), "<p>第一行<br>第二行</p><p>第三行</p>");
});

test("只把证据里有的照片和知识序号变成引用标签", () => {
  assert.equal(
    renderAnswer("[P1][P9]", { photoIds: [1], knowledgeCount: 0 }),
    '<p><span class="cite" data-ref="P1">P1</span>[P9]</p>',
  );
  assert.equal(renderAnswer("[K2]", { photoIds: [], knowledgeCount: 1 }), "<p>[K2]</p>");
  assert.equal(
    renderAnswer("[K2]", { photoIds: [], knowledgeCount: 2 }),
    '<p><span class="cite" data-ref="K2">K2</span></p>',
  );
});

test("前导零引用归一成 P1", () => {
  assert.equal(
    renderAnswer("[P01]", { photoIds: [1], knowledgeCount: 0 }),
    '<p><span class="cite" data-ref="P1">P1</span></p>',
  );
  assert.equal(
    renderAnswer("[K01]", { photoIds: [], knowledgeCount: 1 }),
    '<p><span class="cite" data-ref="K1">K1</span></p>',
  );
});

test("加粗里的引用仍然变成标签", () => {
  assert.equal(
    renderAnswer("**见 [P1]**", { photoIds: [1], knowledgeCount: 0 }),
    '<p><strong>见 <span class="cite" data-ref="P1">P1</span></strong></p>',
  );
});

test("空字符串返回空串", () => {
  assert.equal(renderAnswer("", none), "");
});

test("链接、图片语法和代码围栏保持为文字", () => {
  const html = renderAnswer("[站点](https://example.com)\n\n![图](a.png)\n\n```\ncode\n```", none);
  assert.equal(html.includes("<a"), false);
  assert.equal(html.includes("<img"), false);
  assert.equal(
    html,
    "<p>[站点](https://example.com)</p><p>![图](a.png)</p><p>```<br>code<br>```</p>",
  );
});
