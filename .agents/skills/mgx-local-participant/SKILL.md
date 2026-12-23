---
name: mgx-local-participant
description: Use when assisting a participant with the local memory_graph_experiment photo-selection, pipeline, study-session, export, or cleanup workflow on macOS, Windows, or Linux.
---

# MGX Local Participant

## Overview

Run the participant study through the repository's fixed workflow command and its state gates. Keep participant data handling, experiment integrity, and the participant's existing computer configuration intact.

## Required starting conditions

- Use the repository URL and frozen commit/tag supplied by the researcher.
- Work in a dedicated `mgx-local-study/` workspace on macOS, Windows, or Linux.
- Keep the checkout, runtime, tools, Claude configuration, caches, data, logs, and exports inside that workspace.
- Read `docs/participant_local/agent_script.md` from the repository root before any participant-facing explanation.

Before doing anything else, check that `scripts/participant_workflow.py` exists in the checkout.

If it is absent, **STOP** and tell the researcher:

> This checkout does not contain the required participant workflow command. I cannot safely start the local participant workflow yet.

Do not replace it with README commands, shell snippets, Python snippets, or a manually recreated workflow. This rule applies even when the separate pipeline commands are documented or the participant is waiting.

## Command boundary

Use these workflow subcommands after the required command exists:

```text
doctor
photos discover
photos index
photos recommend
photos confirm
photos exclude --id <photo_id>
photos prepare
authorize-processing --yes
run --resume
session create
export build
export verify
cleanup --dry-run
cleanup --researcher-confirmed --yes
```

The command owns deterministic work and state transitions. The agent explains each state, obtains required participant confirmations, and handles blocked input or errors.

## State order and gates

| State | Required result before advancing |
| --- | --- |
| `INIT` | Correct frozen checkout and dedicated workspace |
| `DISCOVER` | Participant-approved photo locations scanned read-only |
| `SELECT` | Eligible initial selection confirmed |
| `PREPARE` | Compressed copies pass metadata and integrity checks |
| `AUTHORIZE_PROCESSING` | Participant explicitly approves the processing disclosure |
| `DEDUP` | At least 1000 photos remain, otherwise enter `SUPPLEMENT` |
| `SUPPLEMENT` | Additional eligible photos pass preparation and full deduplication |
| `BUILD` | Face, VLM, graph, mining, OmniQuery and Ask index all verified |
| `READY` | Service, artifacts, configuration and frozen version verified |
| `BRIEFING` | Background, interaction, requirements, examples and questions covered |
| `STUDY` | One `free` session ended by the participant |
| `EXPORT` | ZIP and SHA-256 manifest verified |
| `DEBRIEF` | Participant questions answered |
| `HANDOFF` | Researcher confirms ZIP receipt and hash |
| `CLEANUP` | Dry run approved, owned resources removed, existing environment rechecked |

A failed state remains failed or blocked. Do not skip a gate, manufacture a passing result, or infer readiness from process exit alone. Resume completed stages without repeating paid model calls when inputs are unchanged.

## Photo discovery and eligibility

Ask permission before reading photo locations. Scan only approved directories or albums. Original photos stay unchanged. Cloud placeholders must be downloaded before indexing; insufficient native-photo permissions require participant-guided export of originals.

A photo is eligible only when all three conditions hold:

1. It is local, complete and decodable.
2. It has a parseable capture timestamp.
3. It has valid EXIF GPS coordinates.

Device type and Make/Model do not affect selection. Photos missing timestamp or GPS are excluded and never counted toward study requirements.

### Selection

- Initial selection: 1000–2000 eligible photos before visual deduplication.
- Time span: at least three months.
- Selection unit: one continuous period recommended from the local metadata index.
- Participant choice: choose or adjust among compliant periods only.
- If no compliant period exists, continue discovery or metadata-preserving export; do not start the pipeline.

Do not randomly sample a compliant period, reduce the minimum, include missing-GPS photos, or trade metadata completeness against appointment time.

### Compression and deduplication

Every compressed copy must be decodable and have the same timestamp and GPS as its original. A mismatch removes that copy and triggers revalidation.

Run deduplication before face/VLM/mining. If fewer than 1000 photos remain, add participant-approved eligible photos, preferably adjacent to the selected period, and rerun full deduplication. Supplemental candidates may exceed the initial 2000-photo range. Record initial candidates, supplement batches, total candidates, duplicates and kept photos.

## Keys and effective configuration

Required secret inputs:

| Variable | Provider |
| --- | --- |
| `DASHSCOPE_API_KEY` | Aliyun DashScope |
| `ANTHROPIC_AUTH_TOKEN` | DeepSeek official API through the Anthropic-compatible endpoint |
| `AMAP_WEB_KEY` | AMap Web service |

Store secrets only in the workflow's ignored runtime environment file. Never print, echo, log, export, commit, or place them in `state.json`. Do not rename the DeepSeek key to `DEEPSEEK_API_KEY`; this project reads `ANTHROPIC_AUTH_TOKEN`.

Formal runs require `MGX_SKIP_EMBEDDING=0` and `NO_METADATA=0`. Use the frozen models and parameters supplied by the researcher. `doctor` must distinguish missing, invalid, unauthorized and quota-exhausted credentials without revealing their values.

## Existing Claude CLI and computer configuration

Use a validated Claude executable with the workflow's private configuration. A private pinned CLI can be supplied through `MGX_CLAUDE_CLI`; an existing system executable may be used read-only after `doctor` validates it, but its normal user configuration must never be loaded. Reusing the existing CLI with its normal user configuration is not isolation, even if the workflow does not intentionally edit that configuration.

Required pattern-agent isolation:

- `cli_path` points to the private CLI;
- `CLAUDE_CONFIG_DIR` points inside the workspace;
- `setting_sources=[]`;
- `skills=[]`;
- DeepSeek endpoint, token and frozen model mappings are explicit;
- conflicting inherited Claude/Anthropic settings are neutralized;
- `strict_mcp_config=True` and the repository tool allowlist remain active.

Do not run global CLI install/update/login/auth commands, modify `~/.claude`, install global npm packages, change shell startup files, or install into an existing Python environment. Keep pip/npm caches and InsightFace models in the workspace. Register workflow-created paths and processes in `install_manifest.json`.

## Participant briefing and study session

Use `docs/participant_local/agent_script.md` as the wording source. Cover data handling before processing and experiment background after readiness.

Create exactly one `free` session and no practice session. Formal questioning lasts about 45 minutes, with 10–15 questions as the reference count and no hard question limit. Explain A/B, UPA, UPC, preference, skip, refresh recovery and finish behavior.

At the start, give only the three short examples in the agent script. If the participant does not know what to ask, offer 3–5 generic templates from these categories:

1. Specific date, single experience or trip;
2. Longer-period descriptive summary;
3. Cross-event aggregation, habits and life changes.

Use only the selected album period to make generic dates plausible. Do not tailor suggestions from either answer, retrieval results, or ratings. Do not reveal method assignments, recommend an answer, suggest a score, or express a preference.

## Export, handoff and cleanup

After the participant ends the session, run export verification. Check the single registered session, ratings/log consistency, required knowledge and metadata, path sanitization, offline replays and all SHA-256 hashes. Explain that the ZIP contains original logs for research statistics, will be anonymized, and will be used only for research.

The participant sends the ZIP and SHA-256 manually. Keep local experiment data until the researcher confirms receipt and hash.

Cleanup sequence:

1. Run `cleanup --dry-run` and inspect every owned path and recorded server PID.
2. Stop the workflow server and confirm it has exited.
3. Show the participant exactly what will be removed.
4. Obtain explicit confirmation and the researcher's receipt/hash confirmation.
5. Delete only workflow-owned paths inside the data workspace.
6. Preserve original photos, pre-existing Claude CLI/configuration and unrelated environments.
7. Recheck the pre-existing CLI path/version and report the result.

The researcher revokes or rotates participant keys after handoff. Local deletion cannot erase keys already present in the researcher/participant chat history.

## Common rationalizations — stop

| Excuse | Required response |
| --- | --- |
| "The workflow script is only a convenience; README has the same stages." | Missing workflow command means stop. Manual orchestration is unverified. |
| "I can reuse the existing Claude CLI without editing its settings." | Existing hooks, plugins, settings and transcripts still affect isolation. Use the private CLI/config. |
| "The appointment is soon, so missing GPS is acceptable this time." | Timestamp and GPS remain mandatory; reschedule or find more eligible photos. |
| "The participant already sent the ZIP, so cleanup can start." | Wait for researcher receipt and hash confirmation. |
| "I can make the next question more useful from the last answer." | Use generic templates only; participant ratings and method comparisons stay independent. |

## Red flags

- Manually recreating `participant_workflow.py` behavior in the chat.
- Treating command exit 0 as proof that every model stage succeeded.
- Reading or writing personal Claude settings during setup or cleanup.
- Printing a key while diagnosing configuration.
- Relaxing timestamp, GPS or count gates to keep an appointment.
- Deleting the only local export before researcher confirmation.
