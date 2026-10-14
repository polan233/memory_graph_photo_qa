# QwenEngine

## Purpose

DashScope 的 OpenAI 兼容客户端，外加一个把模型输出收成 JSON 的辅助函数。图谱 VLM、OmniQuery baseline 和文本向量各自还有一层封装，不要混用默认模型名。

## Interface

- `QwenEngine`（`mgx/llm.py:23`）：构造时读 `DASHSCOPE_API_KEY`。`generate` 可带一张或多张 data URL
- `invoke_engine_json`：返回 `{"json": ..., "raw": ...}`。内容审核类错误是 `NonRetryableModelError`，不重试
- `embed_texts`（`mgx/graph/common.py:46`）：文本向量。`MGX_SKIP_EMBEDDING=1` 时不请求网络
- `extract_for_photo`（`mgx/vlm/extractor.py:94`）：图谱流水线的一次 VLM，默认模型 `qwen3.7-plus`，失败返回空语义

OmniQuery baseline 的 CLI 自己包一层 `invoke_info` / `invoke_text`，模型名来自 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`、`TOPIC_TEXT_MODEL`。

## File Locations

- `mgx/llm.py`
- `mgx/graph/common.py`
- `mgx/vlm/extractor.py`
- `mgx/vlm/prompts.py`
