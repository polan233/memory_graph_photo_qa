# Ask 回答 Markdown 渲染与 AGENTS.md 更新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ask 页的回答按 Markdown 显示，`[P12]`、`[K3]` 引用变成可交互的小标签；`AGENTS.md` 反映问答功能已实现。

**Architecture:** 新文件 `web/markdown.js` 提供纯函数 `renderAnswer(text, refs) -> string`：先对整段文本做 HTML 转义，再识别有限的 Markdown 语法和引用标记，输出只含固定白名单标签的 HTML。`web/app.js` 用它填回答区，并用事件委托把引用标签和缩略图、知识条目联动起来。单测用 Node 自带的 `node --test`。

**Tech Stack:** 原生 JS（浏览器 + Node 24 `node:test`），无第三方库。

## Global Constraints

- 不引入任何第三方库或构建工具；`web/` 仍是纯静态文件
- 模型文本一律先 HTML 转义，再加白名单标签；不得出现未转义的模型文本进入 `innerHTML`
- 白名单标签：`h3`、`h4`、`h5`、`p`、`br`、`ul`、`ol`、`li`、`strong`、`em`、`code`、`span`（仅 `class="cite"`，带 `data-ref`）
- 只把本栏证据里存在的照片 id、知识序号渲染成引用标签；其余 `[P..]`、`[K..]` 保留为普通文字
- 不改后端（`mgx/`）、接口返回结构和其他页签
- 不提交 `.env`、`*.db`、`data/runs/*/`；工作区里已有的无关改动不要一起提交（只 `git add` 本任务文件）

---

### Task 1: Markdown 渲染与引用标签

**Files:**
- Create: `web/markdown.js`
- Create: `tests/js/markdown.test.mjs`
- Modify: `web/index.html`（在 `app.js` 之前引入 `markdown.js`）
- Modify: `web/app.js`（`renderPanel` 的回答区、缩略图与知识条目加数据属性、引用联动）
- Modify: `web/style.css`（回答区排版、引用标签、高亮态）

**Interfaces:**
- Produces: 全局函数 `renderAnswer(text: string, refs: {photoIds: number[], knowledgeCount: number}) -> string`。浏览器里挂在 `window.renderAnswer`；Node 里 `module.exports = { renderAnswer, escapeHtml }`（用 `typeof module !== "undefined"` 判断）。

**渲染规则（`renderAnswer`）：**

1. 整段先 `escapeHtml`（`& < > " '` 五个字符）。
2. 按行处理块级结构：
   - `# `/`## `/`### ` 开头 → `h3`/`h4`/`h5`（回答区里标题降级，避免比栏标题还大）
   - `- ` 或 `* ` 开头的连续行 → `ul > li`
   - `1. `、`2. ` 这类数字加点开头的连续行 → `ol > li`
   - 空行分段；段内其他相邻行用 `<br>` 连接成一个 `p`
3. 行内（在块内容上，转义之后）：
   - `**x**` → `<strong>x</strong>`
   - `*x*`（不与 `**` 冲突）→ `<em>x</em>`
   - `` `x` `` → `<code>x</code>`
   - `[P12]`：12 在 `refs.photoIds` 里 → `<span class="cite" data-ref="P12">P12</span>`，否则原样
   - `[K3]`：`1 <= 3 <= refs.knowledgeCount` → `<span class="cite" data-ref="K3">K3</span>`，否则原样
   - 连续引用如 `[P5][P6]` 要各自成为标签
4. 不支持的语法（链接、图片、表格、代码块围栏）按普通文字输出，不报错。

**单测（`tests/js/markdown.test.mjs`，`node --test tests/js/`）至少覆盖：**

- `<script>alert(1)</script>`、`<img src=x onerror=1>` 原样转义，输出里没有 `<script`、`<img`
- `**加粗**`、`*斜体*`、`` `代码` `` 各自变成对应标签；`**a** 和 *b*` 同一行两种都对
- 标题 `## 一、日本旅行` → `<h4>一、日本旅行</h4>`
- 无序列表、有序列表各三行 → 一个 `ul`/`ol` 带三个 `li`；列表前后的段落保持为 `p`
- 段内换行变 `<br>`，空行分成两个 `p`
- `[P1][P9]` 在 `photoIds=[1]` 时：P1 是标签、`[P9]` 原样；`[K2]` 在 `knowledgeCount=1` 时原样，`=2` 时是标签
- 引用写在加粗里 `**见 [P1]**` 仍能变成标签
- 空字符串返回空串

**`app.js` 联动：**

- 缩略图 `figure` 加 `data-ref="P<photo_id>"`；知识 `li` 加 `data-ref="K<序号从1开始>"`
- 回答区用 `answer.innerHTML = renderAnswer(panel.answer, {photoIds, knowledgeCount})`；无回答时仍显示「（无回答）」文字
- 在每个面板上做事件委托：鼠标移到 `.cite` 上时，同栏同 `data-ref` 的缩略图或知识条目加 `highlight` 类，移开去掉；点击 `.cite` 时，若是知识引用就展开该栏的知识 `details`，然后把目标 `scrollIntoView({block: "nearest", behavior: "smooth"})`
- 只在本栏内查找目标，左右栏互不影响

**样式：** `.ask-answer` 里 `p`/`ul`/`ol`/`h3-h5` 间距紧凑；`.cite` 是小号圆角标签（底色用 `--accent` 的浅色，字色 `--accent`，`cursor: pointer`）；`.highlight` 用醒目的外框或阴影，和已有 `cited` 实线外框区分开。`.ask-answer` 原有的 `white-space: pre-wrap` 要去掉，换行由渲染器负责。

- [ ] **Step 1:** 写 `tests/js/markdown.test.mjs`（用 `node:test` 与 `node:assert/strict`，`createRequire` 加载 `../../web/markdown.js`），运行 `node --test tests/js/`，确认因文件不存在而失败
- [ ] **Step 2:** 实现 `web/markdown.js`，运行 `node --test tests/js/` 全部通过
- [ ] **Step 3:** 改 `web/index.html`、`web/app.js`、`web/style.css`
- [ ] **Step 4:** 跑 Python 全量测试确认未受影响：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
- [ ] **Step 5:** 桩冒烟。`/tmp/mgx_ask_smoke/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/` 是已有的小 run 拷贝（文本向量已是假向量）。把 `/tmp/mgx_ask_smoke/serve.py` 里的桩回答换成一段含标题、加粗、无序列表、有序列表、`[P1][P2]`、`[K1]`、`[P999]` 和 `<b>x</b>` 的多行 Markdown，后台启动 `MGX_SKIP_EMBEDDING=1 conda run -n remiassist python /tmp/mgx_ask_smoke/serve.py`（端口 5051），用 curl 调一次 `/api/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/ask` 确认 200，然后保持服务运行，交给浏览器验收
- [ ] **Step 6:** Commit

```bash
git add web/markdown.js web/app.js web/index.html web/style.css tests/js/markdown.test.mjs
git commit -m "feat(ask): render answers as markdown with citation chips"
```

---

### Task 2: 更新 AGENTS.md

**Files:**
- Modify: `AGENTS.md`

**要改的地方：**

- 「仓库结构」代码块加一行 `├── mgx/ask/ # 照片问答：拆解、两种检索、共用回答、日志`，位置在 `mgx/retrieve/` 之后
- 「本地开发」加问答的用法：大 run 第一次提问前先跑 `python scripts/build_ask_index.py --run-id <run_id>`（1068 张约 27 分钟）；之后在 Web 的 Ask 页签提问，或调用 `POST /api/runs/<run_id>/ask`
- 「数据约定」补：`graph.db` 新增 `knowledge_embeddings` 表和 `environment`、`ocr` 两种 `context_text_units`；`baseline.db` 新增 `photo_field_embeddings`、`knowledge_embeddings`；每次提问追加 `data/runs/<run_id>/ask_log.jsonl`，左右分配看 `mgx/ask/log.py` 的 `assign_slots`
- 「代码约定」加一条：问答的两种检索互不读对方的库；图谱侧可读统一行政区字典，baseline 侧只用文本。整个问答只有 `mgx/ask/service.py` 每栏入口一处异常捕获
- 「下一步（尚未实现）」改名为「下一步」。第 1、2 步标为已完成，各用一句话写清现状并指向 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md` 与 `outputs/ask_e2e_report.md`；第 3、4 步保留为未做；删掉「做第 2 步之前先写 spec」这句，改成「做第 3、4 步之前先写 spec，指标和打分表在 spec 里定好再动界面」，保留「不要把生产仓的 RemiMate 对话直接搬进来」
- 「先读的文档」表加一行规格文档 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`（问答对照的设计）

写法和全文一致：中文，短句，不加 emoji，不重复 wiki 的细节。改完通读一遍，确认没有和 wiki `systems/evaluation-dialogue.md` 矛盾的说法。

- [ ] **Step 1:** 编辑 `AGENTS.md`
- [ ] **Step 2:** `git diff AGENTS.md` 自查，只改上述位置
- [ ] **Step 3:** Commit

```bash
git add AGENTS.md
git commit -m "docs: AGENTS.md reflects implemented photo QA"
```
