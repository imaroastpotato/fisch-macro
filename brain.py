"""Optional AI supervisor: when the macro gets stuck, Claude looks at a screenshot and
picks one safe recovery action (press a key, click a button, rejoin, or wait).

Two backends (config "ai_provider"):
  "ollama" (default) - free, runs a local vision model on this Mac via Ollama
  "claude"           - Claude Haiku via the Anthropic API (paid; needs `ant auth login`)
Without a working backend the macro still runs on its built-in recovery rules.
"""
import base64
import io
import json
import logging
import subprocess
import time
import urllib.request
from collections import deque

import numpy as np

log = logging.getLogger("fisch")

MODEL = "claude-haiku-5-5"
IMG_W = 1280  # screenshots are scaled to this width; small enough that the API won't resize it

SYSTEM = """You supervise an automatic fishing macro for the Roblox game Fisch, running on macOS.
The macro's normal loop: hold left-click to cast the rod, press Enter (with UI navigation
toggled by the backslash key) to hit the SHAKE prompts, then play the reel minigame by
holding/releasing the mouse. It has stopped making progress and is asking you what is wrong.

Look at the screenshot of the game window and the status text, decide what situation the
game is in, and choose ONE recovery action:
- "press_key": press one key. Hotbar slots 1-9 equip/unequip items (the fishing rod is
  usually in the slot named in the status). "backslash" toggles UI navigation, "enter"
  activates the selected UI button, "escape" closes menus.
- "click": click one clearly visible on-screen button (e.g. a Close X, OK, Reconnect).
  Give its centre in pixels of the screenshot as x, y.
- "rejoin": quit and relaunch the game. Only for disconnects, error dialogs that cannot be
  dismissed, or a frozen/black screen.
- "wait": the game is loading or the situation will resolve by itself.
- "pause": a human is needed (e.g. the character is not next to water, a purchase or trade
  dialog is open, or something unexpected). The macro will stop and wait.
Never click anything that spends Robux, buys, sells, trades or changes settings.
Pick "none_needed" only if the screen looks like normal fishing and nothing is wrong."""

SCHEMA = {
    "type": "object",
    "properties": {
        "situation": {
            "type": "string",
            "enum": ["fishing_normal", "rod_not_equipped", "menu_or_popup_open",
                     "ui_navigation_stuck", "disconnected_or_error", "loading",
                     "not_at_water", "character_dead_or_respawning", "black_or_frozen",
                     "unknown"],
        },
        "action": {"type": "string",
                   "enum": ["press_key", "click", "rejoin", "wait", "pause", "none_needed"]},
        "key": {"type": "string",
                "enum": ["1", "2", "3", "4", "5", "6", "7", "8", "9",
                         "backslash", "enter", "escape", "none"]},
        "x": {"type": "integer"},
        "y": {"type": "integer"},
        "explanation": {"type": "string"},
    },
    "required": ["situation", "action", "key", "x", "y", "explanation"],
    "additionalProperties": False,
}


class Brain:
    def __init__(self, cfg):
        self.cfg = cfg
        self.client = None
        self.calls = 0
        self.recent = deque()
        self.status = "off"
        if not cfg["ai_enabled"]:
            self.status = "off (config)"
            return
        if cfg["ai_provider"] == "ollama":
            self._init_ollama()
        else:
            self._init_claude()

    def _init_ollama(self):
        self.url = cfg_url = self.cfg["ollama_url"].rstrip("/")
        for attempt in range(15):
            try:
                with urllib.request.urlopen(cfg_url + "/api/tags", timeout=2) as r:
                    names = [m["name"] for m in json.load(r)["models"]]
                break
            except Exception:
                if attempt == 0:
                    import sys
                    if sys.platform == "darwin":
                        subprocess.run(["open", "-a", "Ollama"], capture_output=True)
                    else:
                        try:
                            subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
                        except OSError:
                            pass
                time.sleep(1)
        else:
            self.status = "off (no Ollama)"
            log.info("AI supervisor off: Ollama isn't running")
            return
        if self.cfg["ollama_model"] not in names:
            self.status = "off (no model)"
            log.info("AI supervisor off: run `ollama pull %s`", self.cfg["ollama_model"])
            return
        self.client = "ollama"
        self.status = "ready (local)"

    def _init_claude(self):
        import os
        cred_dir = os.path.expanduser("~/.config/anthropic/credentials")
        signed_in = (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                     or (os.path.isdir(cred_dir)
                         and any(f.endswith(".json") for f in os.listdir(cred_dir))))
        if not signed_in:
            self.status = "off (no login)"
            log.info("AI supervisor off: run `ant auth login` (or set ANTHROPIC_API_KEY) to enable")
            return
        try:
            import anthropic
            self.anthropic = anthropic
            self.client = anthropic.Anthropic()
            self.status = "ready (Claude)"
        except Exception as e:
            self.status = "off (no login)"
            log.info("AI supervisor disabled: %s", e)

    @property
    def available(self):
        return self.client is not None

    def can_call(self):
        if not self.available:
            return False
        now = time.time()
        while self.recent and now - self.recent[0] > 3600:
            self.recent.popleft()
        return len(self.recent) < self.cfg["ai_max_calls_per_hour"]

    def ask(self, rgb, context):
        """rgb: full game-window screenshot. Returns (decision dict, img_w, img_h) or None."""
        if not self.can_call():
            return None
        from PIL import Image
        img = Image.fromarray(np.ascontiguousarray(rgb))
        img = img.resize((IMG_W, max(1, round(img.height * IMG_W / img.width))))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        b64 = base64.standard_b64encode(buf.getvalue()).decode()

        self.recent.append(time.time())
        self.calls += 1
        self.status = "thinking…"
        text = (self._ask_ollama if self.client == "ollama" else self._ask_claude)(
            b64, f"Screenshot is {img.width}x{img.height} px.\nMacro status:\n{context}")
        if text is None:
            return None
        try:
            decision = json.loads(text)
            assert decision["action"] in SCHEMA["properties"]["action"]["enum"]
        except Exception:
            self.status = "bad reply"
            log.warning("AI gave an unusable reply: %r", text[:200])
            return None
        self.status = f"ready ({self.calls} calls)"
        log.info("AI: %s -> %s %s (%s)", decision.get("situation"), decision["action"],
                 decision.get("key", ""), str(decision.get("explanation", ""))[:160])
        return decision, img.width, img.height

    def _ask_ollama(self, b64, text):
        body = json.dumps({
            "model": self.cfg["ollama_model"],
            "stream": False,
            "think": False,
            "format": SCHEMA,
            "keep_alive": 0,          # free the GPU for Roblox right after answering
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": text + "\nReply with the JSON object only.",
                          "images": [b64]}],
        }).encode()
        req = urllib.request.Request(self.url + "/api/chat", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)["message"]["content"]
        except Exception as e:
            self.status = "Ollama error"
            log.warning("AI (Ollama) failed: %s", e)
            return None

    def _ask_claude(self, b64, text):
        a = self.anthropic
        try:
            resp = self.client.messages.create(
                model=MODEL,
                max_tokens=2000,
                system=SYSTEM,
                output_config={"effort": "low",
                               "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": b64}},
                    {"type": "text", "text": text},
                ]}],
            )
        except a.AuthenticationError:
            self.client = None
            self.status = "off (login expired)"
            log.warning("AI supervisor: authentication failed – run `ant auth login` again")
            return None
        except a.RateLimitError:
            self.status = "rate limited"
            log.warning("AI supervisor: rate limited")
            return None
        except a.APIStatusError as e:
            self.status = f"error {e.status_code}"
            log.warning("AI supervisor: API error %s: %s", e.status_code, e.message)
            return None
        except a.APIConnectionError:
            self.status = "offline"
            log.warning("AI supervisor: network error")
            return None

        if resp.stop_reason == "refusal":
            self.status = "declined"
            return None
        return next((b.text for b in resp.content if b.type == "text"), None)
