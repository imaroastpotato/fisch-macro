# Fisch Macro – what's new

Version numbers work like Minecraft's: **major.minor.patch**. The middle number goes up when
something new is added, the last one for small fixes. The version is shown at the bottom of
the macro's window (e.g. `v1.4.0`).

## 1.5.1
- Works with the game on a second monitor: the fast screen grab used to always take its picture
  from the main screen, so with Fisch on an external monitor it looked in the wrong place.
- Ready for any screen speed (60, 120, 240 Hz and faster): the last checks that counted looks
  now go by time, so a faster screen or faster reading can't fool them.
- If the screen keeps being read too slowly (e.g. a 4K screen: four times the pixels), the window
  says so between reels and suggests a lower resolution.
- Much better at reading the fish you caught: misread letters are fixed ("Wastered" -> "Mastered")
  using every fish and 400+ mutations from the wiki, so catch values are right more often.
- Guide: search a rod to get its full quest - what fish to catch, where, the best time, season and
  weather, riddle hints, and the best enchantments. The AI helper uses all of it too.

## 1.5.0
- A cosy new look: warm colours, soft rounded buttons, friendly words ("Waiting for a bite…").
- The fishing scene is bigger and cosier: the sky follows your real clock (sunrise, day, golden
  evening, stars at night), a lantern glows on the dock after dark, fireflies, drifting leaves,
  a cat that perks up when a fish bites, and a bucket your catches go into. Perfect catches are
  gold. Uses under 1% of the fish-reading speed.
- New History window (📊 at the top): fish caught per day and your perfect % for the last two
  weeks, per rod, with your best day. It fills in your past fishing from the macro's log.
- Guide: new "Right now" tab. Tap the time, weather and season the game shows, and it lists the
  best places to fish and the most valuable fish you can catch in those conditions.
- Guide, Ask tab: "How do I get the … rod?" and "What bait for …?" now answer instantly with the
  wiki's own line and the price, before the AI adds the details.
- When a fish gets away, the window says why in plain words ("So close – it got away at 80%",
  "A fast fish – it kept escaping the bar"), and a not-perfect catch says what happened.
- After an update, a "What's new" window shows once with what changed.
- Session > Make tuning file now has an "Email it" button: it opens a new Mail message with the
  file attached and the subject filled in – you just type the address and press Send.
- Optional soft "pop" on a perfect catch (Settings > Look; off unless you turn it on).
- The Guide and Settings windows got the same cosy colours.
- Fixed: the game holds the bar still for 2-6 s at the start of a reel, and the macro sometimes
  took that for a fake reel, walked away and picked the fish up late (often losing the perfect,
  sometimes the fish). It now waits 7 s before deciding a reel is fake.
- Fixed: a moment where the progress bar couldn't be read (an effect over it, or Glorp's lime
  bar over lime grass) at 60-90% could end a reel as "caught" while the fish was still on – the
  fish went unsteered until the macro found the reel again, and was counted twice. About 1 in 80
  reels. It now only counts the catch once the reel really goes.
- Fixed: the macro could read Blade of Glorp's progress bar on only about 1 look in 9 (its
  glowing bar is taller than the track, so it looked in the wrong place). Now about 8 in 10,
  and the Ruinous Oath's a little more often too. This makes "caught" / "lost" and the
  fake-reel check right for Glorp.
- Fixed: a real fish resting at the right edge, with the bar held against the wall, could be
  thrown away as a "fake reel" (the check pushed the bar the one way it couldn't go). It now
  lets go to test it instead.
- Fixed: right after a catch, the old reel fading out could be taken for a new one and counted
  as a lost fish (or an extra catch). It no longer counts.
- Fixed a mix-up in the fish reader: its sanity check could look at the wrong strip of the
  screen. In the simulator, Ruinous Oath perfect catches went from 86% to 91%.
- Ruinous Oath: when the bar turns see-through dark red it also gets wider; the macro used to
  cut it back to its old size and misread it. It now reads the wider bar properly (on 11,000
  real reel pictures: 18% fewer fish misreads, 40% fewer bar misreads).
- Ruinous Oath: the perfect count is more accurate. One too-narrow reading of the bar could make a
  perfect catch count as "lost at 3s" (simulator: right on 64 of 65 catches, was 59).
- History leaves out the perfect % of Ruinous Oath days before 20 December, when the macro's own
  check called about a third of real perfects "not perfect".
- On Macs, the macro now tells macOS not to slow it down (App Nap) while Roblox is in front.
- The log notes where the time between reels goes (every 25 reels), to find more speed later.

## 1.4.1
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
