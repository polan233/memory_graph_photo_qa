import json

import pytest

from scripts.analyze_ask_regression import load_turns
from scripts.replay_ask_regression import read_completed_turns


def record(turn, error=None):
    return {
        "turn": turn,
        "methods": {
            "graph": {"error": error},
            "baseline": {"error": error},
        },
    }


def write_lines(path, lines):
    path.write_text("\n".join(lines), encoding="utf-8")


def test_resume_only_counts_latest_successful_complete_turn_and_ignores_partial_tail(tmp_path):
    path = tmp_path / "replay.jsonl"
    lines = [
        json.dumps(record(1)), json.dumps(record(2, "model failed")),
        json.dumps(record(3)), json.dumps(record(3, "latest failed")), '{"turn":',
    ]
    write_lines(path, lines)
    completed, partial_tail = read_completed_turns(path)
    assert completed == {1}
    assert partial_tail is True


def test_resume_uses_latest_duplicate_turn_status(tmp_path):
    path = tmp_path / "replay.jsonl"
    write_lines(path, [json.dumps(record(2, "failed")), json.dumps(record(2))])
    assert read_completed_turns(path) == ({2}, False)
    write_lines(path, [json.dumps(record(2)), json.dumps(record(2, "failed"))])
    assert read_completed_turns(path) == (set(), False)


def test_resume_rejects_malformed_complete_line_before_tail(tmp_path):
    path = tmp_path / "replay.jsonl"
    write_lines(path, ['{"bad":', json.dumps(record(2))])
    with pytest.raises(json.JSONDecodeError):
        read_completed_turns(path)


def test_report_loads_latest_retry_per_turn(tmp_path):
    path = tmp_path / "replay.jsonl"
    first = {**record(2), "answer": "old"}
    latest = {**record(2), "answer": "new"}
    write_lines(path, [json.dumps(first), json.dumps(record(1)), json.dumps(latest)])
    rows = load_turns(path)
    assert [row["turn"] for row in rows] == [1, 2]
    assert rows[1]["answer"] == "new"
