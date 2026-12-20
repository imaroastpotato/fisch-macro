#!/usr/bin/env bash
# Fisch macro – Arch Linux launcher.   ./run-linux.sh            start the macro
#                                      ./run-linux.sh --doctor   check everything first
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python is missing. Run:  sudo pacman -S python tk"; exit 1
fi
if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "tk is missing (needed for the status window). Run:  sudo pacman -S tk"; exit 1
fi
if [ ! -x .venv/bin/python ]; then
    echo "First run: setting up (about a minute)..."
    # --system-site-packages: use pacman's python-evdev / python-xlib (no compiling needed)
    if ! python3 -m venv --system-site-packages .venv \
       || ! .venv/bin/pip install -q -r requirements-linux.txt; then
        rm -rf .venv
        echo ""
        echo "Setup failed. This usually fixes it:"
        echo "    sudo pacman -S python-evdev python-xlib python-numpy python-pillow"
        echo "then run ./run-linux.sh again."
        exit 1
    fi
fi
exec .venv/bin/python fisch_macro.py "$@"
