import json

import pytest

from mgx.graph.context_units import text_hash
from mgx.graph.schema import connect_graph_db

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
