# Fisch Macro – what's new

Version numbers work like Minecraft's: **major.minor.patch**. The middle number goes up when
something new is added, the last one for small fixes. The version is shown at the bottom of
the macro's window (e.g. `v1.4.0`).

## 1.4.1 (not released yet)
- If an update ever fails to start on your Mac, the next start puts the previous version back
  by itself, tells you, and waits for the next update.
- Every release is now checked by an automatic test suite first (reels, Black Fairy SHIFT,
  updates, the tuning file, the Guide).
- Guide, Ask tab: "Where can I catch …?" now starts with the place and the right bait straight
  from the wiki (the small AI model sometimes named a wrong bait, or the rod as the bait), and
  says when a fish can no longer be caught.
- Guide: 276 bits of leftover wiki page code ("<!--") removed from rod, fish and bait texts.
- New: a little fishing animation at the bottom of the window. A stick figure casts, the bobber
  shakes on a bite, a fish gets hooked and reeled in, and jumps into their hands on a catch
  (gold "+1 perfect!"); the line snaps on a lost fish. Settings > Look > Fishing animation turns
  it off. Tested: no slowdown of the fish reading.

## 1.4.0
- The macro checks for updates every time it starts, however you start it (app, Start
  command or run.sh), installs them and restarts itself. Your settings are kept.
- The version is shown at the bottom of the macro's window.
- New **Session** button in the main window: your catches so far and **Make tuning file**.
  The tuning file now takes the reels from the last 12 hours, so you can make it after
  reopening the macro.
- The Guide's wiki data is refreshed with every update.
- Mac only from now on: the Linux files are no longer included.

## 1.3.1
- Black Fairy: the tuning file also holds small pictures of the SHIFT popup and the time of
  every press, so the press timing can be checked and tuned.

## 1.3.0
- Updates install by themselves (a small notification tells you).
- **Make tuning file** in the end-of-session window: a small file of your reels to send to
  whoever tunes your macro.
- Fixes: the progress bar was misread on every rod; Ruinous Oath perfects are judged from its
  bar; swapping rods is noticed within a few seconds.

## 1.2.0
- The Guide knows the whole Fisch wiki for every fish, and every quest step by step.

## 1.1.0
- The Guide with the Ask tab (a small local AI for "what should I use?" questions).

## 1.0.0 – 1.0.1
- First versions for friends.
