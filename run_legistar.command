#!/bin/bash
set -euo pipefail
LEGISTAR_ROOT="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$LEGISTAR_ROOT"
LEGISTAR_PYTHON="$LEGISTAR_ROOT/.venv/bin/python"
if [ ! -x "$LEGISTAR_PYTHON" ]; then
    LEGISTAR_PYTHON="$(command -v python3)"
fi
exec "$LEGISTAR_PYTHON" "$LEGISTAR_ROOT/scripts/run_legistar.py" "$@"
