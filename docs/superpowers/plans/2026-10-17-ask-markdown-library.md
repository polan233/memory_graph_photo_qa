# Ask 回答改用第三方 Markdown 库 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ask 页回答的 Markdown 解析从手写渲染器换成 marked，HTML 用 DOMPurify 净化；`[P12]`、`[K3]` 引用标签和悬停/点击联动保持现有行为。

**Architecture:** `web/vendor/` 放 marked 与 DOMPurify 的浏览器单文件版本（固定版本，随仓库提交）。`web/markdown.js` 改成薄封装：`marked.parse` → `DOMPurify.sanitize(..., {RETURN_DOM_FRAGMENT: true})` → 在得到的 DOM 上遍历文本节点，把本栏证据里存在的 `[P..]`/`[K..]` 换成 `span.cite`（跳过 `code`、`pre` 内部）。`app.js` 把返回的 fragment 挂进回答区，现有事件委托不变。

**Tech Stack:** 原生 JS + marked + DOMPurify（vendored，无构建、无 npm 运行时依赖）。

## Global Constraints

- 只用 marked 和 DOMPurify 两个库，放在 `web/vendor/`，文件名带版本号（如 `marked-<ver>.min.js`、`purify-<ver>.min.js`），同目录放 `LICENSE-marked`、`LICENSE-dompurify`；不引入 npm 包到运行时，不加构建步骤
- 模型文本只能经 `marked.parse` → `DOMPurify.sanitize` 进入页面；禁止未净化的 HTML 进 `innerHTML`
- DOMPurify 白名单：`p br hr h1 h2 h3 h4 h5 h6 ul ol li strong em del code pre blockquote table thead tbody tr th td a`；属性只允许 `a` 的 `href`（DOMPurify 默认会去掉 `javascript:` 等危险协议），链接统一加 `target="_blank" rel="noopener noreferrer"`；`img`、`script`、`style`、`iframe`、事件属性一律不允许
- 引用标签规则不变：只有本栏证据里存在的照片 id、`1..knowledgeCount` 的知识序号变成 `<span class="cite" data-ref="P<n>">P<n></span>`（数字按 `Number()` 归一，`[P01]` → `P1`）；其余原样；`code`、`pre` 里的不转换
- marked 关闭原始 HTML 的特殊处理也没关系，安全由 DOMPurify 保证；开启 `breaks: true`（单个换行变 `<br>`）、`gfm: true`
- 回答区标题视觉上不大于栏标题（CSS 把 `.ask-answer h1–h6` 压到 1rem–0.9rem）
- 不改后端（`mgx/`）、接口和其他页签
- 工作区里已有的无关改动不要一起提交（只 `git add` 本任务文件）

---

### Task 1: 换成 marked + DOMPurify

**Files:**
- Create: `web/vendor/marked-<ver>.min.js`、`web/vendor/purify-<ver>.min.js`、`web/vendor/LICENSE-marked`、`web/vendor/LICENSE-dompurify`
- Modify: `web/markdown.js`（整文件重写为封装）
- Modify: `web/index.html`（按顺序引入 vendor 两个文件、`markdown.js`、`app.js`）
- Modify: `web/app.js`（回答区挂 fragment）
- Modify: `web/style.css`（补 `blockquote`、`pre`、`table`、`a`、`h1/h2/h6` 的回答区样式）
- Delete: `tests/js/markdown.test.mjs`（DOMPurify 依赖真实 DOM，改由浏览器验收覆盖）

**Interfaces:**
- Produces: `window.renderAnswer(text: string, refs: {photoIds: number[], knowledgeCount: number}) -> DocumentFragment`。空文本返回空 fragment。

**获取库：**

- 用 npm registry 当前稳定版的浏览器构建：marked 的 `marked.min.js`（UMD，暴露全局 `marked`），DOMPurify 的 `dist/purify.min.js`（暴露全局 `DOMPurify`）。可以 `curl` 从 `https://cdn.jsdelivr.net/npm/<pkg>@<ver>/...` 或 `https://unpkg.com/<pkg>@<ver>/...` 下载；网络不通时用 `npm pack <pkg>@<ver>` 到临时目录解压取文件。不要把 `node_modules` 放进仓库
- LICENSE 从同一个包里取
- 报告里写明两个库的版本号和下载来源

**`web/markdown.js` 行为：**

1. `marked.parse(text, {gfm: true, breaks: true})`
2. `DOMPurify.sanitize(html, {ALLOWED_TAGS: [...], ALLOWED_ATTR: ["href"], RETURN_DOM_FRAGMENT: true})`
3. 给 fragment 里的每个 `a` 设 `target="_blank"`、`rel="noopener noreferrer"`
4. 用 `TreeWalker` 遍历文本节点，祖先有 `code` 或 `pre` 的跳过；把匹配 `/\[([PK])(\d+)\]/g` 且合法的引用拆成文本 + `span.cite`（用 `document.createElement` 和 `textContent`，不拼 HTML）
5. 返回 fragment

**`app.js`：** 回答区改为 `answer.replaceChildren(renderAnswer(panel.answer, refs))`；无回答且无错误时仍显示「（无回答）」文字。引用联动、缩略图和知识的 `data-ref` 保持不变。

- [ ] **Step 1:** 下载两个库与 LICENSE 到 `web/vendor/`，记录版本
- [ ] **Step 2:** 重写 `web/markdown.js`，改 `web/index.html`、`web/app.js`、`web/style.css`，删除 `tests/js/markdown.test.mjs`（`tests/js/` 为空则一并删除目录）
- [ ] **Step 3:** `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q` 确认后端测试不受影响
- [ ] **Step 4:** 桩冒烟。`/tmp/mgx_ask_smoke/serve.py` 的桩回答换成一段多行 Markdown，包含：`##` 标题、加粗、斜体、无序列表、有序列表、`[P1][P2]`、`[P01]`、`[K1]`、`[P999]`、`` `[P1]` ``（行内代码里的引用，不应变成标签）、三个反引号围起来的代码块（内含 `- 不是列表` 和 `<b>x</b>`）、一个两列表格、一个 `> 引用块`、一个 `[链接](https://example.com)` 和一个 `[坏链接](javascript:alert(1))`，以及原始 HTML `<img src=x onerror=alert(1)>` 和 `<script>alert(2)</script>`。后台启动 `MGX_SKIP_EMBEDDING=1 conda run -n remiassist python /tmp/mgx_ask_smoke/serve.py`（5051），curl `/api/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/ask` 确认 200，保持服务运行交给浏览器验收
- [ ] **Step 5:** Commit

```bash
git add web/vendor web/markdown.js web/index.html web/app.js web/style.css
git rm tests/js/markdown.test.mjs
git commit -m "feat(ask): render answers with marked + DOMPurify"
```
