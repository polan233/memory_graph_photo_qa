# memory_graph_experiment (mgx)

Standalone experiment repo for memory graph pipeline: local photo ingest, graph build, mining, and retrieval.

## Setup

```bash
conda activate remiassist
cd /Users/polan/memory_graph_experiment
pip install -e .
cp .env.example .env
# fill DASHSCOPE_API_KEY + ANTHROPIC_* (and ensure `claude` CLI is on PATH)
```

Requires Dockcase mounted for the default dataset: `/Volumes/Dockcase 2t/long-photo`.

## Ingest photos

```bash
python scripts/ingest_photos.py --photo-dir "/Volumes/Dockcase 2t/long-photo" --limit 5 --seed 42
```

Runs are stored under `data/runs/<run_id>/` (override with `MGX_DATA_ROOT`).

## Full pipeline (CLI)

After ingest, note `run_id`, then:

```bash
# face + VLM are also available via the Flask pipeline API; CLI path:
python -c "
from pathlib import Path
from mgx.pipeline.phases_face_vlm import run_face_detect, run_vlm_semantics
run_id='<run_id>'
run_face_detect(run_id)
run_vlm_semantics(run_id)
"
python scripts/build_graph.py --run-id <run_id>
python scripts/run_mining.py --run-id <run_id>
python scripts/retrieve_smoke.py --run-id <run_id>
```

Order for mining: consolidation (face / VLM text objects / text alias) → triple pattern mining
(Stable → Contextual → Evolving → PatternConsolidation, `knowledge_type='pattern'` with
`knowledge_json.source`) → baseline sliding-window mining (`knowledge_type='baseline'`; failure does
not block triple). Needs `DASHSCOPE_API_KEY`, `ANTHROPIC_*` in `.env`, and the `claude` CLI on PATH.
Report: `data/runs/<run_id>/reports/mining.json`.

## Web UI

```bash
python scripts/run_server.py --port 5050
# open http://127.0.0.1:5050/
```

Six tabs: Select → Pipeline → Intermediates → Graph → Knowledge → Retrieve.

## Real-data acceptance smoke

End-to-end Spec §11 checklist on long-photo (N=20, seed=42) plus a second selection (N=5, seed=1):

```bash
conda activate remiassist
cd /Users/polan/memory_graph_experiment
python scripts/acceptance_smoke.py \
  --photo-dir "/Volumes/Dockcase 2t/long-photo" \
  --limit 20 --seed 42 \
  --second-limit 5 --second-seed 1 \
  -v
```

Writes `outputs/acceptance_YYYY-MM-DD.md` with PASS/FAIL/BLOCKED per item.
Primary run covers ingest → face → VLM → build → mining (one retry) → retrieve → API asserts.
Second selection only needs a distinct `run_id` (ingest) to prove flexible photo picking.

VLM/face/mining on 20 photos can take a long time and call paid APIs. If mining is too slow or fails after retry, the acceptance report records **BLOCKED** with the error; re-run after fixing `.env` / CLI.

## Tests

```bash
conda run -n remiassist pytest tests/ -v
```

Set `MGX_SKIP_EMBEDDING=1` for offline unit tests without DashScope.
