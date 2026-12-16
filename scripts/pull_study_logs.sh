#!/usr/bin/env bash
# Pull remote pilot study session logs into local data/study_sessions/.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${ROOT}/data/study_sessions"
REMOTE_HOST="${MGX_PILOT_HOST:-root@47.117.77.221}"
REMOTE_DIR="${MGX_PILOT_REMOTE_DIR:-/opt/mgx-pilot/data/study_sessions}"
SSH_KEY="${MGX_PILOT_SSH_KEY:-$HOME/.ssh/polan}"
SSH=(ssh -o IPQoS=none -o IdentitiesOnly=yes -o BatchMode=yes -i "${SSH_KEY}")

mkdir -p "${DEST}"
rsync -avz -e "${SSH[*]}" "${REMOTE_HOST}:${REMOTE_DIR}/" "${DEST}/"
echo "pulled into ${DEST}"
