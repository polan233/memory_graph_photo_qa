# Acceptance smoke — 2026-10-15

- Photo dir: `/Users/polan/photo`
- Data root: `/Users/polan/memory_graph_experiment/data`
- Primary run_id: `784b7bf4-cbdb-4b05-b488-ccb447a3388f` (limit/seed from CLI)
- Secondary run_id: `876c8723-74f8-4134-9458-7a2fb27c776b`

## Spec §11.3 checklist (primary)

| # | Item | Status | Detail |
|---|------|--------|--------|
| 1 | manifest count / no `._*` | **PASS** | photo_count=10 expected=10 dotfiles=[] |
| 1b | exif_time + GPS→address/admin when GPS present | **PASS** | time=9/10 gps=9 address=9 admin=9 |
| 2 | VLM ≥90% non-empty semantic; field_rates in counts | **PASS** | nonempty=10/10 complete=10 ratio=100.00% files=10 |
| 3 | object_edge >0; no sam_*; person_edge if faces | **PASS** | object_edge=34 person_edge=0 face_count=0 sam_tables=[] |
| 4 | pattern ≥1 and baseline ≥1 | **PASS** | pattern=13 baseline=18 |
| 4b | OmniQuery baseline knowledge ≥1 | **PASS** | contexts=4 knowledge=2 |
| 5 | 3 queries non-empty → retrieve_smoke.json | **PASS** | nonempty=3/3 report=/Users/polan/memory_graph_experiment/data/runs/784b7bf4-cbdb-4b05-b488-ccb447a3388f/reports/retrieve_smoke.json |
| 6 | API: progress / intermediate / graph stats / knowledge | **PASS** | progress phase=done percent=100.0; intermediate vlm=yes faces=0; graph/stats object_edge=34 exists=True; knowledge items=31 |

## Counts (primary)

- **manifest_count**: `{"photo_count": 10, "dotfile_count": 0}`
- **metadata**: `{"with_time": 9, "with_gps": 9, "with_address": 9, "with_admin": 9, "time_ratio": 0.9}`
- **vlm_coverage**: `{"vlm_nonempty": 10, "vlm_complete": 10, "vlm_files": 10, "ratio": 1.0, "field_rates": {"caption": 1.0, "activity": 0.5, "fuzzy_time": 0.8, "fuzzy_location": 0.9, "objects": 1.0, "environment": 1.0, "text_blocks": 1.0, "all_text": 1.0}}`
- **graph_edges**: `{"object_edge": 34, "person_edge": 0, "face_count": 0, "sam_tables": [], "edge_stats": {"time_year_edge": 36, "time_season_edge": 30, "time_month_edge": 30, "time_day_edge": 29, "address_edge": 36, "person_edge": 0, "vision_edge": 45, "ai_time_edge": 28, "ai_location_edge": 36, "ai_event_edge": 45, "environment_edge": 45, "object_edge": 34}}`
- **mining**: `{"pattern": 13, "baseline": 18, "tags": {"time": 20, "location": 25, "event": 18, "failed": 0}, "text_alias_merges": 0, "segments": {"mode": "fallback", "segment_count": 1, "comparable_count": 0}}`
- **retrieve**: `{"nonempty": 3, "queries": 3, "report": "/Users/polan/memory_graph_experiment/data/runs/784b7bf4-cbdb-4b05-b488-ccb447a3388f/reports/retrieve_smoke.json"}`
- **ui_api**: `{"notes": ["progress phase=done percent=100.0", "intermediate vlm=yes faces=0", "graph/stats object_edge=34 exists=True", "knowledge items=31"]}`
- **omniquery**: `{"contexts": 4, "omniquery_knowledge": 2}`

## Second selection (flexibility)

- run_id: `876c8723-74f8-4134-9458-7a2fb27c776b`
- photo_count: 5
- manifest_count: **PASS** — photo_count=5 expected=5 dotfiles=[]
- new run_id distinct from primary: **PASS**

## Summary

- Primary statuses: manifest_count=PASS, metadata=PASS, vlm_coverage=PASS, graph_edges=PASS, mining=PASS, retrieve=PASS, ui_api=PASS, omniquery=PASS
- Second selection flexibility: **PASS**
- Overall: **PASS**
