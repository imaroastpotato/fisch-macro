#!/bin/zsh
# Fisch Macro.app launcher: install/update the program files, set up Python once, run the setup
# window the first time, check for updates, then start the macro. No Terminal needed.
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
PAYLOAD="$RES/payload"
DEST="${FISCH_DEST:-$HOME/Fisch Macro}"
export FISCH_HOST_APP="Fisch Macro"            # permissions belong to this app
mkdir -p "$HOME/Library/Logs"
exec >>"$HOME/Library/Logs/Fisch Macro.log" 2>&1
echo "---- $(date) launch"

say_box() {   # say_box "message" [button]
  osascript -e "display dialog \"$1\" buttons {\"${2:-OK}\"} default button 1 with title \"Fisch Macro\" with icon note" >/dev/null 2>&1
}
ask_box() {   # ask_box "message" "yes" "no" -> 0 if yes
  local r
  r=$(osascript -e "button returned of (display dialog \"$1\" buttons {\"$3\", \"$2\"} default button \"$2\" with title \"Fisch Macro\" with icon note)" 2>/dev/null)
  [[ "$r" == "$2" ]]
}
note() { osascript -e "display notification \"$1\" with title \"Fisch Macro\"" >/dev/null 2>&1; }

# 1. program files -> ~/Fisch Macro (first time, or when this app is newer). Settings are kept.
pv=$(cat "$PAYLOAD/VERSION" 2>/dev/null || echo 0)
dv=$(cat "$DEST/VERSION" 2>/dev/null || echo 0)
autoload -Uz is-at-least
newer() { [[ "$1" != "$2" ]] && is-at-least "$2" "$1"; }   # numbers, not text: .10 is after .9
if [[ ! -f "$DEST/fisch_macro.py" ]] || newer "$pv" "$dv"; then
  mkdir -p "$DEST" || { say_box "Couldn't make the folder $DEST"; exit 1; }
  for f in "$PAYLOAD"/*(D); do
    n="${f:t}"
    [[ "$n" == .* ]] && continue
    [[ "$n" == "config.json" && -e "$DEST/config.json" ]] && continue
    cp -R "$f" "$DEST/"
  done
  xattr -dr com.apple.quarantine "$DEST" 2>/dev/null
  echo "installed $pv into $DEST (was $dv)"
fi
cd "$DEST" || exit 1

# 2. a Python 3.10+ with tkinter
PY=""
for c in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
  [[ -x "$c" ]] || continue
  "$c" -c 'import sys, tkinter; sys.exit(sys.version_info < (3,10))' 2>/dev/null && { PY="$c"; break; }
done
if [[ -z "$PY" && ! -x .venv/bin/python ]]; then
  BREW=""
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [[ -x "$b" ]] && BREW="$b"; done
  if [[ -n "$BREW" ]] && ask_box "Fisch Macro needs Python (free). Install it with Homebrew now? It takes a few minutes." "Install" "Cancel"; then
    note "Installing Python… this takes a few minutes"
    "$BREW" install python python-tk && PY="$("$BREW" --prefix)/bin/python3"
  fi
  if [[ -z "$PY" ]]; then
    if ask_box "Fisch Macro needs Python (free).\n\n1. Download the macOS installer from python.org and install it.\n2. Open Fisch Macro again." "Open python.org" "Cancel"; then
      open "https://www.python.org/downloads/macos/"
    fi
    exit 0
  fi
fi

# 3. the macro's own Python folder + packages (first time, or after an update changed them)
if [[ ! -x .venv/bin/python ]] || ! .venv/bin/python -c 'import tkinter' 2>/dev/null; then
  note "Setting up (one time, about a minute)…"
  rm -rf .venv
  "$PY" -m venv .venv || { say_box "Couldn't set up Python for the macro. See ~/Library/Logs/Fisch Macro.log"; exit 1; }
fi
req_sum=$(shasum requirements.txt 2>/dev/null | cut -c1-40)
if [[ "$req_sum" != "$(cat .venv/.req 2>/dev/null)" ]]; then
  .venv/bin/python -m pip install -q --upgrade pip
  if .venv/bin/python -m pip install -q -r requirements.txt; then
    echo "$req_sum" > .venv/.req
  else
    say_box "Some packages didn't install (no internet?). The setup window will show what's missing."
  fi
fi

[[ -n "$FISCH_DRYRUN" ]] && { echo "dry run: ready to start"; exit 0; }   # tests stop here

# 4. first time: the setup window (AI helper, permissions, Roblox, self-test)
if [[ ! -f .setup-done ]]; then
  .venv/bin/python installer.py
  [[ -f .setup-done ]] || exit 0          # closed before the end: they'll open the app again
fi

# 5. updates (only if an update address is set; asks first)
.venv/bin/python update.py 2>/dev/null

# 6. fish
exec .venv/bin/python fisch_macro.py "$@"
