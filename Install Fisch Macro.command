#!/bin/zsh
# Double-click to set up (or repair) Fisch Macro. Safe to run again any time.
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
clear

# Opened from the disk image (read-only)? Copy everything to a folder in the home folder and go on from there.
if [[ "$HERE" == /Volumes/* || ! -w "$HERE" ]]; then
  DEST="${FISCH_DEST:-$HOME/Fisch Macro}"
  echo "Copying Fisch Macro to: $DEST"
  mkdir -p "$DEST" || { echo "Couldn't make $DEST"; read -k1 "?Press a key to close"; exit 1; }
  for f in "$HERE"/*(D); do
    [[ "${f:t}" == .* ]] && continue
    n="${f:t}"
    [[ "$n" == "config.json" && -e "$DEST/config.json" ]] && continue   # keep their settings on update
    cp -R "$f" "$DEST/"
  done
  chflags -R nohidden "$DEST" 2>/dev/null   # files are hidden on the disk image only
  xattr -dr com.apple.quarantine "$DEST" 2>/dev/null   # so Start Fisch Macro opens without the warning
  echo "✓ Copied. You can eject the disk image after setup."
  exec zsh "$DEST/Install Fisch Macro.command"
fi
echo "🎣  Fisch Macro setup"
echo "-------------------"

if [[ "$(uname)" != "Darwin" ]]; then echo "This setup is for macOS (see README-linux.md)."; exit 1; fi

# 1. Find a Python 3.10+ that has tkinter (needed for the windows)
PY=""
for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3 python3; do
  p=$(command -v "$c" 2>/dev/null) || continue
  "$p" -c 'import sys, tkinter; sys.exit(sys.version_info < (3,10))' 2>/dev/null && { PY="$p"; break; }
done

if [[ -z "$PY" ]]; then
  echo "Python with tkinter not found."
  if command -v brew >/dev/null 2>&1 || [[ -x /opt/homebrew/bin/brew ]]; then
    BREW=$(command -v brew || echo /opt/homebrew/bin/brew)
    echo "Installing it with Homebrew (a few minutes)..."
    "$BREW" install python python-tk || { echo "Homebrew install failed."; read -k1 "?Press a key to close"; exit 1; }
    PY=$("$BREW" --prefix)/bin/python3
  else
    echo "Opening python.org: download the macOS installer, run it, then double-click this file again."
    open "https://www.python.org/downloads/macos/"
    read -k1 "?Press a key to close"; exit 1
  fi
fi
echo "✓ Python: $("$PY" --version)"

# 2. Private Python folder for the macro (.venv), so nothing else on the Mac is changed
if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import tkinter' 2>/dev/null; then
  echo "Making the macro's Python folder..."
  rm -rf .venv
  "$PY" -m venv .venv || { echo "Couldn't make .venv"; read -k1 "?Press a key to close"; exit 1; }
fi
echo "Installing / checking packages..."
.venv/bin/python -m pip install -q --upgrade pip >/dev/null 2>&1
.venv/bin/python -m pip install -q -r requirements.txt || echo "(some packages failed - the next window will help)"
echo "✓ Packages"

# 3. The step-by-step window does the rest (Ollama, AI model, permissions, Roblox, self-test)
echo "Opening the setup window..."
exec .venv/bin/python installer.py
