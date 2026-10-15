from types import SimpleNamespace

import dashscope
import pytest

from mgx.photo_io import embedding

VEC = [0.1, 0.2, 0.3]


def _resp(status_code=200, embeddings=None, code="", message=""):
    output = {"embeddings": [{"index": 0, "embedding": VEC}] if embeddings is None else embeddings}
    return SimpleNamespace(status_code=status_code, code=code, message=message, output=output if status_code == 200 else None)


@pytest.fixture
def fake_call(monkeypatch, tmp_path):
    monkeypatch.delenv("MGX_SKIP_EMBEDDING", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "dummy")
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"\xff\xd8\xff\xd9")
    calls = []

    def install(*replies):
        queue = list(replies)

        def call(**kwargs):
            calls.append(kwargs)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(dashscope.MultiModalEmbedding, "call", call)
        sleeps = []
        return lambda **kwargs: embedding.embed_jpeg_path(photo, sleep=sleeps.append, **kwargs), calls, sleeps

    return install


def test_throttled_then_ok(fake_call):
    embed, calls, sleeps = fake_call(_resp(429, code="Throttling"), _resp())
    assert embed() == VEC
    assert len(calls) == 2
    assert sleeps == [1.0]


def test_bad_request_not_retried(fake_call, caplog):
    embed, calls, sleeps = fake_call(_resp(400, code="InvalidParameter", message="bad image"))
    with caplog.at_level("WARNING"):
        assert embed() is None
    assert len(calls) == 1
    assert sleeps == []
    assert "a.jpg" in caplog.text and "400" in caplog.text


def test_gives_up_after_ten_server_errors(fake_call, caplog):
    embed, calls, sleeps = fake_call(*[_resp(503) for _ in range(10)])
    with caplog.at_level("WARNING"):
        assert embed(max_wait=1000) is None
    assert len(calls) == 10
    assert sleeps == [1, 2, 4, 8, 16, 32, 60, 60, 60]
    assert "a.jpg" in caplog.text


def test_exception_retried(fake_call):
    embed, calls, sleeps = fake_call(ConnectionError("boom"), _resp())
    assert embed() == VEC
    assert len(calls) == 2
    assert sleeps == [1.0]


@pytest.mark.parametrize("embeddings", [[], [{"index": 0}]])
def test_empty_vector_not_retried(fake_call, caplog, embeddings):
    embed, calls, sleeps = fake_call(_resp(embeddings=embeddings))
    with caplog.at_level("WARNING"):
        assert embed() is None
    assert len(calls) == 1
    assert sleeps == []
    assert "a.jpg" in caplog.text


def test_json_none_when_embedding_fails(fake_call, tmp_path):
    fake_call(_resp(400))
    assert embedding.embedding_json_for_jpeg(tmp_path / "a.jpg") is None
