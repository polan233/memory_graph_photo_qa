"""Minimal DashScope (OpenAI-compatible) text/VL engine with JSON-output helper."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


class NonRetryableModelError(RuntimeError):
    """Model error that should not be retried (e.g. content filter)."""


def _is_content_filter_error(err: Exception) -> bool:
    msg = str(err).lower()
    return "data_inspection_failed" in msg or "inappropriate content" in msg or "content filter" in msg


def topic_text_model() -> str:
    return os.getenv("TOPIC_TEXT_MODEL", "deepseek-v4-pro")


class QwenEngine:
    def __init__(self, model_name: str = "deepseek-v4-pro", max_retries: int = 2, *, enable_thinking: bool | None = None):
        from openai import OpenAI

        self.model_name = model_name
        self.enable_thinking = enable_thinking
        self.client = OpenAI(
            api_key=os.environ["DASHSCOPE_API_KEY"],
            base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            max_retries=max_retries,
        )

    def generate(self, text: str, image: Union[str, Sequence[str], None] = None, temperature: float = 0.3) -> str:
        if image:
            content: Any = [{"type": "text", "text": text}] + [
                {"type": "image_url", "image_url": {"url": url}}
                for url in ([image] if isinstance(image, str) else image)
            ]
        else:
            content = text
        kwargs: Dict[str, Any] = {}
        if self.enable_thinking is not None:
            kwargs["extra_body"] = {"enable_thinking": self.enable_thinking}
        resp = self.client.chat.completions.create(
            model=self.model_name,
            messages=[{"role": "user", "content": content}],
            temperature=temperature,
            **kwargs,
        )
        return resp.choices[0].message.content or ""


def _first_json_block(text: str) -> str:
    for start, opener in enumerate(text):
        if opener not in "[{":
            continue
        closer = "]" if opener == "[" else "}"
        depth = 0
        for i in range(start, len(text)):
            if text[i] == opener:
                depth += 1
            elif text[i] == closer:
                depth -= 1
                if depth == 0:
                    return text[start : i + 1]
    return ""


def _json_candidates(text: str) -> List[str]:
    out = [m.group(1).strip() for m in _JSON_BLOCK_RE.finditer(text)]
    out.append(text.strip())
    block = _first_json_block(text)
    if block:
        out.append(block)
    return list(dict.fromkeys(c for c in out if c))


def _parse_json(text: str) -> Optional[Any]:
    for candidate in _json_candidates(text):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def invoke_engine_json(
    engine: QwenEngine,
    prompt_text: str,
    *,
    image: Union[str, Sequence[str], None] = None,
    max_retries: int = 3,
    retry_delay: float = 1.0,
    output_language: str = "zh",
) -> Dict[str, Any]:
    """Call the engine and parse a JSON payload; returns `{"json": obj_or_None, "raw": text}`."""
    suffix = "请使用中文输出。" if output_language == "zh" else "Respond in English."
    full_prompt = f"{prompt_text}\n\n{suffix}"
    raw = ""
    for attempt in range(max_retries):
        try:
            raw = engine.generate(full_prompt, image=image)
        except Exception as exc:
            if _is_content_filter_error(exc):
                raise NonRetryableModelError(str(exc)) from exc
            if attempt == max_retries - 1:
                raise RuntimeError(f"model call failed after {max_retries} retries: {exc}") from exc
            time.sleep(retry_delay)
            continue
        parsed = _parse_json(raw)
        if parsed is not None:
            return {"json": parsed, "raw": raw}
        if attempt < max_retries - 1:
            time.sleep(retry_delay)
    return {"json": None, "raw": raw[:20000]}


def _invoke_with_backoff(
    engine: QwenEngine,
    prompt_text: str,
    parse: Callable[[str], Optional[Any]],
    *,
    image: Union[str, Sequence[str], None],
    max_attempts: int,
    base_delay: float,
    max_delay: float,
    max_wait: float,
    sleep: Callable[[float], None],
    temperature: float | None = None,
) -> Optional[Any]:
    """`parse(reply)`, or None after `max_attempts` failures; content-filter and client config errors are not retried."""
    from openai import AuthenticationError, BadRequestError, NotFoundError, PermissionDeniedError

    from mgx.concurrency import backoff_delay

    waited = 0.0
    for attempt in range(max_attempts):
        try:
            if temperature is not None:
                parsed = parse(engine.generate(prompt_text, image=image, temperature=temperature))
            else:
                parsed = parse(engine.generate(prompt_text, image=image))
        except (NotFoundError, AuthenticationError, PermissionDeniedError, BadRequestError):
            return None
        except Exception as exc:
            if _is_content_filter_error(exc):
                return None
            parsed = None
        if parsed is not None:
            return parsed
        if attempt == max_attempts - 1:
            return None
        delay = backoff_delay(attempt, base_delay=base_delay, max_delay=max_delay, waited=waited, max_wait=max_wait)
        if delay is None:
            return None
        sleep(delay)
        waited += delay
    return None


def invoke_json_with_backoff(
    engine: QwenEngine,
    prompt_text: str,
    *,
    image: Union[str, Sequence[str], None] = None,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    max_wait: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Optional[Any]:
    """Parsed JSON, or None after `max_attempts` failures."""
    return _invoke_with_backoff(
        engine, prompt_text, _parse_json,
        image=image, max_attempts=max_attempts, base_delay=base_delay, max_delay=max_delay,
        max_wait=max_wait, sleep=sleep,
    )


def invoke_text_with_backoff(
    engine: QwenEngine,
    prompt_text: str,
    *,
    image: Union[str, Sequence[str], None] = None,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    max_wait: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
    temperature: float | None = None,
) -> Optional[str]:
    """Raw reply of the first successful call (empty string included), or None after `max_attempts` failures."""
    return _invoke_with_backoff(
        engine, prompt_text, lambda reply: reply,
        image=image, max_attempts=max_attempts, base_delay=base_delay, max_delay=max_delay,
        max_wait=max_wait, sleep=sleep, temperature=temperature,
    )
