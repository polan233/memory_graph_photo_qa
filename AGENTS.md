# memory_graph_experiment — Agent 指南

本文档给在本仓工作的 Cursor Agent。细节以源码和 `.claude/wikis/local-memory_graph_experiment/` 为准。不要回 PersonalizedMemoryAgemt 或 OmniQuery 改实验行为。

## 项目概览

本仓是记忆图谱实验（包名 `mgx`）：本地照片入库、人脸、VLM、构图、知识挖掘、自然语言检索，以及一套独立的 OmniQuery 滑窗 baseline。它用来和图谱方法对照，不是 RemiMate 的生产后端。

两个名字容易混：

| 名字 | 代码 | 写入 | `knowledge_type` |
| --- | --- | --- | --- |
| 图谱滑窗知识 | `mgx/mining/knowledge/baseline.py` | `graph.db` | `baseline` |
| OmniQuery baseline | `mgx/baseline/` | `data/runs/<run_id>/baseline.db` | `omniquery` |

`mgx/retrieve/baseline.py` 只是未实现占位，两条都不是。

阶段口径：Memory graph 是「信息提取 → 图谱构建 → 知识挖掘」，Baseline 是「信息提取 → 知识挖掘」。画面语义只在图谱的 `vlm_semantics` 阶段提取一次，写进 `cache/vlm/<photo_id>.json`，baseline 直接读这份缓存。

## 和另外两个仓库的关系

- `/Users/polan/PersonalizedMemoryAgemt`：生产后端，只读参考。本仓的 `address_edge` 已按用户要求迁了生产仓的行政区层级权重（`mgx/graph/address_similarity.py`），算在统一行政区字典（`mgx/photo_io/admin_schema.py`）上，高德与离线来源同一套计算；两端任一没有行政区时退回 `location.full` 文本相似度。国家不同记 0，同国不同省记国家级 0.25。离线来源的层级按高德口径映射（state→province、county→city、district 空、最近居民点→township）。统一口径：district 只放行政区，township 放离线的最近居民点。唯一特例是东京都按直辖市对待（state 为 Tokyo 时 city=东京都、district=county），得到东京都/东京都/文京区/汤岛。地名再经文本模型逐级译成简体中文（不调整层级），所以高德与离线结果可以直接比较。相似度里两端都为空的级跳过、继续往下比。township 是最近居民点、上级跟着它走，层级是近似的。
- `/Users/polan/OmniQuery`：baseline 的 prompt 与滑窗来源。本仓已经删掉 theme tag 和 composite 的 `theme`。不要再从那边拷 theme。

禁止 `from memory_agent.*`、`from src.*`、`from visualize.*`。

## 技术栈

| 类别 | 选型 |
| --- | --- |
| 语言 | Python 3.12 |
| 环境 | conda `remiassist`（Python 命令用这个环境） |
| Web | Flask，`scripts/run_server.py --port 5050` |
| 数据 | 每个 run 一个目录：`run.db`、`graph.db`、可选 `baseline.db` |
| 视觉/文本 | DashScope。VLM 默认 `deepseek-v4.1-flash`，OCR 默认 `qwen-vl-ocr` |
| 人脸 | InsightFace |
| Pattern agent | claude-agent-sdk → DeepSeek，需要本机 `claude` CLI |
| 逆地理 | 高德（`AMAP_WEB_KEY`，WGS84 转 GCJ-02）→ 离线 `reverse_geocode`；离线地名经文本模型译成简体中文（缓存 `cache/geo_names_zh.json`，罗马字留在 `name_en`），各来源同一语言 |

## 仓库结构

```
memory_graph_experiment/
├── mgx/photo_io/     # 扫描、EXIF、高德、run.db
├── mgx/pipeline/     # ingest → face → VLM → build → mining
├── mgx/graph/        # graph.db、边、viz
├── mgx/mining/       # 巩固、三阶段 pattern、图谱滑窗知识
├── mgx/baseline/     # OmniQuery baseline
├── mgx/retrieve/     # NL 检索
├── mgx/ask/          # 照片问答：拆解、两种检索、共用回答、日志
├── mgx/study/        # 参与者实验：session 日志、单盲视图、导出
├── mgx/vlm/ mgx/media/ mgx/llm.py mgx/api/
├── scripts/ web/ tests/
└── .claude/wikis/local-memory_graph_experiment/
```

## 先读的文档

| 文档 | 内容 |
| --- | --- |
| `.claude/wikis/local-memory_graph_experiment/overview.md` | 架构总览 |
| `systems/photo-ingest.md` | EXIF、高德、统一行政区字典 |
| `systems/memory-graph.md` | 边，含地点边的行政区层级权重 |
| `systems/knowledge-mining.md` | pattern 与 `knowledge_type='baseline'` |
| `systems/omniquery-baseline.md` | `baseline.db` |
| `traces/ingest-to-graph.md` | 从目录到图 |
| `traces/omniquery-baseline-run.md` | 对照实验怎么跑 |
| `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md` | 问答对照的设计 |

## 本机参与者工作流

- 共享 skill 正文：`.agents/skills/mgx-local-participant/SKILL.md`，由 Codex 和 DeepSeek Harness（DSH）原生发现；Claude Code 入口为 `.claude/skills/mgx-local-participant/SKILL.md`，Kimi Code 入口为 `.kimi-code/skills/mgx-local-participant/SKILL.md`。两个入口只引用共享正文，修改规则时只改 `.agents` 版本。
- 参与者话术统一放在 `docs/participant_local/agent_script.md`，修改话术时同步共享 skill 中的交互约束。
- 研究者 prompt 和直接 SK 使用 `docs/participant_local/*.local.md`、`*.local.env`，只保留在本地，不提交。
- 统一命令入口：`python scripts/participant_workflow.py --participant-id <id> doctor`，随后按共享 skill 执行 `photos`、`authorize-processing --yes`、`run --resume`、`session create`、`export verify` 与 `cleanup`。
- superpowers spec 与 plan 留在本地忽略的 `docs/superpowers/`，不要为了分发把它们移入可提交目录。

## 本地开发

```bash
conda activate remiassist
cd /Users/polan/memory_graph_experiment
pip install -e .
cp .env.example .env
```

默认照片在 `/Volumes/Dockcase 2t/long-photo`。盘没挂载就不要跑验收。

```bash
python scripts/ingest_photos.py --photo-dir "/Volumes/Dockcase 2t/long-photo" --limit 5 --seed 42
python scripts/run_server.py --port 5050
conda run -n remiassist pytest tests/ -q
```

离线单测加 `MGX_SKIP_EMBEDDING=1`。

模型调用用线程并发，`MGX_CONCURRENCY` 控制每个线程池的 worker 数（默认 8，设 1 退回顺序执行）。入库、VLM、打标签、图谱滑窗知识、OmniQuery 每窗口调用都走 `mgx/concurrency.py` 的 `thread_map`，结果按输入顺序返回。入库例外：worker 数由 `MGX_INGEST_CONCURRENCY`（默认 3）单独控制，因为每张照片都调高德逆地理，高德 key 的 QPS 上限通常很低。Ask 的回答照片批次也走 `thread_map`，每栏 worker 由 `MGX_ASK_ANSWER_BATCH_CONCURRENCY` 单独控制（默认 2，设 1 串行），汇总等待全部批次。SQLite 读写都留在调用线程，人脸检测仍是顺序执行。

新 run 入库时按 manifest 顺序做视觉近重复去重：照片与已保留代表图的 embedding 余弦相似度 ≥0.9 时跳过，每组连拍/近重复只保留最早的代表图进入 run.db、过滤后的 manifest 及后续 Memory Graph 和 OmniQuery baseline。没有向量的照片保留，源图片不删除；`dedup.json` 和 manifest 的 `deduplication` 字段记录审计信息。已有 run 不自动迁移。

OmniQuery baseline 不调用视觉模型。先跑完流水线的 `vlm_semantics`，再：

```bash
python scripts/run_omniquery_baseline.py --run-id <run_id> --info-only --limit 1
```

照片经重复信息提取仍有 `cache/vlm/` 字段缺失时，可能由模型内容过滤导致；baseline 将缺失文本字段按 `""`、缺失列表字段按 `[]` 写入并继续，已成功字段保留，不再因缺字段阻断运行。

大 run 第一次提问前先跑 `python scripts/build_ask_index.py --run-id <run_id>`（1068 张约 27 分钟）。之后在 Web 的 Ask 页签提问（回答按 Markdown 渲染，`[P..]`/`[K..]` 为引用芯片，见 `web/markdown.js`），或调用 `POST /api/runs/<run_id>/ask`。参与者实验从 `/study/admin` 开始。

照片信息提取是四次 VLM 调用：共享四字段（`caption`、`activity`、`fuzzy_time`、`fuzzy_location`）、`objects`、`environment` 用 `MGX_VLM_MODEL`（默认 `deepseek-v4.1-flash`），OCR 用 `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`）。前三次的 prompt 固定中文；OCR 用百炼内置「通用文字识别」的英文 prompt，回复是纯文本，按行拆成 `text_blocks`。不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`。

2026-10-14 在本账号上探测过：`qwen3.8-max` 可用，支持图片输入。`qwen-vl-ocr` 用自定义 JSON prompt 时输出退化，换成内置文字识别 prompt 后 3 张测试图都识别完整，所以默认仍是 `qwen-vl-ocr`。

## 数据约定

- `data/runs/<run_id>/run.db`：照片与人脸
- `graph.db`：节点、边、`akb_knowledge`（pattern 与图谱 baseline）；新增 `knowledge_embeddings` 表，以及 `environment`、`ocr` 两种 `context_text_units`
- `baseline.db`：OmniQuery 的 `photo_info`、`composite_contexts`、`akb_knowledge`；新增 `photo_field_embeddings`、`knowledge_embeddings`
- 每次提问追加 `data/runs/<run_id>/ask_log.jsonl`，左右分配看 `mgx/ask/log.py` 的 `assign_slots`；实验 session 由 `mgx/study/assign.py` 传入 `slots`
- 参与者实验日志 `data/study_sessions/<session_id>.jsonl`，只追加，是打分表和回放的唯一来源
- `progress.json` 用临时文件替换，不要直接截断写
- 不要提交 `.env`、`*.db`、`data/runs/*/`、`outputs/` 里除验收报告以外的文件

## 代码约定

1. 只改任务相关文件。匹配现有的 `mgx.*` 布局。
2. 不要为了少写两行去加空的 try/except。已有流水线里为了不阻断后续阶段而捕获的异常，保持原样。
3. 地点相关的计算（边、挖掘维度、时段命名、证据、检索）只读统一行政区字典的键，不按来源分支，也不要顺手塞进 baseline。
4. 工作区里可能还有未提交的高德文件（`mgx/photo_io/amap_regeo.py`、`exif_meta.py`、`requirements.txt` 等）。提交时分开，不要跟无关实验改动打在一起。
5. 问答的两种检索互不读对方的库；图谱侧可读统一行政区字典，baseline 侧只用文本。整个问答只有 `mgx/ask/service.py` 每栏入口一处异常捕获。

## 下一步

目标是用两种记忆方法做个人照片的检索对话，并让人比较效果。详见 `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`。

1. 已完成。记忆提取与知识挖掘走 memory graph（`graph.db`）和 OmniQuery baseline（`baseline.db`）两条路径。见 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md` 与 `outputs/ask_e2e_report.md`。
2. 已完成。两条路径都已接入问答：用户用自然语言问自己的照片，各自按检索到的记忆作答。见 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md` 与 `outputs/ask_e2e_report.md`。
3. 未做。比较两种方法的记忆检索性能。
4. 已完成。参与者单盲打分：`/study/admin` 建 session，参与者在 `/study/s/<session_id>` 提问并给两份回答打 UPA、UPC 和偏好，日志在 `data/study_sessions/`，可导出和回放。见 `docs/superpowers/specs/2026-11-11-study-session-design.md`。

做第 3 步之前先写 spec，指标在 spec 里定好再动界面。不要把生产仓的 RemiMate 对话直接搬进来，也不要在打分界面还没设计时改图谱边或 baseline 表。
