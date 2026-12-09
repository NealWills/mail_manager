#!/bin/bash
set -euo pipefail

PROJECT_DIR="/www/wwwroot/mailManager.aoiiiiyuki.work"
if [ -n "${1:-}" ]; then
    PYTHON_BIN="$1"
elif [ -x "/www/server/pyporject_evn/versions/3.14.6/bin/python" ]; then
    PYTHON_BIN="/www/server/pyporject_evn/versions/3.14.6/bin/python"
elif [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
else
    PYTHON_BIN="python3"
fi

cd "$PROJECT_DIR"
"$PYTHON_BIN" -m pip install --upgrade pip
"$PYTHON_BIN" -m pip install -r "$PROJECT_DIR/requirements.txt"
"$PYTHON_BIN" -c "import fastapi, uvicorn, gunicorn, multipart; print('Python dependencies OK')"
