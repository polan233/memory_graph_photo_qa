# Participant Photo Popover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让参与者点击照片引用 chip 后直接看到可关闭的悬浮照片卡片。

**Architecture:** 在参与者页增加一个固定定位的 Popover 挂载节点，由 `participant.js` 复用当前面板的照片数据渲染、定位和关闭卡片。下方照片网格与现有 lightbox 保持独立，卡片中的照片可进入 lightbox。

**Tech Stack:** 原生 JavaScript、HTML、CSS；现有 pytest + Node 语法检查；内置浏览器端到端验证。

**Spec:** `docs/superpowers/specs/2026-12-23-participant-photo-popover-design.md`

## Global Constraints

- 只修改参与者页及其测试，不改共享 Markdown 渲染、后端事件类型或其他实验界面。
- 卡片使用 `position: fixed`，不得改变回答和照片网格布局。
- 保留 `click_citation`；只有 lightbox 记录 `open_photo` / `close_photo`。
- 未经用户明确要求，不执行 Git commit。

## Review Focus

- chip 与卡片之间的短暂鼠标空隙：用延迟关闭及进入卡片取消定时器，避免预览闪退。
- 视口右侧和底部空间不足：定位后将坐标限制在 12px 视口边距内，必要时显示到 chip 上方。
- 同一 chip 重复点击：第二次点击必须关闭，不能被 document 的冒泡处理重新打开。
- 切题、结束实验或打开 lightbox：关闭旧卡片，避免残留上一张照片。
- 缺时间和地点的照片：仅渲染存在的信息，不出现 `null` 或空白占位。

---

### Task 1: 参与者照片引用悬浮卡片

**Files:**
- Modify: `web/study/participant.html`
- Modify: `web/study/participant.js`
- Modify: `web/study/study.css`
- Test: 隔离的临时参与者 session；浏览器行为证据记录在执行 ledger 中。

**Interfaces:**
- Consumes: `panels[slot].photos` 中的 `photo_id`、`thumb_url`、`url`、`time`、`location`、`cited`；现有 `openPhoto(slot, photo)` 和 `postUi(action, slot, ref)`。
- Produces: 参与者页 `#photoPopover`；`onCite(event, slot)` 改为切换对应照片卡片；现有 `openPhoto(slot, photo)` 签名不变。

- [x] **Step 1: 建立失败行为基线**

用隔离数据目录复制一个已回答的测试 session，在真实参与者页点击 `[P35]`，记录当前没有照片 Popover 的行为。通过独立临时服务验证，不向真实参与者日志写入测试事件。

- [x] **Step 2: 确认基线失败并跑既有回归**

浏览器基线预期：点击 chip 后 `role="dialog"` 元素数量为零，即新交互尚不存在。
Run: `conda run -n remiassist pytest tests/test_study_view.py tests/test_ask_markdown.py tests/test_study_api.py -q`
Expected: 既有 20 项测试通过，确认回归基线干净。

- [x] **Step 3: 添加卡片挂载节点和样式**

在 `participant.html` 的 lightbox 附近添加 `#photoPopover`，默认 `hidden`，使用非模态 `role="dialog"` 和中文可访问名称。在 `study.css` 中定义固定定位、12px 视口边距、约 320px 最大宽度、高层级、关闭按钮及缩略图样式，并保证 `[hidden]` 优先隐藏。

- [x] **Step 4: 实现卡片行为**

在 `participant.js` 中：
- 用单一状态记录当前 chip、slot、ref 和鼠标关闭定时器。
- 点击 `[P<id>]` 时记录 `click_citation`，同 chip 再次点击关闭，其他 chip 切换内容；移除滚动、高亮和自动展开逻辑。
- 卡片显示缩略图、`P<id>`、存在的时间和地点，以及带 `aria-label="关闭照片预览"` 的 `×` 按钮。
- chip 和卡片的 `mouseenter` 取消关闭，`mouseleave` 短暂延迟后关闭，以便鼠标移入卡片。
- 支持小叉、卡片外点击和 `Esc` 关闭；切题、结束、重问及打开 lightbox 前清理。
- 显示后按 chip 与卡片矩形定位，优先下方、空间不足转上方，并限制在视口内；`resize` 和捕获阶段 `scroll` 时重新定位。
- 点击卡片照片时先关闭卡片，再调用现有 `openPhoto(slot, photo)`。

- [x] **Step 5: 运行相关测试和语法检查**

Run: `conda run -n remiassist pytest tests/test_study_view.py tests/test_ask_markdown.py tests/test_study_api.py -q`
Run: `node --check web/study/participant.js`
Expected: 全部通过，无 JavaScript 语法错误。

- [x] **Step 6: 浏览器验证原始场景**

用现有参与者 session 或测试 session 打开 `/study/s/<session_id>`，在回答中实际点击照片 chip，确认：卡片悬浮且布局不移动；同 chip、移出、小叉和 `Esc` 可关闭；切换 chip 更新照片；边缘 chip 不溢出；点击照片进入大图。检查控制台无错误。

- [x] **Step 7: 检查最终改动**

Run: `git status --short`
Expected: 仅本任务文件和已批准的设计/计划文档是本次新增改动；保留工作区原有改动，不生成临时验收文件。
