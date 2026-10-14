# QwenEngine

## Purpose

DashScope 的 OpenAI 兼容客户端，外加把模型输出收成 JSON 的辅助函数。照片信息提取、OmniQuery baseline 滑窗和文本向量各自还有一层封装，不要混用默认模型名。

## Interface

- `QwenEngine`（`mgx/llm.py:23`）：构造时读 `DASHSCOPE_API_KEY`。`generate` 可带一张或多张 data URL
- `invoke_engine_json`（同文件 `:83`）：返回 `{"json": ..., "raw": ...}`，固定间隔重试 3 次。内容审核类错误是 `NonRetryableModelError`，不重试。两边的滑窗知识、标签合并确认等文本调用在用
- `invoke_json_with_backoff`（同文件 `:114`）：返回解析后的 JSON，失败返回 `None`。指数退避从 1 秒起翻倍，单次上限 60 秒，最多 10 次，内容审核错误不重试。四次提取和打标签都走它
- `embed_texts`（`mgx/graph/common.py:46`）：文本向量。`MGX_SKIP_EMBEDDING=1` 时不请求网络
- `extract_missing`（`mgx/vlm/extractor.py:72`）：照片信息提取，只跑缓存里缺字段的调用。共享四字段、objects、environment 用 `MGX_VLM_MODEL`（默认 `qwen3.8-max`），OCR 用 `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`）。失败的调用不写字段
- 打标签（`mgx/mining/tagging.py`）：`MGX_VLM_MODEL` 的纯文本调用

OmniQuery baseline 不调用视觉模型，CLI 只包一层 `invoke_text`，模型名来自 `TOPIC_TEXT_MODEL`（默认 `qwen3-max`）。不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`。

## 模型可用性

2026-10-14 用 2 张本地图在本账号上探测：

- `qwen3.8-max` 可用，支持图片输入，共享字段、objects、OCR 三个 prompt 都返回合法 JSON
- `qwen-vl-ocr` 能调用，但 JSON 输出不完整或退化（一张漏掉全部文字，柱状图那张输出大量空字符串、被截断、解析失败），改成纯文本 prompt 也只认出部分文字。同两张图 `qwen3.8-max` 认得完整

`MGX_OCR_MODEL` 默认是否改成 `qwen3.8-max` 等用户决定，代码默认仍是 `qwen-vl-ocr`。

## File Locations

- `mgx/llm.py`
- `mgx/graph/common.py`
- `mgx/vlm/extractor.py`
- `mgx/vlm/prompts.py`
- `mgx/mining/tagging.py`
