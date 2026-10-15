# QwenEngine

## Purpose

DashScope 的 OpenAI 兼容客户端，外加把模型输出收成 JSON 的辅助函数。照片信息提取、OmniQuery baseline 滑窗和文本向量各自还有一层封装，不要混用默认模型名。

## Interface

- `QwenEngine`（`mgx/llm.py:23`）：构造时读 `DASHSCOPE_API_KEY`。`generate` 可带一张或多张 data URL
- `invoke_engine_json`（同文件 `:84`）：返回 `{"json": ..., "raw": ...}`，固定间隔重试 3 次。内容审核类错误是 `NonRetryableModelError`，不重试。两边的滑窗知识、标签合并确认等文本调用在用
- `invoke_json_with_backoff`（同文件 `:145`）：返回解析后的 JSON，失败返回 `None`。指数退避从 1 秒起翻倍，单次上限 60 秒，累计等待上限 60 秒，最多 10 次，内容审核错误和 400/401/403/404 不重试。前三次提取和打标签走它
- `invoke_text_with_backoff`（同文件 `:162`）：同一套重试规则（共用 `_invoke_with_backoff`），返回第一次成功调用的原始回复，空字符串也算成功。OCR 走它
- `embed_texts`（`mgx/graph/common.py:46`）：文本向量。`MGX_SKIP_EMBEDDING=1` 时不请求网络
- `extract_missing`（`mgx/vlm/extractor.py:78`）：照片信息提取，只跑缓存里缺字段的调用，这几次调用并发发出，结果按 `GROUP_FIELDS` 顺序合并。共享四字段、objects、environment 用 `MGX_VLM_MODEL`（默认 `qwen3.8-max`），OCR 用 `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`）。OCR 的纯文本回复由 `ocr_fields` 按行拆成 `text_blocks`、`all_text`。失败的调用不写字段
- 打标签（`mgx/mining/tagging.py`）：`MGX_VLM_MODEL` 的纯文本调用

OmniQuery baseline 不调用视觉模型，CLI 只包一层 `invoke_text`，模型名来自 `TOPIC_TEXT_MODEL`（默认 `qwen3.8-max`，`mgx.llm.topic_text_model()`；`qwen3-max` 在本账号返回 404）。不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`。

## 模型可用性

2026-10-14 用 2 张本地图在本账号上探测：

- `qwen3.8-max` 可用，支持图片输入，共享字段、objects、OCR 三个 prompt 都返回合法 JSON
- `qwen-vl-ocr` 能调用，但自定义 JSON prompt 的输出不完整或退化（一张漏掉全部文字，柱状图那张输出大量空字符串、被截断、解析失败）。同两张图 `qwen3.8-max` 认得完整

之后 OCR 改用百炼内置的通用文字识别 prompt（`Please output only the text content from the image without any additional descriptions or formatting.`），`qwen-vl-ocr` 在 3 张测试图上识别完整。`MGX_OCR_MODEL` 默认仍是 `qwen-vl-ocr`。

## File Locations

- `mgx/llm.py`
- `mgx/graph/common.py`
- `mgx/vlm/extractor.py`
- `mgx/vlm/prompts.py`
- `mgx/mining/tagging.py`
