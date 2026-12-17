#!/bin/sh
# Starts ClawdPet. The first run sets up a private Python environment with Qt
# in .venv (takes a minute); later runs start right away.
cd "$(dirname "$0")" || exit 1

if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import PySide6" 2>/dev/null; then
  echo "clawdpet: first run, installing Qt into .venv ..."
  python3 -m venv .venv || { echo "clawdpet: needs python3 (3.9+)"; exit 1; }
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q PySide6-Essentials || exit 1
  if [ "$(uname)" = "Darwin" ]; then
    # optional: hides the Dock icon and shows Clawd on every Space
    .venv/bin/pip install -q pyobjc-framework-Cocoa || true
  fi
fi

[ "$1" = "--setup" ] && exit 0   # install.py uses this to prepare .venv ahead of time

exec .venv/bin/python clawdpet.py "$@"
