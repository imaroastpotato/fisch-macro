#!/bin/zsh
# Same as double-clicking "Install Fisch Macro.command", for people who use Terminal:
#   zsh install.sh          set up / repair (opens the setup window)
#   zsh install.sh --check  just print what is OK / missing, no window
HERE="$(cd "$(dirname "$0")" && pwd)"
if [[ "$1" == "--check" && -x "$HERE/.venv/bin/python" ]]; then exec "$HERE/.venv/bin/python" "$HERE/installer.py" --check; fi
exec zsh "$HERE/Install Fisch Macro.command"
