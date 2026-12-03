import base64
import io
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from knowledge_factory import hours, write_run
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import run_dir
from mgx.study import knowledge_store
from mgx.study.knowledge_replay import (
    build_replay_data,
    embed_faces,
    load_states,
    render_replay_html,
    write_replay,
)

BANNED = (
    "pattern", "omniquery", "source", "knowledge_type", "subtype",
    "graph", "baseline", "stable", "contextual", "evolving", "knowledge_id",
)
ROOT = Path(__file__).resolve().parents[1]


def _patterns():
    rows = []
    for source, mark in (("stable", "甲"), ("contextual", "乙"), ("evolving", "丙")):
        for index in range(1, 5):
            summary = f"句子{mark}{index}，记一次出门"
            if source == "stable" and index == 1:
                summary = "人物#4常一起吃饭"
            rows.append({"id": f"{mark}{index}", "source": source, "summary": summary})
    return rows


def _seed(tmp_path):
    write_run(
        tmp_path,
        patterns=_patterns(),
        omnis=[
            {"id": f"om{index}", "summary": f"第{index}天出门散步", "memory_ids": [str(index)]}
            for index in range(1, 13)
        ],
        photos=hours(12),
        persons=[{"id": "c4", "label": "人物#4", "source_ids": ["a"]}],
        faces=[{"unit_id": 7, "photo_id": 1, "source_id": "a", "bbox": [10, 10, 40, 50]}],
    )
    later = knowledge_store.create_session(
        "rknow1", "P01", "", data_root=tmp_path, seed=1, now=datetime(2026, 3, 1, 8, 0, 0),
    )
    earlier = knowledge_store.create_session(
        "rknow1", "P01", "", data_root=tmp_path, seed=2, now=datetime(2026, 1, 1, 8, 0, 0),
    )
    state = knowledge_store.fold(knowledge_store.read_events(later, data_root=tmp_path))
    for source, score in (("pattern", 5), ("omniquery", 3)):
        order = next(item["order"] for item in state["items"] if item["source"] == source)
        knowledge_store.append_event(
            later, "rating_changed", {"order": order, "score": score}, data_root=tmp_path,
        )
    return later, earlier


def _script(page: str, element_id: str) -> str:
    match = re.search(rf'<script[^>]*id="{element_id}"[^>]*>(.*?)</script>', page, re.S)
    assert match, element_id
    return match.group(1)


def _shell(page: str) -> str:
    text = re.sub(r"<style[\s\S]*?</style>", "", page)
    return re.sub(r"<script[\s\S]*?</script>", "", text)


def test_modes_order_and_participant_file_is_blind(tmp_path):
    later, earlier = _seed(tmp_path)
    states = load_states("P01", data_root=tmp_path)
    assert [item["session_id"] for item in states] == [later, earlier]
    photos_page = render_replay_html(states, mode="participant", data_root=tmp_path)
    data = json.loads(_script(photos_page, "replay-data"))
    assert [session["session_id"] for session in data["sessions"]] == [later, earlier]
    first = data["sessions"][0]
    assert set(first) == {"session_id", "when", "persons", "items"}
    assert set(first["items"][0]) == {"order", "text", "score", "rate_ms"}
    assert first["persons"] and first["persons"][0]["faces"]
    assert "means" not in data
    blob = _script(photos_page, "replay-data") + _script(photos_page, "replay-page") + _shell(photos_page)
    found = [word for word in BANNED if word in blob]
    assert not found, found
    assert 'id="replay-extra"' not in photos_page
    assert "/media/" not in photos_page
    assert "data:image/jpeg;base64," in _script(photos_page, "replay-photos")
    script = (ROOT / "web" / "study" / "knowledge_replay.js").read_text(encoding="utf-8")
    assert not any(word in script for word in BANNED)

    researcher = json.loads(_script(
        render_replay_html(states, mode="researcher", data_root=tmp_path), "replay-data",
    ))
    assert {row["source"] for row in researcher["means"]} == {"pattern", "omniquery"}
    assert researcher["means"][0]["mean"] == 5
    meal = next(item for item in researcher["sessions"][0]["items"] if "吃饭" in item["original_text"])
    assert meal["kind_label"] == "频率" and meal["knowledge_id"]
    assert "canonical_label" in researcher["sessions"][0]["persons"][0]


def test_face_embed_limits_long_edge(tmp_path):
    run_id = "rface1"
    base = run_dir(run_id, data_root=tmp_path)
    base.mkdir(parents=True)
    image = base / "big.jpg"
    Image.new("RGB", (2400, 1800), (220, 30, 40)).save(image, format="JPEG", quality=90)
    graph = connect_graph_db(base / "graph.db")
    graph.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (1, 1, 'memory', '{}')")
    graph.execute(
        "INSERT INTO context_visual_units (id, node_id, photo_id, unit_type, source_id, bbox_json, created_at)"
        " VALUES (7, 1, 1, 'face', 'a', ?, 'now')",
        (json.dumps([100, 100, 2000, 1600]),),
    )
    graph.commit()
    graph.close()
    run = connect_run_db(base / "run.db")
    upsert_photo(
        run, photo_id=1, path=str(image), jpeg_path=str(image),
        exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None,
    )
    run.commit()
    run.close()
    photos = embed_faces(
        [{"run_id": run_id, "persons": [{"faces": [{"unit_id": 7}]}]}],
        data_root=tmp_path,
    )
    blob = photos[f"{run_id}:7"]
    assert blob["thumb"] == blob["large"]
    assert blob["thumb"].startswith("data:image/jpeg;base64,")
    raw = base64.b64decode(blob["thumb"].split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as img:
        assert max(img.size) == 200


def test_write_replay_and_cli(tmp_path):
    _seed(tmp_path)
    path = write_replay("P01", mode="participant", data_root=tmp_path)
    assert path.name == "P01-knowledge-participant.html"
    assert path.is_file() and "/media/" not in path.read_text(encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        write_replay("NOBODY", mode="participant", data_root=tmp_path)
    with pytest.raises(ValueError):
        build_replay_data([{"participant_id": "P01"}], mode="other", photos={})
    script = ROOT / "scripts" / "export_study_replay.py"
    proc = subprocess.run(
        [
            sys.executable, str(script),
            "--participant", "P01", "--mode", "researcher", "--kind", "knowledge",
            "--data-root", str(tmp_path),
        ],
        check=False, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr
    dest = tmp_path / "study_exports" / "P01-knowledge-researcher.html"
    assert dest.is_file() and "2 场" in proc.stdout
    assert "knowledge_id" in dest.read_text(encoding="utf-8")
