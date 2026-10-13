# memory_graph_experiment (mgx)

Standalone experiment repo for memory graph pipeline: local photo ingest, graph build, mining, and retrieval.

## Setup

```bash
conda activate remiassist
cd /Users/polan/memory_graph_experiment
pip install -e .
cp .env.example .env
```

## Ingest photos

```bash
python scripts/ingest_photos.py --photo-dir "/Volumes/Dockcase 2t/long-photo" --limit 5 --seed 42
```

Runs are stored under `data/runs/<run_id>/` (override with `MGX_DATA_ROOT`).

## Knowledge mining

```bash
python scripts/build_graph.py --run-id <run_id>
python scripts/run_mining.py --run-id <run_id>
```

Order: consolidation (face / VLM text objects / text alias) → triple pattern mining
(Stable → Contextual → Evolving → PatternConsolidation, `knowledge_type='pattern'` with
`knowledge_json.source`) → baseline sliding-window mining (`knowledge_type='baseline'`; failure does
not block triple). Needs `DASHSCOPE_API_KEY`, `ANTHROPIC_*` in `.env`, and the `claude` CLI on PATH.
Report: `data/runs/<run_id>/reports/mining.json`.

## Tests

```bash
conda run -n remiassist pytest tests/ -v
```

Set `MGX_SKIP_EMBEDDING=1` for offline unit tests without DashScope.
