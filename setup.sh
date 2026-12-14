#!/usr/bin/env bash
# D3-005: db-mcp-server at commit b7a012b (requires mcp<2)
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv 2>/dev/null || true
. .venv/bin/activate
[ -d src ] || git clone -q https://github.com/No-name0719/db-mcp-server.git src
git -C src checkout -q b7a012bedc30c57a5d134c2a2f7cf72c752a3771
pip install -q -r src/requirements.txt
pip install -q "mcp[cli]<2" psycopg2-binary
echo "ready: . .venv/bin/activate && DATABASE_URL=postgresql://... python poc.py"
