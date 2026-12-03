# Overview

`memory_graph_experiment`（包名 `mgx`）是记忆图谱实验仓：本地照片入库、人脸与 VLM、构图、知识挖掘、自然语言检索，外加一套独立的 OmniQuery 滑窗 baseline。它从 Personalized Memory Agent 与 OmniQuery 抽出可对照的实验路径，不依赖 `memory_agent` 或 OmniQuery 的 `src`。后续实验改动在本仓进行。

## Architecture

一次实验是一个 `run_id`，目录在 `data/runs/<run_id>/`。照片元数据进 `run.db`，记忆图谱进 `graph.db`。OmniQuery baseline 另写 `baseline.db`，不读写 `graph.db`。

图谱方法的阶段是「信息提取 → 图谱构建 → 知识挖掘」：扫描照片 → EXIF/高德 → JPEG 缓存 → 人脸 → 四次 VLM 写 `cache/vlm/` → 构图与边 → 打标签、巩固与三阶段 pattern → 图谱自己的滑窗知识（`knowledge_type='baseline'`）。OmniQuery baseline 是「信息提取 → 知识挖掘」：不调用视觉模型，时间与地址从 `run.db` 拷贝，画面语义读图谱的 `cache/vlm/`，再做滑窗推理，结果只在 `baseline.db`。所以跑 baseline 前要先跑完图谱的 `vlm_semantics`。

## Key Systems

- [照片入库](systems/photo-ingest.md)：扫描、manifest、EXIF、高德逆地理、`run.db`
- [流水线](systems/pipeline.md)：ingest → face → VLM → build → mining，进度写 `progress.json`
- [记忆图谱](systems/memory-graph.md)：`graph.db` 节点与边；地点边按统一行政区字典的层级加权，没有行政区时退回地址全文向量
- [知识挖掘](systems/knowledge-mining.md)：time/location/event 标签、巩固、Stable/Contextual/Evolving、`knowledge_type='baseline'`
- [OmniQuery baseline](systems/omniquery-baseline.md)：读图谱 VLM 缓存 + 滑窗，写入 `baseline.db`
- [检索](systems/retrieval.md)：自然语言检索照片（Retrieve 页签，不是问答）
- [照片问答](systems/photo-qa.md)：一次提问，图谱和 baseline 各自检索并作答，左右并排
- [Web API](systems/web-api.md)：Flask UI，默认端口 5050，含 Ask 页签
- [对照对话与打分](systems/evaluation-dialogue.md)：问答已实现。打分、单盲和检索指标还没做

## Technology Stack

- Python 3.12，conda 环境 `remiassist`
- Flask 3、SQLite WAL
- DashScope / OpenAI 兼容接口：VLM 默认 `qwen3.8-max`（`MGX_VLM_MODEL`），OCR 默认 `qwen-vl-ocr`（`MGX_OCR_MODEL`）；文本 embedding 走 `embed_texts`
- InsightFace + onnxruntime 做人脸
- claude-agent-sdk，经 `ANTHROPIC_*` 转到 DeepSeek，需要本机 `claude` CLI
- 高德 Web 逆地理：`AMAP_WEB_KEY`，WGS84 转 GCJ-02 后请求 regeo

## Directory Structure

```
memory_graph_experiment/
├── mgx/
│   ├── photo_io/     # 扫描、EXIF、高德、run.db、JPEG
│   ├── pipeline/     # 阶段调度与 face/VLM
│   ├── graph/        # schema、边、viz
│   ├── mining/       # 巩固、三阶段 pattern、图谱 baseline 知识
│   ├── baseline/     # OmniQuery baseline（独立于 mining/knowledge/baseline.py）
│   ├── retrieve/     # NL 检索
│   ├── ask/          # 照片问答：拆解、两种检索、共用回答、日志
│   ├── vlm/ media/ llm.py api/
├── scripts/          # ingest、build_graph、run_mining、run_omniquery_baseline、build_ask_index、run_server
├── web/              # 单页 UI；回答用 web/vendor 里的 marked 与 DOMPurify
├── tests/
└── data/runs/<run_id>/
```

## Getting Started

入口命令在根目录 [README.md](../../../README.md)。Agent 约束在 [AGENTS.md](../../../AGENTS.md)。

- 配置：`mgx/config.py` 读取 `.env`，数据根目录 `MGX_DATA_ROOT`（默认 `data`）
- 服务：`python scripts/run_server.py --port 5050`
- 测试：`conda run -n remiassist pytest tests/ -q`，离线向量设 `MGX_SKIP_EMBEDDING=1`
- 默认照片目录：`/Volumes/Dockcase 2t/long-photo`（磁盘未挂载则入库失败）

## Design Patterns

- 每个 run 自包含：manifest、`run.db`、`graph.db`、缓存、报告互不共享用户表
- 流水线阶段在调用时解析，测试可以 monkeypatch `mgx.pipeline.runner` 上的函数
- 图谱挖掘失败不阻断整条 pipeline 的记录方式：baseline 知识挖掘异常被吞掉并写入 `error` 字段；三阶段 pattern 各自 try/except
- OmniQuery baseline 的 LLM 由调用方注入，测试不打网络
- 四次提取和打标签的模型调用都走 `invoke_json_with_backoff`：指数退避，最多 10 次，失败的调用不写字段，下次补抽

## External Dependencies

- DashScope：`DASHSCOPE_API_KEY`，可选 `DASHSCOPE_BASE_URL`
- 高德：`AMAP_WEB_KEY`，`AMAP_REGEO_RADIUS` 默认 1000
- DeepSeek（pattern agent）：`ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL`
- Dockcase 移动盘上的 long-photo 数据集

## Security Considerations

`.env`、`*.db`、`data/runs/*/` 不入库。不要把 API key 写进 wiki、测试输出或提交说明。
