# 进度

## 当前问题

四条研究问题已按用户原话采纳。RQ3 的 segment_gain、nonlocal_cited、cues 已重新定义，等用户确认公式。对照表在 `research/DRAFTS.md`（2026-12-03 — 四条研究问题与指标）。方案仍未冻结。

## 已完成

- 两条流水线可对同一批照片做问答：图谱（字段检索、边扩展、`pattern` 与图谱滑窗知识）与 OmniQuery baseline（字段检索、`omniquery` 知识）。感知层共用 `cache/vlm/`。
- 参与者页已实现单盲双栏、UPA/UPC/偏好、`rule_outcome`、session 日志与导出。规格：`docs/superpowers/specs/2026-11-11-study-session-design.md`。
- 2026-12-03：对照 OmniQuery 用户评测（arXiv:2409.08250，第 7–8 节）和本仓实现，写出实验方案草稿，放在 `research/DRAFTS.md`。

## 进行中

- 2026-12-03：RQ 与指标已确认并写入 `FRAMING.md`。实验方案（参与者、准备、会话、知识打分、编码、分析、开发项、试点、冻结）已起草到 `research/DRAFTS.md`「实验方案」，待确认。

- 用户确定的四条研究问题已写入草稿表。RQ3 指标公式尚未经用户确认，故未写入 `FRAMING.md`。
- 已口头确认、尚未写入 `FRAMING.md`：滑窗单位不改；图谱臂保留滑窗知识作补充；150 字留到试点。

- 2026-12-03：方案定稿后的实现差距写入 `research/IMPLEMENTATION_GAPS.md`，供新 agent 开发。阻塞决定 D1–D4 待用户定。

- 2026-12-03：研究方案落盘：`PURPOSE.md`、`FRAMING.md`、`EXPERIMENT_PLAN.md`。交接清单新增 G9 问答回放 HTML、G10 知识回放 HTML。

- 2026-12-03：实验平台 G1–G12 全部实现并验收，全量测试 449 passed。剩余：是否安装 statsmodels；在真实 run 上重跑挖掘以验证去工程词（付费）；试点。

## 下一步

- D1–D4 已定，工作区已提交干净。按 `research/IMPLEMENTATION_GAPS.md` 的顺序由新 agent 实现实验平台（G1–G12），每项先写 spec。
- 平台完成后做试点，按 `EXPERIMENT_PLAN.md` 第 11 节修订，再冻结。

## 最近更新

- 2026-12-03：研究问题改为用户的四条。RQ3 改为两边对比指标加图谱自身统计；不加相关判断网格。人物边始终可用的方法改动待定约束。「联想」已写出文献依据、计算定义（种子 → 一步扩散 → 激活叠加）和分层（新增同一经历 / 跨经历），待确认；纯联想 / 补位需补日志。
