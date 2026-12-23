# 进度

## 当前问题

《毕业论文第一部分实验计划》已写入 Google Doc 并持续同步：https://docs.google.com/document/d/1YsyNZK40WJyN_CkYCtRAICqPT2QrM4c1GJN7BJ5dC_M/edit 。本地 `PURPOSE.md`、`FRAMING.md`、`EXPERIMENT_PLAN.md` 已按海报和 Google Doc 更新为 RQ2 两轴编码、RQ3 纯日志、RQ4 开放编码与抽象层级。参与者导出最小集见 `research/PARTICIPANT_DATA_ARCHIVE.md`，后续按当前方案冻结编码本、双人编码流程和系统参数。

## 已完成

- 两条流水线可对同一批照片做问答：图谱（字段检索、边扩展、`pattern` 与图谱滑窗知识）与 OmniQuery baseline（字段检索、`omniquery` 知识）。感知层共用 `cache/vlm/`。
- 参与者页已实现单盲双栏、UPA/UPC/偏好、`rule_outcome`、session 日志与导出。规格：`docs/superpowers/specs/2026-11-11-study-session-design.md`。
- 2026-12-03：对照 OmniQuery 用户评测（arXiv:2409.08250，第 7–8 节）和本仓实现，写出实验方案草稿，放在 `research/DRAFTS.md`。

## 进行中

- 按 Google Doc 与招募海报冻结正式实验方案、双人编码流程、日志字段和系统参数。参与者招募要求统一为约 1000–2000 张照片、时间跨度至少三个月，会话约 60 分钟，末尾为 Debrief / QA。
- 参与者数据导出按 `research/PARTICIPANT_DATA_ARCHIVE.md` 执行：支持 RQ1–RQ4 重算和离线回放，排除会后编码产物、完整数据库、矩阵和原图。

## 下一步

- 参与者结束 Ask 后自动生成最小导出 ZIP 已实现并验收：保存到 `data/study_exports/participants/<participant_id>/participant_export.zip`，结束页可下载；管理员结束不自动生成。全量 544 passed，真实 `yrd-pilot` 包通过哈希、盲法、知识文本和回放检查。
- 后续仅需补充 `analyze_rq3.py` 从 `photo_metadata.csv` 读取的离线适配；正式参与者开始前核对冻结版本与导出规范，之后不再修改分析计划。

## 最近更新

- 2026-12-23：四类 pilot 参与者最小导出包已生成并校验，位于 `data/study_exports/participants/{mydtest,wxxtest,yrdtest,polantest}/participant_export.zip`。polan 包含 112158 与 120949 两个有效 session，误选 111501 未打包；额外生成的 pilot01 包已删除。全量 545 passed。

- 2026-12-23：polan 已加入 pilot 名单，完成 14 题自由提问（13 道有效、1 道跳过），另保留 5 题早期练习；误选 mydtest 的 `polan-20261223-111501` 单独排除。当前实验已取消参与者知识打分，知识开放编码不属于参与者评分。本次核查未找到此前记录的 `data/study_exports/pilot_participants/` 目录，参与者导出按 `research/PARTICIPANT_DATA_ARCHIVE.md` 重新生成并验收。

- 2026-12-22：实验计划与 pilot 数据已沉淀到 Google Doc（`1YsyNZK40WJyN_CkYCtRAICqPT2QrM4c1GJN7BJ5dC_M`），Drive 回读纯文本 334 行、PDF 10 页，排版与关键数据验证通过。

- 2026-12-22：RQ4 抽象层级探索：完整图谱混合样本的 L3/L4 知识比例为 65%/55%/72.5%，OmniQuery 为 10%/20%/12.5%；高层内容主题覆盖 12/14/13 对 7/10/11。RQ2 建议两轴编码。详见 `research/LOG.md` 同日条目。

- 2026-12-22：完成三次 pilot 的四 RQ 探索分析。RQ3 纯日志显示 39/45 题发生联想、24/45 题有联想独有引用；有无独有引用的题目 ΔUPA/ΔUPC 方向在三人一致。RQ4 完成 360 条开放编码，码本与过程在 `research/knowledge_coding/`，详见 `research/LOG.md` 同日条目。

- 2026-12-22：补齐 mydtest pilot：13 道有效题，图谱/滑窗 UPA 4.00/3.46、UPC 4.08/3.69，规则胜 7/4/2/0。三次 pilot 共 42 道有效题，配置与题型不同，不合并推断。RQ4 开放编码方案讨论中，详见 `research/LOG.md` 同日条目。

- 2026-12-18：实验流程修订为自由提问 → 休息 → 知识打分（人物命名作为前置）→ 访谈，移除情境提示；RQ4 保留独立符合评分与知识回放。

- 2026-12-18：后续新 run 已接入 0.9 视觉近重复去重，manifest、`run.db`、Memory Graph 与 OmniQuery baseline 只保留各组代表图；`dedup.json` 记录审计。全量 542 passed，yrdtest 只读复算 1479 保留/317 判重。已有 run 不迁移。

- 2026-12-18：核查照片 embedding 去重：当前实验入库只计算向量并建 `vision_edge`，没有接入原预处理的相似删图；yrdtest 1796 向量齐全，按默认 0.95 复算会删 99 张。拍立得翻拍低于阈值，事件级去重仍需另做。

- 2026-12-18：完成 yrdtest 原图 good/bad case 审阅，确认人物识别断链、拍立得翻拍重复证据、事件计数与回答日期保真问题；详见 `data/study_exports/yrdtest_pilot/case_review.md`。

- 2026-12-18：yrdtest 远程 pilot（14 提交/2 跳过）已拉回并完成回放与描述分析。图谱/滑窗 UPA 4.07/3.71、UPC 4.14/3.79；回放 `data/study_exports/yrd-pilot-qa-researcher.html`，汇总 `data/study_exports/yrdtest_pilot/pilot_summary.md`。n=1，不作推断。

- 2026-12-16：Ask 完整候选最终采用 Qwen 96 张/批、每栏并发 2；29 题实测关键路径平均 6.52s、p50 5.33s、p90 11.24s，照片序列与批次完整性无回退。DeepSeek 与混合模型对照见 `outputs/ask_latency_regression.md` 和 `research/LOG.md` 同日条目。

- 2026-12-16：完成 wxxtest 逐题回答审阅。图谱胜在扩展照片补充关键证据与覆盖，低分集中在人物误认、场景过度归纳、聚合遗漏和时间错误；详见 `research/LOG.md` 同日条目。

- 2026-12-14：wxxtest 远程 pilot（15 提交/1 跳过）日志已拉回并跑描述分析，见 `data/study_exports/wxxtest_pilot/pilot_summary.md` 与 `research/LOG.md` 同日条目。n=1，不作推断。

- 2026-12-03：研究问题改为用户的四条。RQ3 改为两边对比指标加图谱自身统计；不加相关判断网格。人物边始终可用的方法改动待定约束。「联想」已写出文献依据、计算定义（种子 → 一步扩散 → 激活叠加）和分层（新增同一经历 / 跨经历），待确认；纯联想 / 补位需补日志。
