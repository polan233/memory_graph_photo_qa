# Acceptance smoke — 2026-10-13

- Photo dir: `/Volumes/Dockcase 2t/long-photo`
- Data root: `/Users/polan/memory_graph_experiment/data`
- Primary run_id: `cee4558d-9ff9-4697-b808-73e96d25316c` (limit/seed from CLI)
- Secondary run_id: `c0f8ef4b-a4d4-410b-8829-c5a048923295`

## Spec §11.3 checklist (primary)

| # | Item | Status | Detail |
|---|------|--------|--------|
| 1 | manifest count / no `._*` | **PASS** | photo_count=20 expected=20 dotfiles=[] |
| 1b | exif_time + GPS→address/admin when GPS present | **PASS** | time=7/20 gps=6 address=6 admin=6 |
| 2 | VLM ≥90% non-empty semantic | **PASS** | nonempty=20/20 ratio=100.00% files=20 |
| 3 | object_edge >0; no sam_*; person_edge if faces | **PASS** | object_edge=116 person_edge=0 face_count=12 sam_tables=[] (no face pair ≥ person_edge threshold) |
| 4 | pattern ≥1 and baseline ≥1 | **PASS** | pattern=14 baseline=19 |
| 5 | 3 queries non-empty → retrieve_smoke.json | **PASS** | nonempty=3/3 report=/Users/polan/memory_graph_experiment/data/runs/cee4558d-9ff9-4697-b808-73e96d25316c/reports/retrieve_smoke.json |
| 6 | API: progress / intermediate / graph stats / knowledge | **PASS** | progress phase=done percent=100.0; intermediate vlm=yes faces=0; graph/stats object_edge=116 exists=True; knowledge items=33 |

## Counts (primary)

- **manifest_count**: `{"photo_count": 20, "dotfile_count": 0}`
- **metadata**: `{"with_time": 7, "with_gps": 6, "with_address": 6, "with_admin": 6, "time_ratio": 0.35}`
- **vlm_coverage**: `{"vlm_nonempty": 20, "vlm_files": 20, "ratio": 1.0}`
- **graph_edges**: `{"object_edge": 116, "person_edge": 0, "face_count": 12, "sam_tables": [], "edge_stats": {"time_year_edge": 21, "time_season_edge": 13, "time_month_edge": 13, "time_day_edge": 11, "address_edge": 15, "person_edge": 0, "vision_edge": 186, "ai_time_edge": 190, "ai_location_edge": 171, "ai_event_edge": 190, "object_edge": 116}}`
- **mining**: `{"pattern": 14, "baseline": 19}`
- **retrieve**: `{"nonempty": 3, "queries": 3, "report": "/Users/polan/memory_graph_experiment/data/runs/cee4558d-9ff9-4697-b808-73e96d25316c/reports/retrieve_smoke.json"}`
- **ui_api**: `{"notes": ["progress phase=done percent=100.0", "intermediate vlm=yes faces=0", "graph/stats object_edge=116 exists=True", "knowledge items=33"]}`

## Second selection (flexibility)

- run_id: `c0f8ef4b-a4d4-410b-8829-c5a048923295`
- photo_count: 5
- manifest_count: **PASS** — photo_count=5 expected=5 dotfiles=[]
- new run_id distinct from primary: **PASS**

## Summary

- Primary statuses: manifest_count=PASS, metadata=PASS, vlm_coverage=PASS, graph_edges=PASS, mining=PASS, retrieve=PASS, ui_api=PASS
- Second selection flexibility: **PASS**
- Overall: **PASS**
