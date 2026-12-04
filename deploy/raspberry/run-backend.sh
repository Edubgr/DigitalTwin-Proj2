#!/usr/bin/env bash
set -euo pipefail

# No installation, network changes, serial commands or automatic RUN here.
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${DIGITALTWIN_PYTHON:-$ROOT/.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
    echo "Python environment not found: $PYTHON" >&2
    exit 1
fi
if [[ -z "${SERIAL_PORT:-}" ]]; then
    echo "Set SERIAL_PORT to the ESP32 device, preferably /dev/serial/by-id/..." >&2
    exit 1
fi
if [[ "$SERIAL_PORT" != /dev/* ]]; then
    echo "SERIAL_PORT must identify a Linux device under /dev/." >&2
    exit 1
fi
cd -- "$ROOT"
exec "$PYTHON" -m uvicorn main:app --app-dir "$ROOT/backend" \
    --host "${DIGITALTWIN_HOST:-0.0.0.0}" --port "${DIGITALTWIN_PORT:-8000}" --workers 1
