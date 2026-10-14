# Acceptance smoke — 2026-10-14

- Photo dir: `/Users/polan/photo`
- Data root: `/Users/polan/memory_graph_experiment/data`
- Primary run_id: `79b5408f-13ab-4bcf-8723-aaea0c0c99a7` (limit/seed from CLI)
- Secondary run_id: `None`

## Spec §11.3 checklist (primary)

| # | Item | Status | Detail |
|---|------|--------|--------|
| 1 | manifest count / no `._*` | **PASS** | photo_count=10 expected=10 dotfiles=[] |
| 1b | exif_time + GPS→address/admin when GPS present | **FAIL** | time=9/10 gps=9 address=3 admin=3 |
| 2 | VLM ≥90% non-empty semantic; field_rates in counts | **PASS** | nonempty=10/10 complete=10 ratio=100.00% files=10 |
| 3 | object_edge >0; no sam_*; person_edge if faces | **PASS** | object_edge=36 person_edge=0 face_count=0 sam_tables=[] |
| 4 | pattern ≥1 and baseline ≥1 | **PASS** | pattern=13 baseline=10 |
| 4b | OmniQuery baseline knowledge ≥1 | **PASS** | contexts=4 knowledge=1 |
| 5 | 3 queries non-empty → retrieve_smoke.json | **PASS** | nonempty=3/3 report=/Users/polan/memory_graph_experiment/data/runs/79b5408f-13ab-4bcf-8723-aaea0c0c99a7/reports/retrieve_smoke.json |
| 6 | API: progress / intermediate / graph stats / knowledge | **PASS** | progress phase=done percent=100.0; intermediate vlm=yes faces=0; graph/stats object_edge=36 exists=True; knowledge items=23 |

## Counts (primary)

- **manifest_count**: `{"photo_count": 10, "dotfile_count": 0}`
- **metadata**: `{"with_time": 9, "with_gps": 9, "with_address": 3, "with_admin": 3, "time_ratio": 0.9}`
- **vlm_coverage**: `{"vlm_nonempty": 10, "vlm_complete": 10, "vlm_files": 10, "ratio": 1.0, "field_rates": {"caption": 1.0, "activity": 0.4, "fuzzy_time": 0.8, "fuzzy_location": 0.9, "objects": 1.0, "environment": 1.0, "text_blocks": 1.0, "all_text": 1.0}}`
- **graph_edges**: `{"object_edge": 36, "person_edge": 0, "face_count": 0, "sam_tables": [], "edge_stats": {"time_year_edge": 36, "time_season_edge": 30, "time_month_edge": 30, "time_day_edge": 29, "address_edge": 3, "person_edge": 0, "vision_edge": 45, "ai_time_edge": 28, "ai_location_edge": 36, "ai_event_edge": 45, "environment_edge": 45, "object_edge": 36}}`
- **mining**: `{"pattern": 13, "baseline": 10, "tags": {"time": 20, "location": 24, "event": 10, "failed": 0}, "text_alias_merges": 2, "segments": {"mode": "fallback", "segment_count": 1, "comparable_count": 0}}`
- **retrieve**: `{"nonempty": 3, "queries": 3, "report": "/Users/polan/memory_graph_experiment/data/runs/79b5408f-13ab-4bcf-8723-aaea0c0c99a7/reports/retrieve_smoke.json"}`
- **ui_api**: `{"notes": ["progress phase=done percent=100.0", "intermediate vlm=yes faces=0", "graph/stats object_edge=36 exists=True", "knowledge items=23"]}`
- **omniquery**: `{"contexts": 4, "omniquery_knowledge": 1}`

## Second selection (flexibility)

Not run.

## Summary

- Primary statuses: manifest_count=PASS, metadata=FAIL, vlm_coverage=PASS, graph_edges=PASS, mining=PASS, retrieve=PASS, ui_api=PASS, omniquery=PASS
- Second selection flexibility: **SKIP**
- Overall: **NOT PASS**

## Notes (controller)

- `metadata=FAIL` is a data limitation, not a pipeline failure: 6 of the 9 GPS photos are in Japan (Kyoto/Tokyo/Yokohama), and Amap reverse geocoding only covers China. Each such photo now costs one request (no retry). A live probe of the final code resolves domestic points (上海市黄浦区…, 福建省厦门市思明区…) and returns None for Kyoto in one call.
- Every other check passes end to end on real DashScope/Amap/DeepSeek: four-call VLM (all 8 fields present for 10/10 photos), environment_edge, tags + merges, three-stage patterns (13), graph sliding-window knowledge (10), OmniQuery baseline (4 contexts, 1 knowledge), retrieval, API.
- Fixes found by this smoke and already committed: OCR switched to qwen-vl-ocr's built-in text recognition prompt (the JSON prompt degraded); `TOPIC_TEXT_MODEL` default `qwen3-max` → `qwen3.8-max` (`qwen3-max` is 404 on this account); OmniQuery smoke check moved after retrieve/API.
- After this run, two defensive fixes landed (Amap non-JSON 200 is retried; DashScope image embedding retries 429/5xx and returns None instead of aborting ingest); verified by unit tests and a live 5-photo ingest (seed 7, all embeddings present).
