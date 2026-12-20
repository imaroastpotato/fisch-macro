# Fisch Macro (Mac)

You don't need anything installed first: the app sets everything up.

1. Open **Fisch Macro.dmg** and drag **Fisch Macro** onto **Applications**.
2. Open **Fisch Macro** from Applications.
   macOS will probably block it the first time ("can't be opened" / "not verified").
   Click Done, then open **System Settings → Privacy & Security**, scroll down and click
   **Open Anyway** next to "Fisch Macro", then Open. You only do this once.
3. If you don't have Python, it tells you: install it from python.org (or it uses Homebrew), then
   open Fisch Macro again.
4. A setup window takes you through the rest: the free AI helper (Ollama, optional, runs on your
   Mac), the Screen Recording / Accessibility / Input Monitoring permissions for **Fisch Macro**,
   Roblox, and a self-test.
5. After that, opening Fisch Macro starts the macro straight away. Its files live in your home
   folder → **Fisch Macro** (settings, recordings, log).

In Fisch: rod in hotbar slot 3, stand at the water, press **F6** to start/pause, **F7** quit, **F8** teach.
The status card has **⚙ Settings** (rod slot, AI helper, auto-stop, recordings, updates) and **–** to fold it small.

**Version and updates:** the version is the small number at the bottom of the card (e.g. `v1.4.0`;
it works like Minecraft's: the middle number goes up for new things, the last one for fixes). The
macro checks for an update each time it starts, installs it and restarts by itself; your settings
are kept. What changed is in `CHANGELOG.md`. No version at the bottom = a version from before
updates worked everywhere: get the newest one once from the download link you were given.

**Tuning file:** press **Session** on the card (or wait for the end-of-session window) and then
**Make tuning file**. A zip called "Fisch reels …" appears on your Desktop with your last
hours of reels; email it to whoever tunes your macro, with the subject **Fisch reels**.
Something wrong? Look at ~/Library/Logs/Fisch Macro.log, or delete ~/Fisch Macro/.setup-done and open
the app again to rerun the setup.

## Using Terminal instead

    zsh ~/"Fisch Macro/install.sh"               # set up / repair from Terminal
    zsh ~/"Fisch Macro/install.sh" --check       # print what's OK / missing, no window
    ~/"Fisch Macro/run.sh"                       # start the macro (add --start to start fishing straight away)

Permissions then go to Terminal (or whichever terminal app you use), so always start it from that same app.

## Rods with their own reel

The macro reads the normal white bar, and also these special looks (it picks them from the rod it sees in your hotbar):

- **Black Fairy**: its grey reel (dagger = fish) or the red *Executioner* skin. It also does the
  **Special Action** for you: when the cleaver pops up it presses **Shift** as the marker passes the middle
  (+55% progress, stuns the fish). Turn that off with `"bf_special": false` in config.json; if you
  changed the Special Action key in Fisch, set `"bf_special_key"` to match (only keys the macro knows).
- **Castbound** (lavender track, sword = fish) and **Blade of Glorp** (green bar).
- **Darkheart** (black bar on a grey track, black-and-white fish line, black progress fill).
- **Olympian god fights** (the long pale bar during the Olympian Devil hunt) switch over by themselves.
