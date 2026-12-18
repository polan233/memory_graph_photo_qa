# Pilot Independent QA Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在远端 pilot 环境部署 `yrdtest`，明确每次问答独立，并完成真实问答、日志和干净 session 验收。

**Architecture:** 沿用现有 Flask/Gunicorn/Nginx 与参与者实验流程。页面只增加提示文案；部署脚本通过 `MGX_PILOT_RUN_ID` 选择 run，保留远端现有配置文件，同步数据库、矩阵和 JPEG 缓存后重启服务。

**Tech Stack:** Flask、原生 HTML/JavaScript/CSS、SQLite、rsync、SSH、systemd、Nginx、pytest。

**Spec:** `docs/superpowers/specs/2026-11-11-study-session-design.md`

## Global Constraints

- 不支持多轮对话，每次问答独立。
- 不修改拆解、检索、回答提示词、图谱边或 baseline 表结构。
- 参与者页面保持单盲，不暴露方法名。
- 不读取、复制或传输本地 `.env`；远端现有配置只检查存在性。
- 最终 session 必须只有 `session_created`，实际测试使用独立 smoke session。

## Review Focus

- 部署到错误 run：部署后 `/api/study/runs` 必须确认 `yrdtest` 可用，smoke 日志必须记录目标 run。
- 参与者误解上下文：说明页和提问区都显示独立问答提示，主 Ask 页同样显示。
- 远端照片路径失效：真实问答返回照片后，逐个抽样请求媒体 URL 并确认 HTTP 200。
- 测试污染最终 session：最终 URL 对应日志只有一条创建事件，状态为 `created`。
- 部署影响其他站点：部署脚本自带 lifestorybook、remiassist 和 admin 阻断检查必须全部通过。

---

### Task 1: 独立问答提示与部署参数

**Files:**
- Modify: `web/index.html`
- Modify: `web/study/participant.js`
- Modify: `scripts/deploy_pilot_remote.sh`

**Interfaces:**
- Produces: `MGX_PILOT_RUN_ID` 环境变量；默认仍为 `46f745aa-f900-4029-ad05-84d5f080c838`。
- Produces: 页面文案“本页不支持多轮对话，每次问答相互独立”。

- [ ] 在主 Ask 页、参与者说明页和提问区加入相同含义的提示。
- [ ] 部署脚本从 `MGX_PILOT_RUN_ID` 读取 run，并同步该 run 的数据库、矩阵与 JPEG。
- [ ] 删除本地 `.env` 上传和远端密钥重建步骤，改为检查远端配置存在。
- [ ] 运行 `bash -n scripts/deploy_pilot_remote.sh` 与完整离线测试。

### Task 2: 部署与远端真实验收

**Files:**
- Verify: 远端 `/opt/mgx-pilot`
- Verify: `data/study_sessions/<smoke-session>.jsonl`

**Interfaces:**
- Consumes: Task 1 的 `MGX_PILOT_RUN_ID`。
- Produces: 可公开访问的参与者页面和已验证的数据记录链路。

- [ ] 使用 `MGX_PILOT_RUN_ID=9c54f47f-34b0-471d-a8cb-791ee291e895` 执行部署。
- [ ] 检查公网健康接口、独立问答文案和其他站点状态。
- [ ] 通过远端本机管理接口创建 `pilot-smoke` session，开始、提问、提交评分并结束。
- [ ] 确认事件日志包含创建、开始、提问、回答、评分、提交和结束，且两种方法均无错误。
- [ ] 请求至少一张回答照片的公网媒体 URL，确认 HTTP 200。

### Task 3: 干净 pilot session

**Files:**
- Verify: `data/study_sessions/<final-session>.jsonl`

**Interfaces:**
- Produces: 最终参与者 URL。

- [ ] 创建独立参与者 ID 的最终 session，阶段使用 `free`。
- [ ] 读取视图和原始日志，确认状态 `created`、无题目且只有 `session_created`。
- [ ] 在侧面浏览器打开最终 URL，确认说明页与独立问答提示可见。
