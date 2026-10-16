from mgx.api.app import create_app

PLAN = {"main_query": "在上海喝咖啡", "fields": {"location": "上海"}}


def _client(root):
    app = create_app(data_root=root)
    app.config["TESTING"] = True
    return app.test_client()


def test_ask_route_validates_input(ask_run):
    run_id, root = ask_run
    client = _client(root)
    assert client.post(f"/api/runs/{run_id}/ask", json={"question": "  "}).status_code == 400
    assert client.post("/api/runs/nope/ask", json={"question": "咖啡"}).status_code == 404


def test_ask_route_returns_panels(ask_run, monkeypatch):
    run_id, root = ask_run
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", lambda **kw: None)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: PLAN)
    monkeypatch.setattr("mgx.ask.answer.default_generate", lambda prompt, images: "上海 [P1]")
    resp = _client(root).post(f"/api/runs/{run_id}/ask", json={"question": "我在上海喝过咖啡吗"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert [p["method"] for p in body["panels"]] == ["graph", "baseline"]
    assert body["panels"][0]["answer"] == "上海 [P1]"
    assert body["panels"][1]["cited_photo_ids"] == [1]


def test_ask_route_rejects_dot_segments(ask_run, monkeypatch):
    _, root = ask_run
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", lambda **kw: None)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: PLAN)
    monkeypatch.setattr("mgx.ask.answer.default_generate", lambda prompt, images: "上海 [P1]")
    client = _client(root)
    for path in ("/api/runs/../ask", "/api/runs/./ask"):
        resp = client.post(path, json={"question": "咖啡"})
        assert resp.status_code == 404
        assert resp.get_json() == {"error": "run not found"}


def test_ask_route_rejects_non_object_body(ask_run):
    run_id, root = ask_run
    resp = _client(root).post(f"/api/runs/{run_id}/ask", json=["咖啡"])
    assert resp.status_code == 400
    assert resp.get_json() == {"error": "question is required"}
