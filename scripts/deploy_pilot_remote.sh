#!/usr/bin/env bash
# Deploy wxxtest pilot study UI to yulingsun.com /lab/project/pilot/.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN_ID="46f745aa-f900-4029-ad05-84d5f080c838"
REMOTE_HOST="${MGX_PILOT_HOST:-root@47.117.77.221}"
SSH_KEY="${MGX_PILOT_SSH_KEY:-$HOME/.ssh/polan}"
REMOTE_ROOT="/opt/mgx-pilot"
PREFIX="/lab/project/pilot"
SSH=(ssh -o IPQoS=none -o IdentitiesOnly=yes -o BatchMode=yes -i "${SSH_KEY}")
RSYNC_SSH="ssh -o IPQoS=none -o IdentitiesOnly=yes -o BatchMode=yes -i ${SSH_KEY}"

cd "${ROOT}"
test -f .env

echo "[1/6] sync code"
"${SSH[@]}" "${REMOTE_HOST}" "mkdir -p ${REMOTE_ROOT}/{data/runs/${RUN_ID}/cache,data/study_sessions,deploy}"
rsync -az --delete \
  --exclude '.git' --exclude 'data' --exclude 'outputs' --exclude '.venv' \
  --exclude '__pycache__' --exclude '.pytest_cache' --exclude '*.pyc' \
  --exclude '.env' \
  -e "${RSYNC_SSH}" \
  "${ROOT}/" "${REMOTE_HOST}:${REMOTE_ROOT}/src/"

echo "[2/6] sync wxxtest run artifacts (~2.9G)"
rsync -az -e "${RSYNC_SSH}" \
  "${ROOT}/data/runs/${RUN_ID}/run.db" \
  "${ROOT}/data/runs/${RUN_ID}/graph.db" \
  "${ROOT}/data/runs/${RUN_ID}/baseline.db" \
  "${ROOT}/data/runs/${RUN_ID}/run_manifest.json" \
  "${ROOT}/data/runs/${RUN_ID}/progress.json" \
  "${REMOTE_HOST}:${REMOTE_ROOT}/data/runs/${RUN_ID}/"
rsync -az -e "${RSYNC_SSH}" \
  "${ROOT}/data/runs/${RUN_ID}/ask_matrices/" \
  "${REMOTE_HOST}:${REMOTE_ROOT}/data/runs/${RUN_ID}/ask_matrices/"
rsync -az -e "${RSYNC_SSH}" \
  "${ROOT}/data/runs/${RUN_ID}/cache/jpeg/" \
  "${REMOTE_HOST}:${REMOTE_ROOT}/data/runs/${RUN_ID}/cache/jpeg/"
rsync -az -e "${RSYNC_SSH}" \
  "${ROOT}/data/run_labels.json" \
  "${REMOTE_HOST}:${REMOTE_ROOT}/data/run_labels.json"

echo "[3/6] .env, rewrite paths, pip install"
rsync -az -e "${RSYNC_SSH}" "${ROOT}/.env" "${REMOTE_HOST}:${REMOTE_ROOT}/.env.src"
"${SSH[@]}" "${REMOTE_HOST}" "bash -s" <<EOF
set -euo pipefail
SRC_KEY=\$(grep -E '^DASHSCOPE_API_KEY=' ${REMOTE_ROOT}/.env.src | head -1 | cut -d= -f2-)
test -n "\${SRC_KEY}"
cat > ${REMOTE_ROOT}/.env <<ENV
DASHSCOPE_API_KEY=\${SRC_KEY}
MGX_DATA_ROOT=${REMOTE_ROOT}/data
MGX_PUBLIC_PREFIX=${PREFIX}
MGX_SKIP_EMBEDDING=0
ENV
rm -f ${REMOTE_ROOT}/.env.src
/root/miniconda3/envs/remiassist/bin/python - <<'PY'
import sqlite3
from pathlib import Path
db = Path("${REMOTE_ROOT}/data/runs/${RUN_ID}/run.db")
old = "/Users/polan/memory_graph_experiment"
new = "${REMOTE_ROOT}"
conn = sqlite3.connect(db)
conn.execute("UPDATE photos SET path = replace(path, ?, ?) WHERE path LIKE ?", (old, new, old + "%"))
conn.execute("UPDATE photos SET jpeg_path = replace(jpeg_path, ?, ?) WHERE jpeg_path LIKE ?", (old, new, old + "%"))
conn.commit()
row = conn.execute("SELECT path, jpeg_path FROM photos LIMIT 1").fetchone()
print("sample path:", row[0])
print("sample jpeg:", row[1])
print("exists jpeg:", Path(row[1]).is_file())
conn.close()
PY
/root/miniconda3/envs/remiassist/bin/pip install -e ${REMOTE_ROOT}/src -q
/root/miniconda3/envs/remiassist/bin/python -c "import gunicorn, flask; print('gunicorn', gunicorn.__version__)"
mkdir -p ${REMOTE_ROOT}/data/study_sessions
EOF

echo "[4/6] systemd unit"
"${SSH[@]}" "${REMOTE_HOST}" "bash -s" <<EOF
set -euo pipefail
cat > /etc/systemd/system/mgx-pilot.service <<'UNIT'
[Unit]
Description=MGX pilot study Flask
After=network.target

[Service]
Type=simple
WorkingDirectory=${REMOTE_ROOT}/src
EnvironmentFile=${REMOTE_ROOT}/.env
Environment=PYTHONPATH=${REMOTE_ROOT}/src
ExecStart=/root/miniconda3/envs/remiassist/bin/gunicorn mgx.api.wsgi:app -w 1 -k gthread --threads 8 -b 127.0.0.1:5055 --timeout 180
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable mgx-pilot.service
systemctl restart mgx-pilot.service
sleep 1
systemctl --no-pager --lines=15 status mgx-pilot.service
EOF

echo "[5/6] nginx location"
"${SSH[@]}" "${REMOTE_HOST}" "bash -s" <<'EOF'
set -euo pipefail
CONF=/etc/nginx/sites-available/lifestorybook
cp -a "${CONF}" "${CONF}.bak.$(date +%Y%m%d%H%M%S)"
python3 - <<'PY'
from pathlib import Path
path = Path("/etc/nginx/sites-available/lifestorybook")
text = path.read_text()
marker = "    location = /lab/project/pilot {"
block = """    location = /lab/project/pilot {
        return 301 /lab/project/pilot/;
    }

    location /lab/project/pilot/ {
        proxy_pass http://127.0.0.1:5055;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
        client_max_body_size 20m;
    }

    location = /lab/project/pilot/study/admin { return 404; }
    location = /lab/project/pilot/api/study/sessions { return 404; }
    location = /lab/project/pilot/api/runs { return 404; }
    location = /lab/project/pilot/ { return 404; }
"""
if marker in text:
    print("nginx pilot block already present")
else:
    anchor = "    location = /lab/project/remiassist {"
    if anchor not in text:
        raise SystemExit("anchor location missing")
    text = text.replace(anchor, block + "\n" + anchor, 1)
    path.write_text(text)
    print("inserted nginx pilot locations")
PY
nginx -t
systemctl reload nginx
EOF

echo "[6/6] smoke"
"${SSH[@]}" "${REMOTE_HOST}" "bash -s" <<EOF
set -euo pipefail
sleep 1
curl -sf http://127.0.0.1:5055/api/health
echo
curl -sk -o /dev/null -w 'pilot_health %{http_code}\n' --resolve yulingsun.com:443:127.0.0.1 https://yulingsun.com${PREFIX}/api/health
curl -sk -o /dev/null -w 'lifestory %{http_code}\n' --resolve yulingsun.com:443:127.0.0.1 https://yulingsun.com/lab/project/lifestorybook/
curl -sk -o /dev/null -w 'remi %{http_code}\n' --resolve yulingsun.com:443:127.0.0.1 https://yulingsun.com/lab/project/remiassist/
curl -sk -o /dev/null -w 'admin_blocked %{http_code}\n' --resolve yulingsun.com:443:127.0.0.1 https://yulingsun.com${PREFIX}/study/admin
EOF

echo "deploy done"
