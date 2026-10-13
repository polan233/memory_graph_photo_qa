# Acceptance smoke — 2026-10-13

- Photo dir: `/Volumes/Dockcase 2t/long-photo`
- Data root: `/Users/polan/memory_graph_experiment/data`
- Primary run_id: `None` (limit/seed from CLI)
- Secondary run_id: `None`

## Spec §11.3 checklist (primary)

| # | Item | Status | Detail |
|---|------|--------|--------|
| 1 | manifest count / no `._*` | **BLOCKED** | Photo directory not found: /Volumes/Dockcase 2t/long-photo |
| 2 | VLM ≥90% non-empty semantic | **BLOCKED** | blocked by missing photo dir |
| 3 | object_edge >0; no sam_*; person_edge if faces | **BLOCKED** | blocked by missing photo dir |
| 4 | pattern ≥1 and baseline ≥1 | **BLOCKED** | blocked by missing photo dir |
| 5 | 3 queries non-empty → retrieve_smoke.json | **BLOCKED** | blocked by missing photo dir |
| 6 | API: progress / intermediate / graph stats / knowledge | **BLOCKED** | blocked by missing photo dir |

## Counts (primary)


### Primary error

```
Photo directory not found: /Volumes/Dockcase 2t/long-photo
```

## Second selection (flexibility)

- run_id: `None`
- photo_count: 0
- error: Photo directory not found: /Volumes/Dockcase 2t/long-photo
- second_manifest: **BLOCKED** — Photo directory not found: /Volumes/Dockcase 2t/long-photo
- new run_id distinct from primary: **BLOCKED**

## Summary

- Primary statuses: manifest_count=BLOCKED, vlm_coverage=BLOCKED, graph_edges=BLOCKED, mining=BLOCKED, retrieve=BLOCKED, ui_api=BLOCKED
- Second selection flexibility: **BLOCKED**
- Overall: **NOT PASS**

## Blocker

**Dockcase volume not mounted.** `/Volumes/Dockcase 2t/long-photo` was missing at smoke time
(`diskutil` showed no external Dockcase volume). All checklist items are blocked by this prerequisite.

Remediation:

1. Mount Dockcase so `/Volumes/Dockcase 2t/long-photo` exists (~362 photos).
2. Ensure `.env` has `DASHSCOPE_API_KEY` + `ANTHROPIC_*` (do not commit `.env`).
3. Re-run:

```bash
conda activate remiassist
cd /Users/polan/memory_graph_experiment
python scripts/acceptance_smoke.py \
  --photo-dir "/Volumes/Dockcase 2t/long-photo" \
  --limit 20 --seed 42 \
  --second-limit 5 --second-seed 1 -v
```

4. Replace this report with the new counts and re-commit.
