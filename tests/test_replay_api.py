import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from mgx.api.app import create_app
from mgx.study import knowledge_store
from mgx.study.knowledge_replay import load_states as load_knowledge_states
from mgx.study.knowledge_replay import render_replay_html as render_knowledge_html
from mgx.study.knowledge_replay import write_replay as write_knowledge
from mgx.study.qa_replay import render_replay_html as render_qa_html
from mgx.study.qa_replay import write_replay as write_qa
from test_knowledge_replay import BANNED as KNOWLEDGE_BANNED
from test_knowledge_replay import _script, _seed as seed_knowledge, _shell
from test_qa_replay import BANNED as QA_BANNED
from test_qa_replay import _seed as seed_qa, _shown, _write_log

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def replay_client(tmp_path):
    seed_qa(tmp_path)
    seed_knowledge(tmp_path)
    app = create_app(data_root=tmp_path)
    app.config["TESTING"] = True
    return app.test_client(), tmp_path


def _blind(page: str, kind: str) -> None:
    if kind == "qa":
        blob = (
            _script(page, "replay-data")
            + _script(page, "replay-page")
            + _script(page, "mgx-markdown")
            + _shell(page)
        )
        banned = QA_BANNED
    else:
        blob = _script(page, "replay-data") + _script(page, "replay-page") + _shell(page)
        banned = KNOWLEDGE_BANNED
    found = [word for word in banned if word in blob]
    assert not found, found
    assert 'id="replay-extra"' not in page
    assert "/media/" not in page


@pytest.mark.parametrize("kind", ["qa", "knowledge"])
@pytest.mark.parametrize("mode", ["participant", "researcher"])
def test_replay_api_matrix(replay_client, kind, mode):
    client, root = replay_client
    exports = root / "study_exports"
    assert not exports.exists()
    ok = client.get(f"/api/study/participants/P01/replay/{kind}?mode={mode}")
    assert ok.status_code == 200, ok.get_data(as_text=True)
    assert ok.mimetype == "text/html"
    assert f"P01-{kind}-{mode}.html" in ok.headers["Content-Disposition"]
    assert not exports.exists()
    body = ok.get_data(as_text=True)
    if kind == "qa":
        written = write_qa("P01", mode=mode, data_root=root)
        expected = render_qa_html("P01", mode=mode, data_root=root)
    else:
        written = write_knowledge("P01", mode=mode, data_root=root)
        expected = render_knowledge_html(load_knowledge_states("P01", data_root=root), mode=mode, data_root=root)
    assert body == expected == written.read_text(encoding="utf-8")
    if mode == "participant":
        _blind(body, kind)

    missing = client.get(f"/api/study/participants/NOBODY/replay/{kind}?mode={mode}")
    assert missing.status_code == 404
    assert missing.get_json()["error"] == "参与者不存在"
    bad = client.get(f"/api/study/participants/P01/replay/{kind}?mode=nope")
    assert bad.status_code == 400
    assert bad.get_json()["error"] == "mode 必须是 participant 或 researcher"
    omitted = client.get(f"/api/study/participants/P01/replay/{kind}")
    assert omitted.status_code == 400


def test_qa_include_practice_and_empty_export(replay_client):
    client, root = replay_client
    plain = client.get("/api/study/participants/P01/replay/qa?mode=participant&include_practice=0")
    assert plain.status_code == 200
    assert "这是练习" not in plain.get_data(as_text=True)
    flagged = client.get("/api/study/participants/P01/replay/qa?mode=participant&include_practice=1")
    assert "这是练习" in flagged.get_data(as_text=True)
    written = write_qa("P01", mode="participant", data_root=root, include_practice=True)
    assert flagged.get_data(as_text=True) == written.read_text(encoding="utf-8")
    bad_flag = client.get("/api/study/participants/P01/replay/qa?mode=participant&include_practice=2")
    assert bad_flag.status_code == 400
    assert bad_flag.get_json()["error"] == "include_practice 必须是 0 或 1"
    ignored = client.get("/api/study/participants/P01/replay/knowledge?mode=participant&include_practice=2")
    assert ignored.status_code == 200

    _write_log(
        root, "PONLY-20261203-140000", "2026-12-03T06:00:00.000+00:00",
        [{"question": "只是练习", "shown": _shown()}],
        phase="practice", participant="PONLY",
    )
    only = client.get("/api/study/participants/PONLY/replay/qa?mode=researcher")
    assert only.status_code == 404
    assert only.get_json()["error"] == "没有可导出的场次"
    kept = client.get("/api/study/participants/PONLY/replay/qa?mode=participant&include_practice=1")
    assert kept.status_code == 200 and "只是练习" in kept.get_data(as_text=True)
    no_knowledge = client.get("/api/study/participants/PONLY/replay/knowledge?mode=participant")
    assert no_knowledge.status_code == 404
    assert no_knowledge.get_json()["error"] == "没有可导出的场次"

    knowledge_store.create_session(
        "rknow1", "KONLY", "", data_root=root, seed=9, now=datetime(2026, 4, 1, 8, 0, 0),
    )
    no_qa = client.get("/api/study/participants/KONLY/replay/qa?mode=participant")
    assert no_qa.status_code == 404
    assert no_qa.get_json()["error"] == "没有可导出的场次"


def test_cli_file_matches_api(replay_client):
    client, root = replay_client
    script = ROOT / "scripts" / "export_study_replay.py"
    cases = (
        ("qa", "participant", []),
        ("knowledge", "researcher", []),
    )
    for kind, mode, extra in cases:
        proc = subprocess.run(
            [
                sys.executable, str(script),
                "--participant", "P01", "--mode", mode, "--kind", kind,
                "--data-root", str(root), *extra,
            ],
            check=False, capture_output=True, text=True,
        )
        assert proc.returncode == 0, proc.stderr
        dest = root / "study_exports" / f"P01-{kind}-{mode}.html"
        resp = client.get(f"/api/study/participants/P01/replay/{kind}?mode={mode}")
        assert resp.status_code == 200
        assert resp.get_data(as_text=True) == dest.read_text(encoding="utf-8")


def test_admin_page_has_replay_exports():
    web = ROOT / "web" / "study"
    html = (web / "admin.html").read_text(encoding="utf-8")
    js = (web / "admin.js").read_text(encoding="utf-8")
    assert "离线回放" in html and 'id="replayBody"' in html
    assert "/replay/" in js
    assert 'replayCell(participantId, "qa")' in js
    assert 'replayCell(participantId, "knowledge")' in js
    assert "含练习" in js and "参与者版" in js and "研究者版" in js
    assert "问答回放" in js and "知识回放" in js
    assert not re.search(r"study_exports", js)
