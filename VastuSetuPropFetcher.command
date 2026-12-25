#!/bin/bash
# macOS launcher: installs on first use, then runs. Double-click it or run ./VastuSetuPropFetcher.command <command>
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$HERE/.venv/bin/python"
if [ ! -f "$HERE/.venv/ready" ]; then
  command -v python3 >/dev/null || { echo "Python 3.9 or newer is needed: https://www.python.org/downloads/"; exit 1; }
  echo "First run: installing..."
  python3 -m venv "$HERE/.venv" && "$PY" -m pip install -q --disable-pip-version-check -r "$HERE/requirements.txt" \
    && touch "$HERE/.venv/ready" || { echo "Setup failed."; exit 1; }
fi
export PYTHONPATH="$HERE" PYTHONWARNINGS="ignore"
exec "$PY" -m vastusetu_prop_fetcher "$@"
