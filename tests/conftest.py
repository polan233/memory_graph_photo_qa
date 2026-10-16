import json

import pytest

from mgx.baseline.store import connect_baseline_db, insert_photo_info
from mgx.graph.context_units import refresh_context_text_units_for_nodes, text_hash
from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.manifest import create_run, run_dir

TAGGED_TIMES = {1: "2025-07-12T10:00:00", 2: "2025-07-12T19:00:00", 3: "2025-08-01T09:00:00"}
TAGGED_UNITS = [
    (1, "location", "火锅店"), (2, "location", "火锅馆"), (3, "location", "海边"),
    (1, "event", "聚餐"), (2, "event", "聚餐"),
    (1, "time", "夏季"), (2, "time", "夏季"), (3, "time", "夏季"),
]


def insert_alias_unit(conn, photo_id, kind, text):
    conn.execute(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (?, ?, 'alias', ?, ?, ?, '{}', 'now')",
        (photo_id, photo_id, kind, text, text_hash(text)),
    )


@pytest.fixture
def tagged_graph(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id, ts in TAGGED_TIMES.items():
        payload = {
            "photo_id": photo_id,
            "time": {"absolute": ts, "year": int(ts[:4]), "month": int(ts[5:7]), "day": int(ts[8:10])},
            "location": {"full": "厦门市思明区", "admin": {"city": "厦门市"}},
            "ai_event": f"事件{photo_id}",
            "environment": f"环境{photo_id}",
            "all_text": f"招牌{photo_id}",
        }
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    for photo_id, kind, text in TAGGED_UNITS:
        insert_alias_unit(conn, photo_id, kind, text)
    conn.execute(
        "INSERT INTO consolidated_entities (id, entity_type, entity_kind, canonical_label, source_ids_json, extra_json, confidence, created_at)"
        " VALUES ('alias_location_x', 'text_alias', 'location', '火锅店', '[]', ?, 0.9, 'now')",
        (json.dumps({"variants": ["火锅店", "火锅馆"]}, ensure_ascii=False),),
    )
    for unit_id, photo_id, source_id in [(1, 1, "f1"), (2, 2, "f2")]:
        conn.execute(
            "INSERT INTO context_visual_units (id, node_id, photo_id, unit_type, source_id, created_at)"
            " VALUES (?, ?, ?, 'face', ?, 'now')",
            (unit_id, photo_id, photo_id, source_id),
        )
    conn.execute(
        "INSERT INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, extra_json, confidence, created_at)"
        " VALUES ('person_a', 'person', '人物#1', '[\"f1\", \"f2\"]', '{\"unit_ids\": [1, 2]}', 0.9, 'now')"
    )
    conn.commit()
    return conn


ASK_VOCAB = ("咖啡", "爬山", "海边", "聚会", "上海", "厦门", "黄山", "夜晚", "下午", "星巴克", "杯", "树", "贝壳", "蛋糕", "餐厅", "海滩", "山")
ASK_PHOTOS = {
    1: {"event": "在咖啡馆喝咖啡", "environment": "室内咖啡馆", "objects": ["咖啡杯"], "ai_time": "下午",
        "text_blocks": ["星巴克"], "city": "上海市", "province": "上海市", "date": "2024-03-01"},
    2: {"event": "爬山", "environment": "山间步道", "objects": ["树"], "ai_time": "清晨",
        "text_blocks": [], "city": "黄山市", "province": "安徽省", "date": "2023-06-15"},
    3: {"event": "海边散步", "environment": "海滩", "objects": ["贝壳"], "ai_time": "夏天傍晚",
        "text_blocks": [], "city": "厦门市", "province": "福建省", "date": "2023-07-20"},
    4: {"event": "朋友聚会", "environment": "餐厅", "objects": ["蛋糕"], "ai_time": "夜晚",
        "text_blocks": [], "city": "上海市", "province": "上海市", "date": "2024-03-01"},
}
# address_edge stored target→source on purpose: expansion must read both directions.
ASK_EDGES = [("address_edge", 4, 1, 0.9), ("ai_event_edge", 2, 3, 0.85), ("environment_edge", 1, 2, 0.5), ("time_day_edge", 1, 4, 1.0)]
ASK_GRAPH_KNOWLEDGE = [
    ("k_pat", "pattern", "常去上海咖啡馆", "用户经常在上海的咖啡馆喝咖啡"),
    ("k_win", "baseline", "喜欢爬山", "用户周末会去黄山爬山"),
    ("k_odd", "omniquery", "上海咖啡", "图谱不应读取这一条"),
]
ASK_BASELINE_KNOWLEDGE = [
    ("b_omni", "omniquery", "上海喝咖啡", "用户在上海喝咖啡"),
    ("b_odd", "pattern", "上海咖啡", "baseline 不应读取这一条"),
]


def ask_vec(text):
    return [1.0 if w in text else 0.0 for w in ASK_VOCAB] + [0.01]


@pytest.fixture
def ask_embed(monkeypatch):
    calls = []

    def fake(texts):
        calls.append(list(texts))
        return [ask_vec(t) for t in texts]

    for target in ("mgx.ask.index.embed_texts", "mgx.graph.context_units.embed_texts", "mgx.retrieve.nl.embed_texts"):
        monkeypatch.setattr(target, fake)
    return calls


def _insert_knowledge(conn, rows):
    for kid, ktype, title, summary in rows:
        conn.execute(
            "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES (?, ?, ?, ?, '{}', 'now')",
            (kid, ktype, title, summary),
        )


@pytest.fixture
def ask_run(tmp_path, monkeypatch, ask_embed):
    from PIL import Image

    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    paths = {}
    for pid in ASK_PHOTOS:
        paths[pid] = tmp_path / f"p{pid}.jpg"
        Image.new("RGB", (64, 48), (pid * 40, 80, 120)).save(paths[pid])
    run_id = create_run(list(paths.values()), data_root=tmp_path)
    rdir = run_dir(run_id, data_root=tmp_path)
    (rdir / "graph.db").unlink(missing_ok=True)
    graph = connect_graph_db(rdir / "graph.db")
    nodes = []
    for pid, info in ASK_PHOTOS.items():
        admin = canonical_admin(
            {"formatted_address": f"中国{info['city']}", "country": "中国", "province": info["province"], "city": info["city"]},
            "amap",
        )
        y, m, d = (int(x) for x in info["date"].split("-"))
        payload = {
            "photo_id": pid, "image_path": str(paths[pid]),
            "time": {"absolute": f"{info['date']}T10:00:00", "year": y, "month": m, "day": d},
            "location": {"full": f"中国{info['city']}", "admin": admin},
            "ai_event": info["event"], "ai_time": info["ai_time"], "environment": info["environment"],
            "objects": info["objects"], "text_blocks": info["text_blocks"], "all_text": "\n".join(info["text_blocks"]),
        }
        graph.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
                      (pid, pid, json.dumps(payload, ensure_ascii=False)))
        nodes.append(ExplorerNode(pid, pid, payload))
    refresh_context_text_units_for_nodes(graph, nodes)
    for table, src, dst, weight in ASK_EDGES:
        graph.execute(f"INSERT INTO {table} (id, source_node_id, target_node_id, weight) VALUES (?, ?, ?, ?)",
                      (f"{table}_{src}_{dst}", src, dst, weight))
    _insert_knowledge(graph, ASK_GRAPH_KNOWLEDGE)
    graph.commit()
    graph.close()
    base = connect_baseline_db(rdir / "baseline.db")
    for pid, info in ASK_PHOTOS.items():
        insert_photo_info(base, {
            "photo_id": pid, "jpeg_path": str(paths[pid]), "exif_time": f"{info['date']}T10:00:00",
            "address_full": f"中国{info['city']}", "objects": info["objects"], "environment": info["environment"],
            "activity": info["event"], "caption": info["event"], "text_blocks": info["text_blocks"],
            "all_text": "\n".join(info["text_blocks"]), "fuzzy_time": info["ai_time"], "fuzzy_location": info["environment"],
        })
    _insert_knowledge(base, ASK_BASELINE_KNOWLEDGE)
    base.commit()
    base.close()
    return run_id, tmp_path
