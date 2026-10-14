"""Evolving Pattern Mining Agent — MCP 工具实现。

4 个工具：
- list_time_segments (列出按 EXIF 间隔自动切出的时段)
- segment_profile (时间段内维度分布 + 全局 baseline)
- compare_segments (两时间段维度分布对比)
- output_evolving_pattern (持久化演化规律)
"""
from __future__ import annotations

import json
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone

from claude_agent_sdk import create_sdk_mcp_server, tool

from mgx.mining.labels import photo_persons, photo_tags
from mgx.mining.segments import MIN_SEGMENT_PHOTOS, auto_segments

_TAG_DIMS = {"location_alias": "location", "ai_event": "event", "fuzzy_time": "time"}

WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

TOOL_NAMES = ["list_time_segments", "segment_profile", "compare_segments", "output_evolving_pattern", "suggest_exploration_plan"]


# ═══════════════════════════════════════════════════════════════════════════
# 1. list_time_segments
# ═══════════════════════════════════════════════════════════════════════════

def _segment_photo_ids(conn) -> dict[str, set[int]]:
    return {
        s["name"]: s["photo_ids"]
        for s in auto_segments(conn)["segments"]
        if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS
    }


def list_time_segments(conn, args):
    data = auto_segments(conn)
    segments = [s for s in data["segments"] if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS]
    all_photo_ids = set().union(*(s["photo_ids"] for s in segments))
    return {
        "mode": data["mode"],
        "segments": [
            {
                "alias": s["name"],
                "photo_count": len(s["photo_ids"]),
                "exif_range": _compute_exif_range(conn, s["photo_ids"]),
                "unique_dates": len(_collect_unique_dates(conn, s["photo_ids"])),
                "cities": s["cities"],
                "overlap_flag": "standalone",
            }
            for s in segments
        ],
        "global_photo_count": len(all_photo_ids),
        "global_exif_range": _compute_exif_range(conn, all_photo_ids),
    }


def _compute_exif_range(conn, photo_ids: set[int]) -> dict | None:
    if not photo_ids:
        return None
    placeholders = ",".join(["?"] * len(photo_ids))
    rows = conn.execute(
        f"SELECT payload_json FROM nodes WHERE type='memory' AND photo_id IN ({placeholders})",
        list(photo_ids),
    ).fetchall()
    dates = []
    for r in rows:
        payload = json.loads(r["payload_json"])
        t = (payload.get("time") or {}).get("absolute", "")
        if t and len(t) >= 7:
            dates.append(t[:7])
    if not dates:
        return None
    sdates = sorted(dates)
    return {"start": sdates[0], "end": sdates[-1]}


def _collect_unique_dates(conn, photo_ids: set[int]) -> set[str]:
    if not photo_ids:
        return set()
    placeholders = ",".join(["?"] * len(photo_ids))
    rows = conn.execute(
        f"SELECT payload_json FROM nodes WHERE type='memory' AND photo_id IN ({placeholders})",
        list(photo_ids),
    ).fetchall()
    dates = set()
    for r in rows:
        payload = json.loads(r["payload_json"])
        t = (payload.get("time") or {}).get("absolute", "")
        if t and len(t) >= 10:
            dates.add(t[:10])
    return dates


# ═══════════════════════════════════════════════════════════════════════════
# 2. _resolve_photo_ids — time spec → photo_id set
# ═══════════════════════════════════════════════════════════════════════════

def _resolve_photo_ids(spec: str, conn) -> set[int]:
    if not spec or not spec.strip():
        return set()
    spec = spec.strip()

    # 1. Automatic segment name (from list_time_segments)
    segment_ids = _segment_photo_ids(conn).get(spec)
    if segment_ids:
        return set(segment_ids)

    # 2. Pure year "2025"
    if spec.isdigit() and len(spec) == 4:
        rows = conn.execute(
            "SELECT photo_id FROM nodes WHERE type='memory' "
            "AND CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=?",
            (int(spec),),
        ).fetchall()
        return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    # 3. YYYY-MM format "2025-03"
    if "-" in spec and not spec.startswith("-"):
        parts = spec.split("-", 1)
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            year, month = int(parts[0]), int(parts[1])
            rows = conn.execute(
                "SELECT photo_id FROM nodes WHERE type='memory' "
                "AND CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=? "
                "AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER)=?",
                (year, month),
            ).fetchall()
            return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    # 4. Pure month "03"
    if spec.isdigit() and len(spec) == 2:
        rows = conn.execute(
            "SELECT photo_id FROM nodes WHERE type='memory' "
            "AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER)=?",
            (int(spec),),
        ).fetchall()
        return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    # 5. YYYY_H1 / YYYY_H2 half-year
    if "_H" in spec and len(spec) == 7:
        year_str, half = spec.split("_H", 1)
        if year_str.isdigit() and half in ("1", "2"):
            y = int(year_str)
            m_start = 1 if half == "1" else 7
            m_end = 6 if half == "1" else 12
            rows = conn.execute(
                "SELECT photo_id FROM nodes WHERE type='memory' "
                "AND CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=? "
                "AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER) BETWEEN ? AND ?",
                (y, m_start, m_end),
            ).fetchall()
            return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    # 5b. YYYY春/夏/秋/冬 season format "2025冬"
    if len(spec) == 5 and spec[:4].isdigit() and spec[4:] in ("春", "夏", "秋", "冬"):
        y = int(spec[:4])
        season = spec[4:]
        season_months = {"春": (3, 5), "夏": (6, 8), "秋": (9, 11), "冬": (12, 2)}
        m_start, m_end = season_months[season]
        if season == "冬":
            rows = conn.execute(
                "SELECT photo_id FROM nodes WHERE type='memory' "
                "AND ("
                "  (CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=? "
                "   AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER) IN (12))"
                "  OR"
                "  (CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=? "
                "   AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER) IN (1, 2))"
                ")",
                (y, y + 1),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT photo_id FROM nodes WHERE type='memory' "
                "AND CAST(json_extract(payload_json, '$.time.year') AS INTEGER)=? "
                "AND CAST(json_extract(payload_json, '$.time.month') AS INTEGER) BETWEEN ? AND ?",
                (y, m_start, m_end),
            ).fetchall()
        return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    # 6. YYYY-MM:YYYY-MM range format
    if ":" in spec and not spec.startswith(":") and "-" in spec:
        parts = spec.split(":", 1)
        if len(parts) == 2:
            a_ym = parts[0].strip().split("-")
            b_ym = parts[1].strip().split("-")
            if len(a_ym) == 2 and len(b_ym) == 2 and all(p.isdigit() for p in a_ym + b_ym):
                y1, m1 = int(a_ym[0]), int(a_ym[1])
                y2, m2 = int(b_ym[0]), int(b_ym[1])
                absolute_start = y1 * 12 + (m1 - 1)  # months since epoch
                absolute_end = y2 * 12 + (m2 - 1)
                if absolute_start > absolute_end:
                    y1, m1, y2, m2 = y2, m2, y1, m1
                rows = conn.execute(
                    "SELECT photo_id FROM nodes WHERE type='memory' "
                    "AND CAST(json_extract(payload_json, '$.time.year') AS INTEGER)*12 "
                    "+ CAST(json_extract(payload_json, '$.time.month') AS INTEGER) - 1 "
                    "BETWEEN ? AND ?",
                    (y1 * 12 + (m1 - 1), y2 * 12 + (m2 - 1)),
                ).fetchall()
                return {int(row["photo_id"]) for row in rows if row["photo_id"] is not None}

    return set()


# ═══════════════════════════════════════════════════════════════════════════
# 3. segment_profile
# ═══════════════════════════════════════════════════════════════════════════

def segment_profile(conn, args):
    alias = str(args.get("alias", "")).strip()
    dimension = str(args.get("dimension", "")).strip()
    if not alias or not dimension:
        return {"error": "alias 和 dimension 不能为空。"}

    photo_ids = _resolve_photo_ids(alias, conn)
    if not photo_ids:
        return {"error": f"未找到时间段: {alias}"}

    distribution = _compute_distribution(photo_ids, dimension, conn)
    global_distribution = _compute_distribution(None, dimension, conn)

    return {
        "alias": alias,
        "photo_count": len(photo_ids),
        "dimension": dimension,
        "distribution": distribution,
        "global_distribution": global_distribution,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. _compute_distribution — per-dimension distribution
# ═══════════════════════════════════════════════════════════════════════════

def _dimension_lookup(conn, dimension: str) -> dict[int, list[str]] | None:
    if dimension in _TAG_DIMS:
        return photo_tags(conn, _TAG_DIMS[dimension])
    if dimension == "person":
        return photo_persons(conn)
    return None


def _row_values(row, dimension: str, lookup) -> list[str]:
    if lookup is not None:
        return lookup.get(int(row["photo_id"]), [])
    return _extract_dim_values(json.loads(row["payload_json"]), dimension)


def _compute_distribution(photo_ids, dimension: str, conn):
    if photo_ids is None:
        rows = conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'").fetchall()
    else:
        if not photo_ids:
            return []
        placeholders = ",".join(["?"] * len(photo_ids))
        rows = conn.execute(
            f"SELECT photo_id, payload_json FROM nodes WHERE type='memory' AND photo_id IN ({placeholders})",
            list(photo_ids),
        ).fetchall()
    lookup = _dimension_lookup(conn, dimension)
    counter = Counter(v for r in rows for v in _row_values(r, dimension, lookup) if v)
    total = sum(counter.values()) or 1
    return [
        {"value": val, "count": cnt, "pct": f"{round(cnt / total * 100, 1):.1f}%"}
        for val, cnt in counter.most_common(20)
    ]


def _extract_dim_values(payload: dict, dimension: str) -> list[str]:
    if dimension in ("location_city", "location_province", "location_district"):
        loc = payload.get("location") or {}
        admin = loc.get("admin") or {}
        key = {"location_city": "city", "location_province": "province", "location_district": "district"}[dimension]
        val = admin.get(key, "")
        return [val] if val and str(val).strip() else []

    if dimension == "ai_location":
        raw = payload.get("ai_location", "")
        if not raw or not str(raw).strip():
            return []
        return [s.strip() for s in str(raw).split(",") if s.strip()]

    t = payload.get("time") or {}
    if dimension == "time_year":
        y = t.get("year")
        return [str(y)] if y is not None else []

    if dimension == "time_season":
        m = t.get("month")
        if not m:
            return []
        if 3 <= m <= 5:
            return ["春"]
        elif 6 <= m <= 8:
            return ["夏"]
        elif 9 <= m <= 11:
            return ["秋"]
        else:
            return ["冬"]

    if dimension == "time_month":
        y = t.get("year")
        m = t.get("month")
        if y is not None and m is not None:
            return [f"{y}-{m:02d}"]
        return []

    if dimension == "time_weekday":
        absolute = t.get("absolute", "")
        if not absolute:
            return []
        try:
            dt = datetime.fromisoformat(absolute)
            return [WEEKDAY_NAMES[dt.weekday()]]
        except (ValueError, OSError):
            return []

    if dimension == "time_of_day":
        h = t.get("hour")
        if h is None:
            absolute = t.get("absolute", "")
            if absolute:
                try:
                    h = datetime.fromisoformat(absolute).hour
                except (ValueError, OSError):
                    pass
        if h is not None:
            if h < 6:
                return ["凌晨"]
            elif h < 12:
                return ["上午"]
            elif h < 18:
                return ["下午"]
            else:
                return ["晚上"]
        return []

    return []


# ═══════════════════════════════════════════════════════════════════════════
# 内部: _extract_counts — 返回 raw Counter（用于 compare_segments）
# ═══════════════════════════════════════════════════════════════════════════

def _extract_counts(photo_ids: set[int], dimension: str, conn) -> Counter:
    if not photo_ids:
        return Counter()
    placeholders = ",".join(["?"] * len(photo_ids))
    rows = conn.execute(
        f"SELECT photo_id, payload_json FROM nodes WHERE type='memory' AND photo_id IN ({placeholders})",
        list(photo_ids),
    ).fetchall()
    lookup = _dimension_lookup(conn, dimension)
    return Counter(v for r in rows for v in _row_values(r, dimension, lookup) if v)


# ═══════════════════════════════════════════════════════════════════════════
# 5. compare_segments
# ═══════════════════════════════════════════════════════════════════════════

def compare_segments(conn, args):
    alias_a = str(args.get("alias_a", "")).strip()
    alias_b = str(args.get("alias_b", "")).strip()
    dimension = str(args.get("dimension", "")).strip()
    if not alias_a or not alias_b or not dimension:
        return {"error": "alias_a, alias_b, dimension 不能为空。"}

    ids_a = _resolve_photo_ids(alias_a, conn)
    ids_b = _resolve_photo_ids(alias_b, conn)
    if not ids_a:
        return {"error": f"未找到时间段 A: {alias_a}"}
    if not ids_b:
        return {"error": f"未找到时间段 B: {alias_b}"}

    raw_a = _extract_counts(ids_a, dimension, conn)
    raw_b = _extract_counts(ids_b, dimension, conn)

    all_keys = set(raw_a.keys()) | set(raw_b.keys())
    total_a = sum(raw_a.values()) or 1
    total_b = sum(raw_b.values()) or 1

    comparison = []
    for key in all_keys:
        a_count = raw_a.get(key, 0)
        b_count = raw_b.get(key, 0)
        a_pct = round(a_count / total_a * 100, 1)
        b_pct = round(b_count / total_b * 100, 1)

        if a_count == 0:
            change = "新增"
            direction = "new"
            abs_delta = b_pct
        elif b_count == 0:
            change = "消失"
            direction = "disappeared"
            abs_delta = a_pct
        else:
            delta = b_pct - a_pct
            if delta > 0:
                change = f"↑{abs(delta):.1f}%"
                direction = "increase"
            elif delta < 0:
                change = f"↓{abs(delta):.1f}%"
                direction = "decrease"
            else:
                change = "持平"
                direction = "stable"
            abs_delta = abs(delta)

        comparison.append({
            "value": key,
            "a_count": a_count, "a_pct": f"{a_pct:.1f}%",
            "b_count": b_count, "b_pct": f"{b_pct:.1f}%",
            "change": change,
            "direction": direction,
            "_abs_delta": abs_delta,
        })

    comparison.sort(key=lambda x: -x["_abs_delta"])
    for item in comparison:
        item.pop("_abs_delta", None)

    return {
        "alias_a": alias_a, "alias_b": alias_b,
        "dimension": dimension,
        "a_photo_count": len(ids_a), "b_photo_count": len(ids_b),
        "comparison": comparison,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 6. output_evolving_pattern
# ═══════════════════════════════════════════════════════════════════════════

def output_evolving_pattern(conn, args):
    from mgx.graph.common import embed_texts

    title = str(args.get("title", "")).strip()
    summary = str(args.get("summary", "")).strip()
    change_dim = str(args.get("change_dim", "")).strip()
    before = args.get("before", {})
    after = args.get("after", {})
    key_shift = str(args.get("key_shift", "")).strip()
    confidence = float(args.get("confidence", 0.5))
    evidence = str(args.get("evidence", "")).strip()
    source_segments = args.get("source_segments", [])

    if not title or not summary or not change_dim:
        return {"error": "title、summary、change_dim 不能为空。"}

    k_id = f"ep_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    knowledge_data = {
        "title": title,
        "summary": summary,
        "change_dim": change_dim,
        "before": before,
        "after": after,
        "key_shift": key_shift,
        "evidence": evidence,
        "source_segments": source_segments,
        "source": "evolving",
    }

    title_vec = embed_texts([title])[0]
    title_embedding_json = json.dumps(title_vec)

    conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, confidence, title_embedding_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (k_id, "pattern", title, summary, json.dumps(knowledge_data, ensure_ascii=False), confidence, title_embedding_json, now),
    )
    conn.commit()
    return {"saved": True, "id": k_id, "title": title}


# ═══════════════════════════════════════════════════════════════════════════
# 6a. _quick_divergence_by_ids — 基于 photo_id 集合的快速分歧度计算
# ═══════════════════════════════════════════════════════════════════════════

def _quick_divergence_by_ids(ids_a: set[int], ids_b: set[int], conn) -> float:
    """基于两段 photo_id 集合计算 location_city 分布分歧度 (0-1)。"""
    if not ids_a or not ids_b:
        return 0.0
    cnt_a = _extract_counts(ids_a, "location_city", conn)
    cnt_b = _extract_counts(ids_b, "location_city", conn)
    all_keys = set(cnt_a.keys()) | set(cnt_b.keys())
    total_a = sum(cnt_a.values())
    total_b = sum(cnt_b.values())
    divergence = 0.0
    for k in all_keys:
        pa = cnt_a.get(k, 0) / max(total_a, 1)
        pb = cnt_b.get(k, 0) / max(total_b, 1)
        divergence += abs(pa - pb)
    return divergence / 2.0


# ═══════════════════════════════════════════════════════════════════════════
# 6b. _build_absolute_pairs — 基于绝对 EXIF 时间构建对比对
# ═══════════════════════════════════════════════════════════════════════════

def _build_absolute_pairs(conn, min_photos: int):
    """从所有照片的 EXIF 时间构建多类绝对时间对比对。

    Returns dict with keys:
        absolute_year, absolute_month_cross_year, absolute_season_cross_year,
        adjacent_months, multi_month_2m, multi_month_3m, half_year
    """
    from collections import defaultdict

    all_photos = conn.execute(
        "SELECT photo_id, payload_json FROM nodes WHERE type='memory'"
    ).fetchall()

    # ── build year+month+day index ──
    ym_photos: dict[tuple, set[int]] = defaultdict(set)  # (year, month) -> photo_ids
    yd_photos: dict[tuple, set[int]] = defaultdict(set)  # (year, month, day) -> photo_ids
    year_photos: dict[int, set[int]] = defaultdict(set)
    season_year_photos: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))

    for r in all_photos:
        payload = json.loads(r["payload_json"])
        t = payload.get("time") or {}
        year = t.get("year")
        month = t.get("month")
        day = t.get("day")
        pid = r["photo_id"]
        if year is None:
            continue
        year_photos[year].add(pid)
        if month is not None:
            ym_photos[(year, month)].add(pid)
            if 3 <= month <= 5:
                season = "春"
            elif 6 <= month <= 8:
                season = "夏"
            elif 9 <= month <= 11:
                season = "秋"
            else:
                season = "冬"
            season_year_photos[season][year].add(pid)
            if day is not None:
                yd_photos[(year, month, day)].add(pid)

    ym_keys = sorted(ym_photos.keys())  # [(2025,1), (2025,2), ...]

    # ── helper ──
    def _make_pair(label_a, label_b, ids_a, ids_b, granularity):
        ra = _compute_exif_range(conn, ids_a)
        rb = _compute_exif_range(conn, ids_b)
        return {
            "label_a": label_a, "label_b": label_b,
            "a_count": len(ids_a), "b_count": len(ids_b),
            "a_range": f"{ra['start']}~{ra['end']}" if ra else "?",
            "b_range": f"{rb['start']}~{rb['end']}" if rb else "?",
            "granularity": granularity,
            "divergence_hint": round(_quick_divergence_by_ids(ids_a, ids_b, conn), 3),
        }

    # ═══ 1. Year-over-year (2025 vs 2026) ═══
    absolute_year = []
    years = sorted(year_photos.keys())
    for i, y1 in enumerate(years):
        if len(year_photos[y1]) < min_photos:
            continue
        for y2 in years[i + 1:]:
            if len(year_photos[y2]) >= min_photos:
                absolute_year.append(_make_pair(str(y1), str(y2), year_photos[y1], year_photos[y2], "absolute_year"))
    absolute_year.sort(key=lambda p: -p["divergence_hint"])

    # ═══ 2. Same-month cross-year (2025-03 vs 2026-03) ═══
    absolute_month_cross = []
    for m in range(1, 13):
        years_for_m = sorted(y for (y, mo) in ym_keys if mo == m and len(ym_photos[(y, m)]) >= min_photos)
        for i, y1 in enumerate(years_for_m):
            for y2 in years_for_m[i + 1:]:
                absolute_month_cross.append(_make_pair(f"{y1}-{m:02d}", f"{y2}-{m:02d}", ym_photos[(y1, m)], ym_photos[(y2, m)], "absolute_month_cross_year"))
    absolute_month_cross.sort(key=lambda p: -p["divergence_hint"])

    # ═══ 3. Same-season cross-year ═══
    absolute_season_cross = []
    for season in ["春", "夏", "秋", "冬"]:
        sy = season_year_photos[season]
        sy_years = sorted(y for y in sy if len(sy[y]) >= min_photos)
        for i, y1 in enumerate(sy_years):
            for y2 in sy_years[i + 1:]:
                absolute_season_cross.append(_make_pair(f"{y1}{season}", f"{y2}{season}", sy[y1], sy[y2], "absolute_season_cross_year"))
    absolute_season_cross.sort(key=lambda p: -p["divergence_hint"])

    # ═══ 4. Adjacent months (2025-03 vs 2025-04, up to 3-month gap) ═══
    adjacent_months = []
    for i, (y1, m1) in enumerate(ym_keys):
        if len(ym_photos[(y1, m1)]) < min_photos:
            continue
        for j in range(i + 1, min(i + 4, len(ym_keys))):  # look ahead up to 3 slots
            y2, m2 = ym_keys[j]
            if len(ym_photos[(y2, m2)]) < min_photos:
                continue
            gap = (y2 - y1) * 12 + (m2 - m1)
            if gap > 4:  # no more than 4 months apart
                break
            adjacent_months.append(_make_pair(f"{y1}-{m1:02d}", f"{y2}-{m2:02d}", ym_photos[(y1, m1)], ym_photos[(y2, m2)], "adjacent_months"))
    adjacent_months.sort(key=lambda p: -p["divergence_hint"])

    # ═══ 5. N-month windows (2-month and 3-month sliding) ═══
    def _ym_label(y, m):
        return f"{y}-{m:02d}"

    def _build_windows(win_size: int) -> list:
        windows = []
        i = 0
        while i + win_size <= len(ym_keys):
            chunk = ym_keys[i:i + win_size]
            ids = set()
            for y, m in chunk:
                ids |= ym_photos[(y, m)]
            if len(ids) >= 3:
                start_label = _ym_label(*chunk[0])
                end_label = _ym_label(*chunk[-1])
                windows.append((f"{start_label}:{end_label}", ids))
            i += 1  # sliding step = 1 month
        return windows

    def _window_pairs(win_size: int, granularity: str) -> list:
        windows = _build_windows(win_size)
        pairs = []
        for i, (la, ida) in enumerate(windows):
            if len(ida) < min_photos:
                continue
            for j in range(i + 1, min(i + 6, len(windows))):
                lb, idb = windows[j]
                if len(idb) < min_photos:
                    continue
                if ida & idb:
                    continue
                pairs.append(_make_pair(la, lb, ida, idb, granularity))
        pairs.sort(key=lambda p: -p["divergence_hint"])
        return pairs[:15]

    multi_month_2m = _window_pairs(2, "multi_month_2m")
    multi_month_3m = _window_pairs(3, "multi_month_3m")

    # ═══ 6. Half-year (H1 vs H2 within same year) ═══
    half_year = []
    for year in sorted(set(y for y, m in ym_keys)):
        h1 = set()
        h2 = set()
        for m in range(1, 7):
            if (year, m) in ym_photos:
                h1 |= ym_photos[(year, m)]
        for m in range(7, 13):
            if (year, m) in ym_photos:
                h2 |= ym_photos[(year, m)]
        if len(h1) >= min_photos and len(h2) >= min_photos:
            half_year.append(_make_pair(f"{year}_H1", f"{year}_H2", h1, h2, "half_year"))
    half_year.sort(key=lambda p: -p["divergence_hint"])

    return {
        "absolute_year": absolute_year,
        "absolute_month_cross_year": absolute_month_cross,
        "absolute_season_cross_year": absolute_season_cross,
        "adjacent_months": adjacent_months,
        "multi_month_2m": multi_month_2m,
        "multi_month_3m": multi_month_3m,
        "half_year": half_year,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 6. suggest_exploration_plan
# ═══════════════════════════════════════════════════════════════════════════

def suggest_exploration_plan(conn, args):
    """返回所有值得探索的时间段对比对，按粒度和变化潜力分组。

    帮助 agent 系统性地覆盖所有重要对比，避免遗漏。
    """
    # 1. Automatic segments and their EXIF dates
    segments = [
        {
            "alias": name,
            "photo_count": len(photo_ids),
            "exif_dates": sorted(_collect_unique_dates(conn, photo_ids)),
            "photo_ids": photo_ids,
        }
        for name, photo_ids in _segment_photo_ids(conn).items()
    ]

    # filter: skip segments with < 3 photos
    segments = [s for s in segments if s["photo_count"] >= 3]
    segments.sort(key=lambda s: s["exif_dates"][0] if s["exif_dates"] else "z")

    # Add duration_days and duration_bucket
    def _duration_bucket(dates: list) -> tuple[int, str]:
        if not dates or len(dates) < 2:
            return 0, "point"
        try:
            d1 = dates[0][:10]
            d2 = dates[-1][:10]
            days = (__import__("datetime").datetime.strptime(d2, "%Y-%m-%d")
                    - __import__("datetime").datetime.strptime(d1, "%Y-%m-%d")).days
        except (ValueError, IndexError):
            return 0, "point"
        if days <= 3:
            return days, "point"
        if days <= 14:
            return days, "short"
        if days <= 60:
            return days, "medium"
        if days <= 180:
            return days, "long"
        return days, "extended"

    for s in segments:
        d, bucket = _duration_bucket(s["exif_dates"])
        s["duration_days"] = d
        s["duration_bucket"] = bucket
        s["exif_span"] = f"{s['exif_dates'][0][:10] if s['exif_dates'] else '?'} ~ {s['exif_dates'][-1][:10] if s['exif_dates'] else '?'}"

    # 2. Build non-overlapping pairs, classified by duration bucket
    min_photos = args.get("min_photos", 5)
    pairs = []
    for i, a in enumerate(segments):
        if a["photo_count"] < min_photos:
            continue
        for b in segments[i + 1:]:
            if b["photo_count"] < min_photos:
                continue
            # skip if one contains the other (>70% overlap)
            overlap = len(a["photo_ids"] & b["photo_ids"])
            max_overlap_ratio = overlap / min(len(a["photo_ids"]), len(b["photo_ids"]))
            if max_overlap_ratio > 0.7:
                continue

            # classify granularity: duration bucket alignment first, year difference is secondary
            a_bucket = a.get("duration_bucket", "medium")
            b_bucket = b.get("duration_bucket", "medium")
            a_dates = a.get("exif_dates", [])
            b_dates = b.get("exif_dates", [])
            a_year = a_dates[0][:4] if a_dates else ""
            b_year = b_dates[0][:4] if b_dates else ""

            if a_bucket == b_bucket:
                granularity = f"same_{a_bucket}"  # same_point / same_short / same_medium / same_long / same_extended
                if a_year != b_year:
                    granularity += "_cross_year"  # same_medium_cross_year etc.
            else:
                granularity = "cross_granularity"

            pairs.append({
                "alias_a": a["alias"], "alias_b": b["alias"],
                "a_count": a["photo_count"], "b_count": b["photo_count"],
                "a_range": a.get("exif_span", f"{a_dates[0]}~{a_dates[-1]}" if a_dates else "?"),
                "b_range": b.get("exif_span", f"{b_dates[0]}~{b_dates[-1]}" if b_dates else "?"),
                "a_duration": f"{a.get('duration_days', 0)}d",
                "b_duration": f"{b.get('duration_days', 0)}d",
                "granularity": granularity,
            })

    # 3. Compute quick divergence on location_city for top-3 pairs per granularity
    #    (expensive to compute all, so only for sorting)
    def _quick_divergence(a_alias, b_alias):
        ids_a = _resolve_photo_ids(a_alias, conn)
        ids_b = _resolve_photo_ids(b_alias, conn)
        if not ids_a or not ids_b:
            return 0.0
        cnt_a = _extract_counts(ids_a, "location_city", conn)
        cnt_b = _extract_counts(ids_b, "location_city", conn)
        all_keys = set(cnt_a.keys()) | set(cnt_b.keys())
        total_a = sum(cnt_a.values())
        total_b = sum(cnt_b.values())
        divergence = 0.0
        for k in all_keys:
            pa = cnt_a.get(k, 0) / max(total_a, 1)
            pb = cnt_b.get(k, 0) / max(total_b, 1)
            divergence += abs(pa - pb)
        return divergence / 2.0  # normalize to 0-1

    # sort pairs by divergence within each granularity group
    for p in pairs:
        p["divergence_hint"] = round(_quick_divergence(p["alias_a"], p["alias_b"]), 3)

    same_point = sorted(
        [p for p in pairs if p["granularity"].startswith("same_point")],
        key=lambda p: -p["divergence_hint"])
    same_short = sorted(
        [p for p in pairs if p["granularity"].startswith("same_short")],
        key=lambda p: -p["divergence_hint"])
    same_medium = sorted(
        [p for p in pairs if p["granularity"].startswith("same_medium")],
        key=lambda p: -p["divergence_hint"])
    same_long = sorted(
        [p for p in pairs if p["granularity"].startswith("same_long")],
        key=lambda p: -p["divergence_hint"])
    same_extended = sorted(
        [p for p in pairs if p["granularity"].startswith("same_extended")],
        key=lambda p: -p["divergence_hint"])
    cross_gran = sorted(
        [p for p in pairs if p["granularity"] == "cross_granularity"],
        key=lambda p: -p["divergence_hint"])

    # 4. Build absolute time-based pairs (non-alias) from EXIF data
    abs_pairs = _build_absolute_pairs(conn, min_photos)

    return {
        "total_pairs": len(pairs),
        "same_point": same_point[:8],
        "same_short": same_short[:8],
        "same_medium": same_medium[:12],
        "same_long": same_long[:8],
        "same_extended": same_extended[:6],
        "cross_granularity": cross_gran[:4],
        "absolute_year": abs_pairs["absolute_year"],
        "absolute_month_cross_year": abs_pairs["absolute_month_cross_year"],
        "absolute_season_cross_year": abs_pairs["absolute_season_cross_year"],
        "adjacent_months": abs_pairs["adjacent_months"],
        "multi_month_2m": abs_pairs.get("multi_month_2m", []),
        "multi_month_3m": abs_pairs.get("multi_month_3m", []),
        "half_year": abs_pairs.get("half_year", []),
        "recommended_dimensions": ["location_alias", "location_city", "person", "ai_event", "fuzzy_time", "time_of_day", "time_weekday"],
    }


# ═══════════════════════════════════════════════════════════════════════════
# 7. build_evolving_pattern_mcp_server
# ═══════════════════════════════════════════════════════════════════════════

def build_evolving_pattern_mcp_server(graph_db_path: str):
    import sqlite3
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

    t1 = _make_tool(
        "list_time_segments",
        "列出按拍摄间隔自动切出的时段（如'2025-07-12～07-18 厦门市'）及其基础统计。",
        {},
        list_time_segments,
    )
    t2 = _make_tool(
        "segment_profile",
        "时间段画像：某个维度在指定时间段内的分布+全局baseline。param: alias(时间段标识, 支持自动时段名/'2025'/'2025-06'/'06'), dimension(见segment_profile文档)。",
        {"alias": str, "dimension": str},
        segment_profile,
    )
    t3 = _make_tool(
        "compare_segments",
        "两时间段在同一维度上的分布对比，按变化幅度降序排列。param: alias_a, alias_b, dimension。",
        {"alias_a": str, "alias_b": str, "dimension": str},
        compare_segments,
    )
    t4 = _make_tool(
        "output_evolving_pattern",
        "保存一条演化规律到数据库。param: title(时间A→时间B：变化XX), summary(2-3句含数字), change_dim(social/location/interest/activity/lifestyle), before(time_alias+profile), after, key_shift, confidence(0.45-0.95), evidence, source_segments。",
        {
            "title": str, "summary": str,
            "change_dim": str,
            "before": dict, "after": dict,
            "key_shift": str,
            "confidence": float, "evidence": str,
            "source_segments": list,
        },
        output_evolving_pattern,
    )

    t5 = _make_tool(
        "suggest_exploration_plan",
        "返回所有值得探索的时间段对比对，按时长桶分组排序。\n"
        "自动时段: same_point/same_short/same_medium/same_long/same_extended/cross_granularity。\n"
        "绝对段: absolute_year/absolute_month_cross_year/absolute_season_cross_year/adjacent_months/multi_month_2m/multi_month_3m/half_year。\n"
        "param: min_photos(最小照片数阈值，默认5)。",
        {"min_photos": int},
        suggest_exploration_plan,
    )

    return create_sdk_mcp_server(
        name="evolving_pattern_mining", version="0.1.0",
        tools=[t1, t2, t3, t4, t5],
    )
