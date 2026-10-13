import json
import sqlite3
from pathlib import Path

import pytest

from mgx.baseline.runner import run_omniquery_baseline
from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import create_run


@pytest.fixture(autouse=True)
def _no_live_embedding(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("MGX_SKIP_EMBEDDING", raising=False)


def _make_run(tmp_path: Path, jpeg_path: str | None = "same") -> tuple[str, Path]:
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"jpeg")
    run_id = create_run([photo], data_root=tmp_path)
    conn = connect_run_db(tmp_path / "runs" / run_id / "run.db")
    upsert_photo(
        conn,
        photo_id=1,
        path=str(photo.resolve()),
        jpeg_path=str(photo.resolve()) if jpeg_path == "same" else jpeg_path,
        exif_time="2022-01-25T19:14:42",
        address_full="云南省昆明市五华区",
        address_nearest_poi="附中",
        embedding_json=None,
    )
    conn.commit()
    conn.close()
    return run_id, photo


def _stubs(calls: list):
    def invoke_info(prompt, image, model_name):
        calls.append(image)
        return {"json": {"objects": ["树"], "environment": "户外", "activity": "走", "emotion": "", "caption": "树", "text_blocks": ["牌"], "all_text": "", "fuzzy_time": "白天", "fuzzy_location": "校园"}}

    def invoke_text(prompt):
        return {"json": {"composite_contexts": [{"event_name": "散步", "memory_ids": ["1"]}], "knowledge": [{"knowledge": "常在校园走路", "memory_ids": ["1"]}]}}

    return invoke_info, invoke_text


def test_runner_writes_report_without_graph(tmp_path: Path):
    run_id, photo = _make_run(tmp_path)
    calls: list = []
    invoke_info, invoke_text = _stubs(calls)

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_info=invoke_info, invoke_text=invoke_text)
    db = tmp_path / "runs" / run_id / "baseline.db"
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT exif_time, caption, memory_id, people, note, text_blocks, address_nearest_poi FROM photo_info WHERE photo_id=1"
    ).fetchone()
    contexts = conn.execute("SELECT stage, window_index FROM composite_contexts").fetchall()
    knowledge = conn.execute(
        "SELECT knowledge_type, title, summary, knowledge_json, source_run_id FROM akb_knowledge"
    ).fetchall()
    conn.close()
    assert row[0] == "2022-01-25T19:14:42"
    assert row[1]
    assert row[2:5] == ("1", "", "")
    assert json.loads(row[5]) == ["牌"]
    assert row[6] == "附中"
    assert len(contexts) >= 1
    assert contexts[0] == ("window", 1)
    assert knowledge[0][0] == "omniquery"
    assert knowledge[0][2] == "常在校园走路"
    knowledge_payload = json.loads(knowledge[0][3])
    assert knowledge_payload["memory_ids"] == ["1"]
    assert knowledge_payload["stage"] == "window"
    assert knowledge[0][4] == run_id
    assert len(calls) == 7
    assert calls[0] == str(photo.resolve())
    assert not (tmp_path / "runs" / run_id / "graph.db").exists()


def test_runner_info_only_and_manifest_path_fallback(tmp_path: Path):
    run_id, photo = _make_run(tmp_path, jpeg_path=None)
    calls: list = []
    invoke_info, _ = _stubs(calls)

    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_info=invoke_info)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    count = conn.execute("SELECT COUNT(*) FROM photo_info").fetchone()[0]
    others = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("composite_contexts", "akb_knowledge")]
    conn.close()
    assert count == 1
    assert others == [0, 0]
    assert calls[0] == str(photo.resolve())
    assert not (tmp_path / "runs" / run_id / "graph.db").exists()


def test_runner_embeds_knowledge_only_when_skip_embedding(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    run_id, _ = _make_run(tmp_path)
    invoke_info, invoke_text = _stubs([])

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_info=invoke_info, invoke_text=invoke_text)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    title_vec, summary_vec = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert len(json.loads(title_vec)) == 64
    assert len(json.loads(summary_vec)) == 64


def test_runner_limit_extracts_first_photo_only_and_skips_text(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    second = tmp_path / "b.jpg"
    second.write_bytes(b"jpeg")
    conn = connect_run_db(tmp_path / "runs" / run_id / "run.db")
    upsert_photo(conn, photo_id=2, path=str(second), jpeg_path=str(second), exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()
    calls: list = []
    invoke_info, _ = _stubs(calls)

    def invoke_text(prompt):
        raise AssertionError("invoke_text must not be called when info_only")

    result = run_omniquery_baseline(
        run_id, data_root=tmp_path, info_only=True, invoke_info=invoke_info, invoke_text=invoke_text, limit=1
    )
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    ids = [r[0] for r in conn.execute("SELECT photo_id FROM photo_info")]
    conn.close()
    assert result["photo_count"] == 1
    assert ids == [1]
    assert len(calls) == 7


def test_runner_stores_real_embedding_when_api_key_set(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "dummy")
    monkeypatch.setattr("mgx.baseline.store.embed_texts", lambda texts: [[0.5, 0.25] for _ in texts])
    run_id, _ = _make_run(tmp_path)
    invoke_info, invoke_text = _stubs([])

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_info=invoke_info, invoke_text=invoke_text)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    title_vec, summary_vec = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert json.loads(title_vec) == [0.5, 0.25]
    assert json.loads(summary_vec) == [0.5, 0.25]


def test_runner_leaves_embedding_null_without_key_or_skip(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    invoke_info, invoke_text = _stubs([])

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_info=invoke_info, invoke_text=invoke_text)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    vecs = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert vecs == (None, None)


def test_runner_uses_seeded_info_cache_without_invoking(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    cache = tmp_path / "runs" / run_id / "cache" / "omniquery_info"
    cache.mkdir(parents=True)
    (cache / "1.json").write_text(json.dumps({"caption": "缓存标题", "text_blocks": []}, ensure_ascii=False), encoding="utf-8")

    def invoke_info(prompt, image, model_name):
        raise AssertionError("invoke_info must not be called on cache hit")

    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_info=invoke_info)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    caption = conn.execute("SELECT caption FROM photo_info WHERE photo_id=1").fetchone()[0]
    conn.close()
    assert caption == "缓存标题"


def test_runner_commits_first_photo_when_second_fails_and_keeps_cache(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    second = tmp_path / "b.jpg"
    second.write_bytes(b"jpeg")
    conn = connect_run_db(tmp_path / "runs" / run_id / "run.db")
    upsert_photo(conn, photo_id=2, path=str(second), jpeg_path=str(second), exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()
    invoke_ok, _ = _stubs([])

    def invoke_info(prompt, image, model_name):
        if image == str(second):
            raise RuntimeError("boom")
        return invoke_ok(prompt, image, model_name)

    with pytest.raises(RuntimeError):
        run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_info=invoke_info)
    base = tmp_path / "runs" / run_id
    conn = sqlite3.connect(base / "baseline.db")
    ids = [r[0] for r in conn.execute("SELECT photo_id FROM photo_info")]
    conn.close()
    assert ids == [1]
    assert (base / "cache" / "omniquery_info" / "1.json").exists()

    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_info=lambda *a: invoke_ok(*a))
    assert (base / "cache" / "omniquery_info" / "2.json").exists()


def test_is_multi_days_null_string_and_bool_mapping():
    from mgx.baseline.store import BASELINE_DDL, insert_contexts

    conn = sqlite3.connect(":memory:")
    conn.executescript(BASELINE_DDL)
    values = [None, "True", "1", "YES", "false", "no", True, False]
    insert_contexts(conn, [{"event_name": str(i), "is_multi_days": v} for i, v in enumerate(values)] + [{"event_name": "missing"}])
    got = [r[0] for r in conn.execute("SELECT is_multi_days FROM composite_contexts ORDER BY id")]
    assert got == [None, 1, 1, 1, 0, 0, 1, 0, None]
