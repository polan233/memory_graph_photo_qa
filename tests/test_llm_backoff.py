import httpx
import openai
import pytest

from mgx.llm import QwenEngine, invoke_json_with_backoff, invoke_text_with_backoff


class _Engine:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def generate(self, text, image=None):
        self.calls += 1
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_retries_until_json_with_doubling_delay():
    delays = []
    engine = _Engine([RuntimeError("503"), "not json", '{"a": 1}'])
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) == {"a": 1}
    assert delays == [1.0, 2.0]


def test_gives_up_after_ten_attempts_with_capped_delay():
    delays = []
    engine = _Engine([RuntimeError("x")] * 10)
    assert invoke_json_with_backoff(engine, "p", max_wait=1000, sleep=delays.append) is None
    assert engine.calls == 10
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60, 60]


def test_total_wait_stops_at_sixty_seconds():
    delays = []
    engine = _Engine([RuntimeError("x")] * 10)
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) is None
    assert delays == [1, 2, 4, 8, 16, 29]
    assert engine.calls == 7


def test_prose_wrapped_object_parses_as_object():
    engine = _Engine(['结果如下：{"objects": ["杯", "狗"]}'])
    assert invoke_json_with_backoff(engine, "p", sleep=lambda s: None) == {"objects": ["杯", "狗"]}


def test_earliest_opener_wins():
    engine = _Engine(['[1, 2] 之后 {"a": 1}'])
    assert invoke_json_with_backoff(engine, "p", sleep=lambda s: None) == [1, 2]


def test_content_filter_is_not_retried():
    engine = _Engine([RuntimeError("data_inspection_failed")])
    assert invoke_json_with_backoff(engine, "p", sleep=lambda s: None) is None
    assert engine.calls == 1


def _status_error(cls, status):
    response = httpx.Response(status, request=httpx.Request("POST", "http://x"))
    return cls("err", response=response, body=None)


@pytest.mark.parametrize("cls,status", [
    (openai.NotFoundError, 404),
    (openai.AuthenticationError, 401),
    (openai.PermissionDeniedError, 403),
    (openai.BadRequestError, 400),
])
def test_client_errors_are_not_retried(cls, status):
    delays = []
    engine = _Engine([_status_error(cls, status), '{"a": 1}'])
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) is None
    assert engine.calls == 1 and delays == []


def test_text_empty_reply_is_success_without_sleep():
    delays = []
    engine = _Engine([""])
    assert invoke_text_with_backoff(engine, "p", sleep=delays.append) == ""
    assert engine.calls == 1 and delays == []


def test_text_retries_after_exception():
    delays = []
    engine = _Engine([RuntimeError("503"), "牌\n店名"])
    assert invoke_text_with_backoff(engine, "p", sleep=delays.append) == "牌\n店名"
    assert delays == [1.0]


def test_text_gives_up_after_ten_attempts():
    engine = _Engine([RuntimeError("x")] * 10)
    assert invoke_text_with_backoff(engine, "p", max_wait=1000, sleep=lambda s: None) is None
    assert engine.calls == 10


def test_text_not_found_is_not_retried():
    engine = _Engine([_status_error(openai.NotFoundError, 404), "牌"])
    assert invoke_text_with_backoff(engine, "p", sleep=lambda s: None) is None
    assert engine.calls == 1


def test_thinking_flag_is_sent_only_when_set(monkeypatch):
    captured = {}

    class _Msg:
        content = "ok"

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    class _Completions:
        def create(self, **kwargs):
            captured.clear()
            captured.update(kwargs)
            return _Resp()

    class _Client:
        def __init__(self, **kwargs):
            self.chat = type("Chat", (), {"completions": _Completions()})()
            self.max_retries = kwargs.get("max_retries", 2)

    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    monkeypatch.setattr("openai.OpenAI", _Client)
    assert QwenEngine().generate("hi") == "ok"
    assert "extra_body" not in captured
    assert QwenEngine(enable_thinking=False).generate("hi") == "ok"
    assert captured["extra_body"] == {"enable_thinking": False}


def test_only_backoff_engines_disable_sdk_retries(monkeypatch):
    from mgx.mining import tagging
    from mgx.vlm import extractor

    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    assert QwenEngine().client.max_retries == 2

    extractor._engine.cache_clear()
    assert extractor._engine("m").client.max_retries == 0
    extractor._engine.cache_clear()

    engines = []
    monkeypatch.setattr("mgx.llm.invoke_json_with_backoff", lambda engine, prompt: engines.append(engine))
    tagging.default_invoke("p")
    assert engines[0].client.max_retries == 0
