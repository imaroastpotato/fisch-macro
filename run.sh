#!/bin/zsh
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
.venv/bin/python update.py --trial-check 2>/dev/null   # a new version that didn't start -> old one back
exec .venv/bin/python fisch_macro.py "$@"
