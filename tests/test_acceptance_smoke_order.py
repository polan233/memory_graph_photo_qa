import importlib.util
import sys
from pathlib import Path

import dotenv

ROOT = Path(__file__).resolve().parents[1]


def _load_smoke(monkeypatch):
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: None)
    spec = importlib.util.spec_from_file_location("acceptance_smoke", ROOT / "scripts" / "acceptance_smoke.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "acceptance_smoke", module)
    spec.loader.exec_module(module)
    return module


def test_omniquery_failure_does_not_skip_retrieve_and_api(tmp_path, monkeypatch):
    smoke = _load_smoke(monkeypatch)
    calls = []

    def check(name):
        def fn(*args, **kwargs):
            calls.append(name)
            return smoke.CheckResult(name, "PASS")
        return fn

    def omniquery_fails(*args, **kwargs):
        calls.append("omniquery")
        raise RuntimeError("model_not_found")

    monkeypatch.setattr(smoke, "scan_photos", lambda **kw: ["p"] * kw["limit"])
    monkeypatch.setattr(smoke, "create_run", lambda paths, data_root: "run1")
    monkeypatch.setattr(smoke, "run_pipeline_phases", lambda *a, **k: {})
    for name in ("manifest", "metadata", "vlm", "graph", "mining", "retrieve", "api"):
        monkeypatch.setattr(smoke, f"check_{name}", check(name))
    monkeypatch.setattr(smoke, "check_omniquery", omniquery_fails)

    run = smoke.run_smoke(
        label="t", photo_dir=tmp_path, limit=2, seed=0, data_root=tmp_path, queries=["q"]
    )

    assert calls == ["manifest", "metadata", "vlm", "graph", "mining", "retrieve", "api", "omniquery"]
    assert "model_not_found" in run.error
