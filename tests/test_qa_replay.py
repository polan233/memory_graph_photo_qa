import base64
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import run_dir
from mgx.study.offline_html import embed_photos, photo_path
from mgx.study.qa_replay import (
    build_replay_data,
    default_export_path,
    render_replay_html,
    write_replay,
)

BANNED = (
    "graph",
    "baseline",
    "omniquery",
    "knowledge_type",
    "method",
    "expanded",
    "via",
    "in_pool",
    "matched_domains",
)
LEAK = "PROMPT_SHOULD_NOT_LEAK"
SOURCE = "SOURCE_LEAK"
ROOT = Path(__file__).resolve().parents[1]


def _jpeg(path: Path, size: tuple[int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (30, 60, 90)).save(path, format="JPEG", quality=90)


def _write_log(root: Path, session_id: str, created: str, turns: list[dict], *, phase="OMIT", participant="P01", run_id="run1") -> None:
    event = {
        "type": "session_created",
        "ts": created,
        "session_id": session_id,
        "participant_id": participant,
        "note": "",
        "run_id": run_id,
        "seed": 1,
    }
    if phase != "OMIT":
        event["phase"] = phase
    events = [event]
    for index, turn in enumerate(turns, start=1):
        events.append({"type": "question_submitted", "ts": created, "turn": index, "question": turn["question"]})
        if turn.get("shown"):
            events.append({"type": "answer_shown", "ts": created, "turn": index, **turn["shown"]})
        if "ratings" in turn:
            events.append({"type": "turn_submitted", "ts": created, "turn": index, "ratings": turn["ratings"], "rate_ms": 5})
        if "skip" in turn:
            events.append({
                "type": "turn_skipped",
                "ts": created,
                "turn": index,
                "reason": turn["skip"]["reason"],
                "note": turn["skip"]["note"],
            })
    path = root / "study_sessions" / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for seq, item in enumerate(events, start=1):
        body = {"seq": seq, "ts": item.get("ts"), **{key: value for key, value in item.items() if key != "ts"}}
        lines.append(json.dumps(body, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _shown(answer_a="喝过 <b> [P1][K1]", answer_b="也去过 [P2]"):
    return {
        "answer_index": 0,
        "query_id": "q",
        "slots": {"left": "baseline", "right": "graph"},
        "plan": {"main_query": "咖啡", "paraphrases": [], "people": []},
        "plan_call": {"model": "x", "prompt": LEAK, "raw": None},
        "methods": {
            "baseline": {
                "prompt": LEAK,
                "raw_reply": "RAW_LEAK",
                "photos": [{"photo_id": 1, "expanded": False, "matched_domains": {"main": 0.8}}],
                "knowledge": [{
                    "id": "k9",
                    "knowledge_type": "omniquery",
                    "title": "滑窗标题",
                    "summary": "滑窗摘要",
                    "source": SOURCE,
                    "score": 0.7,
                }],
            },
            "graph": {
                "prompt": LEAK,
                "raw_reply": "RAW_LEAK",
                "photos": [
                    {
                        "photo_id": 2,
                        "expanded": True,
                        "in_pool": False,
                        "via": [{"edge": "address_edge", "from_photo_id": 1, "weight": 0.9, "extra": "drop-me"}],
                        "matched_domains": {"location": 1.0},
                    },
                    {
                        "photo_id": 3,
                        "expanded": False,
                        "in_pool": True,
                        "matched_domains": {"main": 0.2},
                        "via": [],
                    },
                ],
                "knowledge": [{
                    "id": "k1",
                    "knowledge_type": "pattern",
                    "title": "常去咖啡馆",
                    "summary": "周末会喝咖啡",
                    "source": SOURCE,
                    "score": 0.9,
                }],
            },
        },
        "display": {
            "left": {
                "answer": answer_a,
                "photos": [{
                    "photo_id": 1,
                    "url": "/media/run1/photo/1",
                    "time": "2024-03-01",
                    "location": "上海市",
                    "cited": True,
                }],
                "knowledge_count": 1,
                "failed": False,
            },
            "right": {
                "answer": answer_b,
                "photos": [
                    {
                        "photo_id": 2,
                        "url": "/media/run1/photo/2",
                        "time": "2024-03-02",
                        "location": "杭州市",
                        "cited": True,
                    },
                    {
                        "photo_id": 3,
                        "url": "/media/run1/photo/3",
                        "time": None,
                        "location": None,
                        "cited": False,
                    },
                ],
                "knowledge_count": 1,
                "failed": False,
            },
        },
    }


RATINGS = {
    "left": {"upa": 4, "upc": 3},
    "right": {"upa": 2, "upc": 5},
    "preference": "left",
    "comment": "更具体",
}


def _seed(root: Path) -> None:
    shown = _shown()
    _write_log(
        root, "P01-20261203-150100", "2026-12-03T07:01:00.000+00:00",
        [
            {"question": "先问的", "shown": shown, "ratings": RATINGS},
            {"question": "第二题", "shown": shown, "skip": {"reason": "typo", "note": "写错地名"}},
        ],
        phase="prompt",
    )
    _write_log(
        root, "P01-20261203-150200", "2026-12-03T07:02:00.000+00:00",
        [{"question": "后问的", "shown": shown, "ratings": RATINGS}],
        phase="prompt",
    )
    _write_log(
        root, "P01-20261203-160000", "2026-12-03T08:00:00.000+00:00",
        [{"question": "自由的一题", "shown": shown, "ratings": RATINGS}],
        phase="free",
    )
    _write_log(
        root, "P01-20261101-090000", "2026-11-01T01:00:00.000+00:00",
        [{"question": "旧日志的一题", "shown": shown, "ratings": RATINGS}],
    )
    _write_log(
        root, "P01-20261203-140000", "2026-12-03T06:00:00.000+00:00",
        [{"question": "这是练习", "shown": shown, "ratings": RATINGS}],
        phase="practice",
    )
    _write_log(
        root, "P02-20261203-150000", "2026-12-03T07:00:00.000+00:00",
        [{"question": "别人的问题", "shown": shown, "ratings": RATINGS}],
        phase="free", participant="P02",
    )


def _script(page: str, element_id: str) -> str:
    match = re.search(rf'<script[^>]*id="{element_id}"[^>]*>(.*?)</script>', page, re.S)
    assert match, element_id
    return match.group(1)


def _shell(page: str) -> str:
    text = re.sub(r"<style[\s\S]*?</style>", "", page)
    return re.sub(r"<script[\s\S]*?</script>", "", text)


def _prompt_turn(data: dict, question: str) -> dict:
    group = next(item for item in data["groups"] if item["phase"] == "prompt")
    for session in group["sessions"]:
        for turn in session["turns"]:
            if turn["question"] == question:
                return turn
    raise AssertionError(question)


def test_embed_photos_scales_and_prefers_jpeg_path(tmp_path):
    base = run_dir("runx", data_root=tmp_path)
    wide = base / "wide.jpg"
    small = base / "small.jpg"
    plain = base / "plain.jpg"
    decoy = base / "decoy.jpg"
    _jpeg(wide, (2000, 800))
    _jpeg(small, (40, 30))
    _jpeg(plain, (40, 30))
    _jpeg(decoy, (10, 10))
    conn = connect_run_db(base / "run.db")
    upsert_photo(
        conn, photo_id=1, path=str(decoy), jpeg_path=str(wide),
        exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None,
    )
    upsert_photo(
        conn, photo_id=2, path=str(small), jpeg_path=str(base / "missing.jpg"),
        exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None,
    )
    upsert_photo(
        conn, photo_id=3, path=str(plain), jpeg_path=None,
        exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None,
    )
    conn.commit()
    conn.close()

    assert photo_path("runx", 1, data_root=tmp_path) == wide
    assert photo_path("runx", 2, data_root=tmp_path) is None
    assert photo_path("runx", 3, data_root=tmp_path) == plain
    assert photo_path("runx", 9, data_root=tmp_path) is None
    assert photo_path("missing-run", 1, data_root=tmp_path) is None

    blobs = embed_photos([("runx", 1), ("runx", 2), ("runx", 3), ("runx", 1)], data_root=tmp_path)
    assert set(blobs) == {"runx:1", "runx:3"}

    def size(token: str, kind: str) -> tuple[int, int]:
        raw = base64.b64decode(blobs[token][kind].split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as img:
            return img.size

    thumb, large = size("runx:1", "thumb"), size("runx:1", "large")
    assert thumb[0] == 200 and thumb[1] < 200
    assert large[0] == 720 and large[1] < 720
    assert size("runx:3", "thumb") == (40, 30)
    assert size("runx:3", "large") == (40, 30)

    cited_only = embed_photos(
        [("runx", 1), ("runx", 3)],
        data_root=tmp_path,
        large_keys={("runx", 1)},
    )
    assert "large" in cited_only["runx:1"]
    assert set(cited_only["runx:3"]) == {"thumb"}
    thumb_only = base64.b64decode(cited_only["runx:3"]["thumb"].split(",", 1)[1])
    with Image.open(io.BytesIO(thumb_only)) as img:
        assert img.size == (40, 30)


def test_replay_omits_large_for_uncited_photos(tmp_path):
    _seed(tmp_path)
    base = run_dir("run1", data_root=tmp_path)
    base.mkdir(parents=True, exist_ok=True)
    conn = connect_run_db(base / "run.db")
    for photo_id in (1, 2, 3):
        path = base / f"{photo_id}.jpg"
        _jpeg(path, (1600, 1200))
        upsert_photo(
            conn, photo_id=photo_id, path=str(path), jpeg_path=str(path),
            exif_time=None, address_full=None, address_nearest_poi=None, embedding_json=None,
        )
    conn.commit()
    conn.close()
    page = render_replay_html("P01", mode="participant", data_root=tmp_path)
    photos = json.loads(_script(page, "replay-photos"))
    assert "large" in photos["run1:1"] and "large" in photos["run1:2"]
    assert set(photos["run1:3"]) == {"thumb"}
    raw = base64.b64decode(photos["run1:3"]["thumb"].split(",", 1)[1])
    with Image.open(io.BytesIO(raw)) as img:
        assert max(img.size) == 200
    script = _script(page, "replay-page")
    assert 'const src = large || blob(runId, photo.photo_id, "thumb")' in script
    assert "img.className = \"enlarged\"" in script
    data_text = _script(page, "replay-data")
    markdown = _script(page, "mgx-markdown")
    shell = _shell(page)
    assert not any(word in data_text + script + markdown + shell for word in BANNED)


def test_participant_data_excludes_practice_and_methods(tmp_path):
    _seed(tmp_path)
    data = build_replay_data("P01", mode="participant", data_root=tmp_path)
    assert [group["label"] for group in data["groups"]] == ["情境提示", "自由提问", "未标阶段"]
    prompt = data["groups"][0]
    assert [session["session_id"] for session in prompt["sessions"]] == [
        "P01-20261203-150100",
        "P01-20261203-150200",
    ]
    assert prompt["sessions"][0]["when"] == "2026-12-03 15:01"
    first, skipped = prompt["sessions"][0]["turns"]
    assert first["status"] == "submitted" and first["skip"] is None
    assert first["ratings"]["A"] == {"upa": 4, "upc": 3}
    assert first["ratings"]["B"] == {"upa": 2, "upc": 5}
    assert first["ratings"]["preference"] == "A" and first["ratings"]["comment"] == "更具体"
    assert first["panels"]["A"]["answer"] == "喝过 <b> [P1][K1]"
    assert first["panels"]["A"]["knowledge_count"] == 1
    assert set(first["panels"]["A"]["photos"][0]) == {"photo_id", "time", "location", "cited"}
    assert first["panels"]["B"]["photos"][1]["cited"] is False
    assert skipped["status"] == "skipped" and skipped["ratings"] is None
    assert skipped["skip"] == {"reason": "typo", "note": "写错地名"}
    text = json.dumps(data, ensure_ascii=False)
    assert "这是练习" not in text and "别人的问题" not in text
    assert LEAK not in text and SOURCE not in text and "/media/" not in text and "滑窗标题" not in text
    assert not any(word in text for word in BANNED)
    assert "plan" not in first


def test_participant_html_is_blind_and_offline(tmp_path):
    _seed(tmp_path)
    page = render_replay_html("P01", mode="participant", data_root=tmp_path)
    data_text = _script(page, "replay-data")
    page_script = _script(page, "replay-page")
    markdown = _script(page, "mgx-markdown")
    shell = _shell(page)
    blob = data_text + page_script + markdown + shell
    assert not any(word in blob for word in BANNED)
    assert 'id="replay-extra"' not in page
    assert "/media/" not in page
    assert json.loads(data_text)["groups"][0]["sessions"][0]["turns"][0]["panels"]["A"]["answer"] == "喝过 <b> [P1][K1]"
    assert _script(page, "replay-photos").strip() == "{}"
    source = (ROOT / "web" / "study" / "qa_replay.js").read_text(encoding="utf-8")
    assert page_script.strip() == source.strip()
    assert "查看全部检索照片" in page_script and "查看全部检索照片（" not in page_script
    assert "问题打错了" in page_script and "没有原图" in page_script
    assert "DOMPurify" in page and 'id="vendor-marked"' in page and 'id="vendor-purify"' in page
    assert "<title>问答回放 · P01</title>" in page


def test_researcher_data_adds_provenance(tmp_path):
    _seed(tmp_path)
    data = build_replay_data("P01", mode="researcher", data_root=tmp_path)
    turn = _prompt_turn(data, "先问的")
    left, right = turn["panels"]["A"], turn["panels"]["B"]
    assert left["method"] == "baseline"
    assert left["photos"][0]["expanded"] is False
    assert left["photos"][0]["in_pool"] is None
    assert left["photos"][0]["via"] == []
    assert left["photos"][0]["matched_domains"] == {"main": 0.8}
    assert left["knowledge"] == [{"title": "滑窗标题", "summary": "滑窗摘要", "knowledge_type": "omniquery"}]
    assert right["method"] == "graph"
    assert right["photos"][0]["expanded"] is True
    assert right["photos"][0]["in_pool"] is False
    assert right["photos"][0]["via"] == [{"edge": "address_edge", "from_photo_id": 1, "weight": 0.9}]
    assert right["photos"][0]["matched_domains"] == {"location": 1.0}
    assert right["photos"][1]["in_pool"] is True and right["photos"][1]["expanded"] is False
    assert right["knowledge"] == [{"title": "常去咖啡馆", "summary": "周末会喝咖啡", "knowledge_type": "pattern"}]
    assert turn["plan"] == {"main_query": "咖啡", "paraphrases": [], "people": []}
    text = json.dumps(data, ensure_ascii=False)
    assert LEAK not in text and "RAW_LEAK" not in text and SOURCE not in text and "drop-me" not in text
    page = render_replay_html("P01", mode="researcher", data_root=tmp_path)
    extra = _script(page, "replay-extra")
    assert "in_pool" in extra and "拆解" in extra
    assert "<title>问答回放（研究者） · P01</title>" in page


def test_include_practice(tmp_path):
    _seed(tmp_path)
    data = build_replay_data("P01", mode="participant", data_root=tmp_path, include_practice=True)
    assert [group["label"] for group in data["groups"]] == ["情境提示", "自由提问", "练习", "未标阶段"]
    assert "这是练习" in json.dumps(data, ensure_ascii=False)


def test_write_replay_outputs_file(tmp_path):
    _seed(tmp_path)
    out = tmp_path / "custom" / "one.html"
    path = write_replay("P01", mode="participant", data_root=tmp_path, out=out)
    assert path == out and out.is_file()
    text = out.read_text(encoding="utf-8")
    assert "/media/" not in text and "第二题" in text and "写错地名" in text
    assert default_export_path("P01", "researcher", data_root=tmp_path) == (
        tmp_path / "study_exports" / "P01-qa-researcher.html"
    )
    with pytest.raises(FileNotFoundError):
        write_replay("NOBODY", mode="participant", data_root=tmp_path)
    with pytest.raises(ValueError):
        build_replay_data("P01", mode="other", data_root=tmp_path)

    script = ROOT / "scripts" / "export_study_replay.py"
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--participant",
            "P01",
            "--mode",
            "participant",
            "--data-root",
            str(tmp_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    dest = tmp_path / "study_exports" / "P01-qa-participant.html"
    assert dest.is_file()
    assert str(dest) in proc.stdout
    assert "5 题，练习 session 1 个未写入" in proc.stdout
    assert "/media/" not in dest.read_text(encoding="utf-8")
    missing = subprocess.run(
        [sys.executable, str(script), "--participant", "NOBODY", "--mode", "researcher", "--data-root", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert missing.returncode == 1
    assert "NOBODY" in missing.stderr
