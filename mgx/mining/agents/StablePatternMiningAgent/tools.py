"""Stable Pattern Mining Agent — MCP Tool 实现。

7 个工具：
- scan_time_patterns / scan_location_patterns / scan_people_patterns / scan_event_patterns
- scan_activity_clusters (embedding 聚类)
- cross_analyze (维度交叉)
- output_stable_pattern (持久化)
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone

from claude_agent_sdk import create_sdk_mcp_server, tool

TOOL_NAMES = [
    "scan_time_patterns",
    "scan_location_patterns",
    "scan_people_patterns",
    "scan_event_patterns",
    "scan_activity_clusters",
    "cross_analyze",
    "output_stable_pattern",
    "suggest_stable_exploration_plan",
]


# ═══════════════════════════════════════════════════════════════════════════
# 扫描函数
# ═══════════════════════════════════════════════════════════════════════════

def _scan_time_patterns(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT payload_json FROM nodes WHERE type='memory'").fetchall()
    total = len(rows)
    year_dist: dict[str, int] = {}
    season_dist: dict[str, int] = {}
    month_dist: dict[str, int] = {}
    weekday_count, weekend_count = 0, 0
    time_of_day: dict[str, int] = {"凌晨(0-6)": 0, "上午(6-12)": 0, "下午(12-18)": 0, "晚上(18-24)": 0}
    dates: list[str] = []

    for r in rows:
        payload = json.loads(r["payload_json"])
        t_obj = payload.get("time") or {}
        absolute = t_obj.get("absolute", "")
        year = t_obj.get("year")
        month = t_obj.get("month")
        if year:
            yk = str(year)
            year_dist[yk] = year_dist.get(yk, 0) + 1
        if month:
            mk = f"{month:02d}"
            month_dist[mk] = month_dist.get(mk, 0) + 1
            if 3 <= month <= 5:
                season_dist["春"] = season_dist.get("春", 0) + 1
            elif 6 <= month <= 8:
                season_dist["夏"] = season_dist.get("夏", 0) + 1
            elif 9 <= month <= 11:
                season_dist["秋"] = season_dist.get("秋", 0) + 1
            else:
                season_dist["冬"] = season_dist.get("冬", 0) + 1
        if absolute:
            dates.append(absolute[:10])
            try:
                dt = datetime.fromisoformat(absolute)
                if dt.weekday() < 5:
                    weekday_count += 1
                else:
                    weekend_count += 1
                h = dt.hour
                if h < 6:
                    time_of_day["凌晨(0-6)"] += 1
                elif h < 12:
                    time_of_day["上午(6-12)"] += 1
                elif h < 18:
                    time_of_day["下午(12-18)"] += 1
                else:
                    time_of_day["晚上(18-24)"] += 1
            except (ValueError, OSError):
                pass

    date_range = None
    if dates:
        sdates = sorted(dates)
        date_range = {"start": sdates[0], "end": sdates[-1]}

    alias_rows = conn.execute(
        "SELECT text, COUNT(DISTINCT photo_id) AS cnt FROM context_text_units "
        "WHERE unit_type='alias' AND alias_kind='time' GROUP BY text ORDER BY cnt DESC LIMIT 20"
    ).fetchall()

    return {
        "total_photos": total,
        "date_range": date_range,
        "year_dist": dict(sorted(year_dist.items())),
        "season_dist": season_dist,
        "month_dist": dict(sorted(month_dist.items())),
        "weekday_vs_weekend": {"weekday": weekday_count, "weekend": weekend_count},
        "time_of_day": time_of_day,
        "time_aliases_top": [{"label": r["text"], "count": r["cnt"]} for r in alias_rows],
    }


def _scan_location_patterns(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT payload_json FROM nodes WHERE type='memory'").fetchall()
    by_city: dict[str, int] = {}
    by_ai_type: dict[str, int] = {}
    cities: set[str] = set()

    for r in rows:
        payload = json.loads(r["payload_json"])
        loc = payload.get("location") or {}
        admin = loc.get("admin") or {}
        city = admin.get("city", "")
        if city:
            by_city[city] = by_city.get(city, 0) + 1
            cities.add(city)
        ai_loc = payload.get("ai_location", "")
        if ai_loc and ai_loc.strip():
            by_ai_type[ai_loc.strip()] = by_ai_type.get(ai_loc.strip(), 0) + 1

    alias_rows = conn.execute(
        "SELECT text, COUNT(DISTINCT photo_id) AS cnt FROM context_text_units "
        "WHERE unit_type='alias' AND alias_kind='location' GROUP BY text ORDER BY cnt DESC LIMIT 20"
    ).fetchall()

    return {
        "by_city": dict(sorted(by_city.items(), key=lambda x: -x[1])[:20]),
        "by_ai_type": dict(sorted(by_ai_type.items(), key=lambda x: -x[1])[:30]),
        "location_aliases_top": [{"label": r["text"], "count": r["cnt"]} for r in alias_rows],
        "unique_cities": len(cities),
    }


def _scan_people_patterns(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT text, COUNT(DISTINCT photo_id) AS cnt FROM context_text_units "
        "WHERE unit_type='alias' AND alias_kind='person' GROUP BY text ORDER BY cnt DESC"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM nodes WHERE type='memory'").fetchone()[0]
    total = max(total, 1)
    return {
        "person_aliases_top": [
            {"name": r["text"], "count": r["cnt"], "ratio": round(r["cnt"] / total, 3)}
            for r in rows[:30]
        ],
        "total_distinct_people": len(rows),
    }


def _scan_event_patterns(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT text, COUNT(DISTINCT photo_id) AS cnt FROM context_text_units "
        "WHERE unit_type='ai_semantic' AND alias_kind='event' GROUP BY text ORDER BY cnt DESC"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM nodes WHERE type='memory'").fetchone()[0]
    total = max(total, 1)
    return {
        "event_labels_top": [
            {"label": r["text"], "count": r["cnt"], "ratio": round(r["cnt"] / total, 3)}
            for r in rows[:30]
        ],
        "total_event_photos": sum(r["cnt"] for r in rows),
    }


def _output_stable_pattern(conn: sqlite3.Connection, args: dict) -> dict:
    import uuid
    from mgx.graph.common import embed_texts

    title = str(args.get("title", "")).strip()
    summary = str(args.get("summary", "")).strip()
    confidence = float(args.get("confidence", 0.7))
    evidence = str(args.get("evidence", "")).strip()

    if not title or not summary:
        return {"content": [{"type": "text", "text": "title 和 summary 不能为空。"}]}

    k_id = f"sp_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    knowledge_data = {"title": title, "summary": summary, "evidence": evidence, "source": "stable"}

    title_vec = embed_texts([title])[0]
    title_embedding_json = json.dumps(title_vec)

    conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, confidence, title_embedding_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (k_id, "pattern", title, summary, json.dumps(knowledge_data, ensure_ascii=False), confidence, title_embedding_json, now),
    )
    conn.commit()
    return {"content": [{"type": "text", "text": f"已保存 pattern: {title}"}]}


# ═══════════════════════════════════════════════════════════════════════════
# 8. suggest_stable_exploration_plan — 探索路线图
# ═══════════════════════════════════════════════════════════════════════════

def suggest_stable_exploration_plan(conn, args):
    """预扫描所有维度，返回探索路线图：各维度集中度 + top 值 + 建议交叉对。"""
    time_data = _scan_time_patterns(conn)
    loc_data = _scan_location_patterns(conn)
    people_data = _scan_people_patterns(conn)
    event_data = _scan_event_patterns(conn)
    cluster_data = _scan_activity_clusters(conn, {"drill_down_cluster_id": ""})

    total = time_data.get("total_photos", 1)

    # Location concentration: top 3 cities' ratio
    by_city = loc_data.get("by_city", {})
    loc_concentration = sum(sorted(by_city.values(), reverse=True)[:3]) / max(total, 1) if by_city else 0.0

    # Activity concentration
    clusters = cluster_data.get("clusters", [])
    cluster_ratios = [c["ratio"] for c in clusters[:5] if isinstance(c.get("ratio"), (int, float))]
    activity_concentration = sum(cluster_ratios[:3]) if cluster_ratios else 0.0

    # Social concentration
    top_people = people_data.get("person_aliases_top", [])
    social_concentration = sum(p["ratio"] for p in top_people[:3]) if top_people else 0.0

    # Time concentration
    season_dist = time_data.get("season_dist", {})
    max_season = max(season_dist.values()) if season_dist else 0
    season_concentration = max_season / max(total, 1)

    # Suggested cross pairs
    suggested = []
    if max_season > 0:
        top_season = max(season_dist, key=season_dist.get)
        top_ai = sorted(loc_data.get("by_ai_type", {}).items(), key=lambda x: -x[1])
        if top_ai:
            suggested.append({"dim_a": "time_season", "dim_b": "location_ai_type",
                              "rationale": f"{top_season}季占比{max_season/total*100:.0f}%, 值得与{top_ai[0][0]}交叉"})
    if top_people:
        top_p = top_people[0]
        suggested.append({"dim_a": "time_weekday", "dim_b": "person",
                          "rationale": f"最高频人物{top_p['name']}占{top_p['ratio']*100:.0f}%, 值得与时间/地点交叉"})
    if cluster_ratios:
        top_c = clusters[0]
        suggested.append({"dim_a": "time_season", "dim_b": "person",
                          "rationale": f"最高频聚类{top_c.get('label','?')}占{top_c.get('ratio',0)*100:.0f}%, 值得与时间交叉"})

    return {
        "total_photos": total,
        "date_range": time_data.get("date_range", {}),
        "location": {
            "by_city_top": sorted(by_city.items(), key=lambda x: -x[1])[:5] if by_city else [],
            "by_ai_type_top": sorted(loc_data.get("by_ai_type", {}).items(), key=lambda x: -x[1])[:5],
            "concentration": round(loc_concentration, 3),
        },
        "activity": {
            "top_clusters": [{"label": c.get("label","?"), "count": c.get("count",0), "ratio": c.get("ratio",0)} for c in clusters[:5]],
            "concentration": round(activity_concentration, 3),
        },
        "social": {
            "top_people": [{"name": p["name"], "count": p["count"], "ratio": p["ratio"]} for p in top_people[:5]],
            "concentration": round(social_concentration, 3),
        },
        "time": {
            "season_concentration": round(season_concentration, 3),
            "top_months": sorted(time_data.get("month_dist", {}).items(), key=lambda x: -x[1])[:3],
            "top_time_of_day": sorted(time_data.get("time_of_day", {}).items(), key=lambda x: -x[1])[:3],
        },
        "suggested_cross_pairs": suggested,
    }


# ═══════════════════════════════════════════════════════════════════════════
# scan_activity_clusters — embedding 语义聚类
# ═══════════════════════════════════════════════════════════════════════════

def _scan_activity_clusters(conn: sqlite3.Connection, args: dict) -> dict:
    from mgx.graph.common import embed_texts

    drill_down = args.get("drill_down_cluster_id")

    texts_info: list[dict] = []

    # ai_event from payload_json
    node_rows = conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
    for r in node_rows:
        payload = json.loads(r["payload_json"])
        ai_event = payload.get("ai_event", "")
        if ai_event and ai_event.strip():
            texts_info.append({
                "text": ai_event.strip(),
                "source": "ai_event",
                "photo_id": r["photo_id"],
                "exif_time": (payload.get("time") or {}).get("absolute", ""),
            })

    # context_text_units
    ctx_rows = conn.execute(
        "SELECT photo_id, text, unit_type, payload_json FROM context_text_units "
        "WHERE unit_type IN ('ai_semantic','this_photo_memory','related_memory','raw_narration')"
    ).fetchall()
    for r in ctx_rows:
        text = (r["text"] or "").strip()
        if not text or len(text) < 2:
            continue
        source = r["unit_type"]
        texts_info.append({
            "text": text,
            "source": source,
            "photo_id": r["photo_id"],
            "exif_time": "",
        })

    if not texts_info:
        return {"total_texts": 0, "total_clusters": 0, "clusters": []}

    texts = [t["text"] for t in texts_info]
    vectors = embed_texts(texts)

    n = len(texts)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        vi = vectors[i]
        if vi is None:
            continue
        for j in range(i + 1, n):
            vj = vectors[j]
            if vj is None:
                continue
            dot = sum(vi[k] * vj[k] for k in range(len(vi)))
            ni = sum(x * x for x in vi) ** 0.5
            nj = sum(x * x for x in vj) ** 0.5
            if ni > 0 and nj > 0 and dot / (ni * nj) > 0.75:
                union(i, j)

    clusters_map: dict[int, list[int]] = {}
    for i in range(n):
        root = find(i)
        clusters_map.setdefault(root, []).append(i)

    if drill_down:
        for root, indices in clusters_map.items():
            cid = f"c{root:04d}"
            if cid == drill_down:
                items = [texts_info[i] for i in indices]
                text_counter: Counter = Counter(t["text"] for t in items)
                label = text_counter.most_common(1)[0][0]
                return {
                    "cluster_id": cid,
                    "label": label,
                    "count": len(items),
                    "texts": sorted(items, key=lambda x: x["text"]),
                }
        return {"error": f"cluster {drill_down} not found"}

    clusters_out = []
    for root, indices in clusters_map.items():
        if len(indices) < 3:
            continue
        cid = f"c{root:04d}"
        items = [texts_info[i] for i in indices]
        text_counter = Counter(t["text"] for t in items)
        label = text_counter.most_common(1)[0][0]
        sample_texts = [t for t, _ in text_counter.most_common(4)]
        clusters_out.append({
            "cluster_id": cid,
            "label": label,
            "count": len(items),
            "ratio": round(len(items) / n, 3),
            "sample_texts": sample_texts,
        })

    clusters_out.sort(key=lambda c: -c["count"])

    return {
        "total_texts": n,
        "total_clusters": len(clusters_out),
        "clusters": clusters_out[:30],
    }


# ═══════════════════════════════════════════════════════════════════════════
# cross_analyze — 维度交叉统计
# ═══════════════════════════════════════════════════════════════════════════

def _resolve_dim(conn: sqlite3.Connection, dim: str):
    results: list[dict] = []

    time_dims = {"time_year", "time_season", "time_month", "time_weekday", "time_of_day"}
    if dim in time_dims:
        rows = conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
        for r in rows:
            payload = json.loads(r["payload_json"])
            t = payload.get("time") or {}
            val = None
            if dim == "time_year":
                v = t.get("year")
                val = str(v) if v else None
            elif dim == "time_month":
                v = t.get("month")
                val = f"{v:02d}" if v else None
            elif dim in ("time_season", "time_weekday", "time_of_day"):
                absolute = t.get("absolute", "")
                if absolute:
                    try:
                        dt = datetime.fromisoformat(absolute)
                        if dim == "time_season":
                            m = dt.month
                            if 3 <= m <= 5: val = "春"
                            elif 6 <= m <= 8: val = "夏"
                            elif 9 <= m <= 11: val = "秋"
                            else: val = "冬"
                        elif dim == "time_weekday":
                            val = "weekend" if dt.weekday() >= 5 else "weekday"
                        elif dim == "time_of_day":
                            h = dt.hour
                            if h < 6: val = "凌晨"
                            elif h < 12: val = "上午"
                            elif h < 18: val = "下午"
                            else: val = "晚上"
                    except (ValueError, OSError):
                        pass
            if val:
                results.append({"photo_id": r["photo_id"], "val": val})
        return dim, results

    if dim == "location_ai_type":
        rows = conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
        for r in rows:
            payload = json.loads(r["payload_json"])
            val = payload.get("ai_location", "")
            if val and val.strip():
                results.append({"photo_id": r["photo_id"], "val": val.strip()})
        return dim, results

    if dim == "person":
        rows = conn.execute(
            "SELECT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind='person'"
        ).fetchall()
        results = [{"photo_id": r["photo_id"], "val": r["text"]} for r in rows]
        return dim, results

    if dim == "event":
        rows = conn.execute(
            "SELECT photo_id, text FROM context_text_units WHERE unit_type='ai_semantic' AND alias_kind='event'"
        ).fetchall()
        results = [{"photo_id": r["photo_id"], "val": r["text"]} for r in rows]
        return dim, results

    if dim.startswith("activity_cluster:"):
        cluster_id = dim.split(":", 1)[1]
        cluster_data = _scan_activity_clusters(conn, {"drill_down_cluster_id": cluster_id})
        if "error" in cluster_data:
            return dim, []
        texts = cluster_data.get("texts", [])
        photo_ids = set(t["photo_id"] for t in texts if t.get("photo_id"))
        label = cluster_data.get("label", cluster_id)
        results = [{"photo_id": pid, "val": label} for pid in photo_ids]
        return dim, results

    return dim, []


def _cross_analyze(conn: sqlite3.Connection, args: dict) -> dict:
    dim_a = str(args.get("dim_a", "")).strip()
    dim_b = str(args.get("dim_b", "")).strip()
    if not dim_a or not dim_b:
        return {"error": "dim_a 和 dim_b 不能为空"}

    label_a, data_a = _resolve_dim(conn, dim_a)
    label_b, data_b = _resolve_dim(conn, dim_b)

    if not data_a or not data_b:
        return {"error": "某个维度无数据", "dim_a": label_a, "dim_b": label_b}

    map_a: dict[int, list[str]] = {}
    for d in data_a:
        map_a.setdefault(d["photo_id"], []).append(d["val"])
    map_b: dict[int, list[str]] = {}
    for d in data_b:
        map_b.setdefault(d["photo_id"], []).append(d["val"])

    pair_counts: Counter = Counter()
    for pid in set(map_a) & set(map_b):
        for va in map_a[pid]:
            for vb in map_b[pid]:
                pair_counts[(va, vb)] += 1

    table = [
        {"dim_a_val": va, "dim_b_val": vb, "count": c}
        for (va, vb), c in pair_counts.most_common(200)
    ]
    top_pairs = [
        {"dim_a_val": va, "dim_b_val": vb, "count": c}
        for (va, vb), c in pair_counts.most_common(20)
    ]

    return {"dim_a": label_a, "dim_b": label_b, "table": table, "top_pairs": top_pairs}


# ═══════════════════════════════════════════════════════════════════════════
# MCP Server 工厂
# ═══════════════════════════════════════════════════════════════════════════

def build_stable_pattern_mcp_server(graph_db_path: str):
    from mgx.graph.schema import connect_graph_db

    def _connect():
        conn = connect_graph_db(graph_db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _make_tool(name, description, param_schema, impl_fn):
        async def wrapper(args):
            conn = _connect()
            try:
                result = impl_fn(conn, args)
                return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
            finally:
                conn.close()
        return tool(name, description, param_schema)(wrapper)

    scan_time = _make_tool(
        "scan_time_patterns",
        "扫描时间维度完整分布：年份、季节、月份、周末/工作日、时段、时间别名、时间范围。",
        {},
        lambda conn, args: _scan_time_patterns(conn),
    )
    scan_location = _make_tool(
        "scan_location_patterns",
        "扫描地点维度分布：城市频次、AI 地点类型（如'餐厅''海边''校园'）、地点别名、独立城市数。",
        {},
        lambda conn, args: _scan_location_patterns(conn),
    )
    scan_people = _make_tool(
        "scan_people_patterns",
        "扫描人物出现频率排名：每个人物的出现次数和占比。",
        {},
        lambda conn, args: _scan_people_patterns(conn),
    )
    scan_event = _make_tool(
        "scan_event_patterns",
        "扫描 AI 事件标签分布（精确字符串分组）。如需语义合并，建议改用 scan_activity_clusters。",
        {},
        lambda conn, args: _scan_event_patterns(conn),
    )
    scan_clusters = _make_tool(
        "scan_activity_clusters",
        "对所有活动/叙述文本做 embedding 语义聚类。不传参数返回聚类摘要（cluster_id/label/count/ratio/sample_texts）。传入 drill_down_cluster_id 返回该簇全部文本明细。",
        {},
        lambda conn, args: _scan_activity_clusters(conn, args),
    )
    cross = _make_tool(
        "cross_analyze",
        "两维度交叉统计分析。维度名: time_year/time_season/time_month/time_weekday/time_of_day/location_ai_type/person/event/activity_cluster:<id>。示例: cross_analyze('time_season','location_ai_type')",
        {"dim_a": str, "dim_b": str},
        lambda conn, args: _cross_analyze(conn, args),
    )
    output_p = _make_tool(
        "output_stable_pattern",
        "保存一条稳定规律到数据库。参数: title(2-10字标题), summary(1-3句含具体数字的总结), confidence(0.55-0.95), evidence(推理依据和数据来源)。",
        {"title": str, "summary": str, "confidence": float, "evidence": str},
        lambda conn, args: _output_stable_pattern(conn, args),
    )
    t8 = _make_tool(
        "suggest_stable_exploration_plan",
        "预扫描所有维度，返回探索路线图：各维度集中度、top值、建议的交叉分析对。调用后获得完整探索路线图，建议第二步必调。",
        {},
        suggest_stable_exploration_plan,
    )

    tools = [scan_time, scan_location, scan_people, scan_event, scan_clusters, cross, output_p, t8]
    return create_sdk_mcp_server(name="stable_pattern_mining", version="0.1.0", tools=tools)
