from mgx.llm import invoke_json_with_backoff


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
    assert invoke_json_with_backoff(engine, "p", sleep=delays.append) is None
    assert engine.calls == 10
    assert delays == [1, 2, 4, 8, 16, 32, 60, 60, 60]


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
