#!/usr/bin/env bash
# Mac or Linux: double-click (Mac: rename to start.command) or run ./start.sh
cd "$(dirname "$0")" || exit 1
command -v python3 >/dev/null || { echo "Install Python 3.12 from https://www.python.org/downloads/"; exit 1; }
if [ ! -f .venv/installed.txt ]; then
  echo "First run: setting up. This takes a few minutes and happens only once."
  [ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
  .venv/bin/python -m pip install --upgrade pip && .venv/bin/python -m pip install -r requirements.txt || { echo "Setup failed."; exit 1; }
  echo done > .venv/installed.txt
fi
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
.venv/bin/python -m gstreader serve
