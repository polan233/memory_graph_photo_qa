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
    _write_vlm(tmp_path, run_id, 1)
    return run_id, photo


FULL_INFO = {
    "caption": "树", "activity": "走", "fuzzy_time": "白天", "fuzzy_location": "校园",
    "objects": ["树"], "environment": "户外", "text_blocks": ["牌"], "all_text": "牌",
}


def _write_vlm(tmp_path: Path, run_id: str, photo_id: int, **overrides) -> None:
    d = tmp_path / "runs" / run_id / "cache" / "vlm"
    d.mkdir(parents=True, exist_ok=True)
    data = {**FULL_INFO, **overrides, "photo_id": photo_id}
    (d / f"{photo_id}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _invoke_text(prompts: list | None = None):
    def invoke_text(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return {"json": {"composite_contexts": [{"event_name": "散步", "memory_ids": ["1"]}], "knowledge": [{"knowledge": "常在校园走路", "memory_ids": ["1"]}]}}
    return invoke_text


def test_runner_writes_report_without_graph(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    prompts: list = []

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text(prompts))
    db = tmp_path / "runs" / run_id / "baseline.db"
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT exif_time, caption, memory_id, people, note, text_blocks, address_nearest_poi, objects, environment FROM photo_info WHERE photo_id=1"
    ).fetchone()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(photo_info)")}
    contexts = conn.execute("SELECT stage, window_index FROM composite_contexts").fetchall()
    knowledge = conn.execute(
        "SELECT knowledge_type, title, summary, knowledge_json, source_run_id FROM akb_knowledge"
    ).fetchall()
    conn.close()
    assert row[0] == "2022-01-25T19:14:42"
    assert row[1] == "树"
    assert row[2:5] == ("1", "", "")
    assert json.loads(row[5]) == ["牌"]
    assert row[6] == "附中"
    assert json.loads(row[7]) == ["树"]
    assert row[8] == "户外"
    assert "emotion" not in cols
    assert contexts[0] == ("window", 1)
    assert knowledge[0][0] == "omniquery"
    assert knowledge[0][2] == "常在校园走路"
    knowledge_payload = json.loads(knowledge[0][3])
    assert knowledge_payload["memory_ids"] == ["1"]
    assert knowledge_payload["stage"] == "window"
    assert knowledge[0][4] == run_id
    assert any("户外" in p for p in prompts) and not any("emotion" in p for p in prompts)
    assert not (tmp_path / "runs" / run_id / "graph.db").exists()
    progress = json.loads((tmp_path / "runs" / run_id / "reports" / "omniquery_progress.json").read_text())
    assert progress["status"] == "done"
    assert progress["percent"] == 100.0


def test_runner_writes_effective_baseline_meta(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ENABLE_MERGE", "true")
    monkeypatch.setenv("TOPIC_WINDOW_SIZE", "5")
    monkeypatch.setenv("TOPIC_WINDOW_STEP", "3")
    monkeypatch.setenv("MERGE_SIZE", "6")
    monkeypatch.setenv("MERGE_STEP", "2")
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-test-model")
    run_id, _ = _make_run(tmp_path)
    prompts: list = []

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text(prompts))
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    rows = conn.execute(
        "SELECT window_size, step, enable_merge, merge_size, merge_step, text_model, photo_count, built_at FROM baseline_meta"
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][:7] == (5, 3, 0, 6, 2, "qwen-test-model", 1)
    assert rows[0][7]
    assert prompts


def test_runner_info_only_records_merge_forced_off(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ENABLE_MERGE", "true")
    monkeypatch.setenv("TOPIC_WINDOW_SIZE", "4")

    def invoke_text(prompt):
        raise AssertionError("info_only must not extract topics")

    run_id, _ = _make_run(tmp_path)
    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_text=invoke_text)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    row = conn.execute("SELECT window_size, enable_merge, photo_count FROM baseline_meta").fetchone()
    conn.close()
    assert row == (4, 0, 1)


def test_runner_info_only_and_manifest_path_fallback(tmp_path: Path):
    run_id, photo = _make_run(tmp_path, jpeg_path=None)

    run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    jpeg = conn.execute("SELECT jpeg_path FROM photo_info").fetchone()[0]
    others = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("composite_contexts", "akb_knowledge")]
    conn.close()
    assert jpeg == str(photo.resolve())
    assert others == [0, 0]


def test_runner_embeds_knowledge_only_when_skip_embedding(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    run_id, _ = _make_run(tmp_path)

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text())
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    title_vec, summary_vec = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert len(json.loads(title_vec)) == 64
    assert len(json.loads(summary_vec)) == 64


def test_runner_limit_reads_first_photo_only_and_skips_text(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    second = tmp_path / "b.jpg"
    second.write_bytes(b"jpeg")
    conn = connect_run_db(tmp_path / "runs" / run_id / "run.db")
    upsert_photo(conn, photo_id=2, path=str(second), jpeg_path=str(second), exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()

    def invoke_text(prompt):
        raise AssertionError("invoke_text must not be called when info_only")

    result = run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True, invoke_text=invoke_text, limit=1)
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    ids = [r[0] for r in conn.execute("SELECT photo_id FROM photo_info")]
    conn.close()
    assert result["photo_count"] == 1
    assert ids == [1]


def test_runner_stores_real_embedding_when_api_key_set(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "dummy")
    monkeypatch.setattr("mgx.baseline.store.embed_texts", lambda texts: [[0.5, 0.25] for _ in texts])
    run_id, _ = _make_run(tmp_path)

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text())
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    title_vec, summary_vec = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert json.loads(title_vec) == [0.5, 0.25]
    assert json.loads(summary_vec) == [0.5, 0.25]


def test_runner_leaves_embedding_null_without_key_or_skip(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)

    run_omniquery_baseline(run_id, data_root=tmp_path, invoke_text=_invoke_text())
    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    vecs = conn.execute("SELECT title_embedding_json, summary_embedding_json FROM akb_knowledge").fetchone()
    conn.close()
    assert vecs == (None, None)


def test_runner_skips_fields_missing_after_repeated_extraction_failures(tmp_path: Path):
    run_id, _ = _make_run(tmp_path)
    data = {"text_blocks": ["课件文字"], "all_text": "课件文字", "photo_id": 1}
    (tmp_path / "runs" / run_id / "cache" / "vlm" / "1.json").write_text(json.dumps(data), encoding="utf-8")

    result = run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True)

    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    row = conn.execute(
        "SELECT caption, activity, fuzzy_time, fuzzy_location, objects, environment, text_blocks, all_text FROM photo_info"
    ).fetchone()
    conn.close()
    assert result["photo_count"] == 1
    assert row[:6] == ("", "", "", "", "[]", "")
    assert json.loads(row[6]) == ["课件文字"]
    assert row[7] == "课件文字"


def test_is_multi_days_null_string_and_bool_mapping():
    from mgx.baseline.store import BASELINE_DDL, insert_contexts

    conn = sqlite3.connect(":memory:")
    conn.executescript(BASELINE_DDL)
    values = [None, "True", "1", "YES", "false", "no", True, False]
    insert_contexts(conn, [{"event_name": str(i), "is_multi_days": v} for i, v in enumerate(values)] + [{"event_name": "missing"}])
    got = [r[0] for r in conn.execute("SELECT is_multi_days FROM composite_contexts ORDER BY id")]
    assert got == [None, 1, 1, 1, 0, 0, 1, 0, None]


def test_runner_uses_only_kept_photos_after_ingest_dedup(tmp_path: Path, monkeypatch):
    from mgx.photo_io import ingest
    from mgx.photo_io.ingest import ingest_run

    monkeypatch.setenv("NO_METADATA", "1")
    photos = [tmp_path / f"dedup-{i}.jpg" for i in range(3)]
    for photo in photos:
        photo.write_bytes(b"jpeg")
    vectors = {
        photos[0]: [1.0, 0.0],
        photos[1]: [0.95, 0.3122499],
        photos[2]: [0.0, 1.0],
    }
    monkeypatch.setattr(ingest, "ensure_jpeg_preview", lambda source, _jpeg_dir: source)
    monkeypatch.setattr(ingest, "embedding_json_for_jpeg", lambda path: json.dumps(vectors[path]))
    run_id = create_run(photos, data_root=tmp_path)
    _write_vlm(tmp_path, run_id, 1)
    _write_vlm(tmp_path, run_id, 3)
    ingest_run(run_id, data_root=tmp_path)

    result = run_omniquery_baseline(run_id, data_root=tmp_path, info_only=True)

    conn = sqlite3.connect(tmp_path / "runs" / run_id / "baseline.db")
    ids = [row[0] for row in conn.execute("SELECT photo_id FROM photo_info ORDER BY photo_id")]
    paths = {row[0]: row[1] for row in conn.execute("SELECT photo_id, jpeg_path FROM photo_info")}
    conn.close()
    assert result["photo_count"] == 2
    assert ids == [1, 3]
    assert paths == {1: str(photos[0].resolve()), 3: str(photos[2].resolve())}
