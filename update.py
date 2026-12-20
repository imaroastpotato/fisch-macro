"""Updates for Fisch Macro.

The macro's folder has a VERSION file. config.json "update_url" points at a small JSON file:
    {"version": "2026.12.19", "zip": "https://.../fisch-macro.zip", "sha256": "<hex>", "notes": "..."}
If that version is newer, the person is asked; on yes the zip is downloaded, its sha256 checked,
and only the program files are replaced. Their settings and data (config.json, learned.json,
catches.csv, macro.log, debug/, teach/, .venv) are never touched.

    python update.py            check + ask in a window
    python update.py --check    just print whether there is an update
No update_url (the default) = no checks, nothing goes online."""
import hashlib
import io
import json
import time
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
KEEP = {"config.json", "learned.json", "catches.csv", "macro.log", "doctor.txt", "debug", "teach",
        ".venv", "bigdata", "VERSION.local", "history.csv"}
CODE_EXT = (".py", ".json", ".txt", ".sh", ".command", ".md", "VERSION")


def version_name():
    """The version people see, e.g. 1.4.0 (falls back to the build number)."""
    try:
        with open(os.path.join(HERE, "version_name.txt")) as f:
            v = f.read().strip()
            if v:
                return v
    except OSError:
        pass
    v = local_version()
    if v == "0":                       # a developer's folder, not a release: newest changelog entry
        try:
            import re
            m = re.search(r"^## (\d+\.\d+\.\d+)", open(os.path.join(HERE, "CHANGELOG.md")).read(), re.M)
            if m:
                return m.group(1) + "-dev"
        except OSError:
            pass
    return v


def local_version():
    try:
        with open(os.path.join(HERE, "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return "0"


def _key(v):
    return tuple(int(x) if x.isdigit() else 0 for x in str(v).replace("-", ".").split("."))


def _cfg():
    try:
        with open(os.path.join(HERE, "config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def check(cfg=None, timeout=6):
    """Returns the update info dict if a newer version is offered, else None. Never raises."""
    cfg = cfg if cfg is not None else _cfg()
    url = (cfg.get("update_url") or "").strip()
    if not url or not cfg.get("auto_update", True) or not url.startswith("https://"):
        return None
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            info = json.loads(r.read(200_000).decode())
        if _read(SKIP).strip() == info.get("version"):
            return None                                 # this one didn't start here before
        if _key(info.get("version", "0")) > _key(local_version()) and info.get("zip", "").startswith("https://"):
            return info
    except Exception:
        pass
    return None


TRIAL = os.path.join(HERE, ".update-trial")     # "a new version is in, not yet seen working"
SKIP = os.path.join(HERE, ".update-skip")       # a version that didn't start here: don't reinstall


def trial_ok():
    """The macro's window is up: the new version works on this Mac."""
    try:
        os.remove(TRIAL)
    except OSError:
        pass


def trial_check():
    """Run at every start, BEFORE the macro itself. A trial marker still there means the newly
    installed version never got its window up last time: put the old files back, skip that
    version until a newer one is offered, and say so. Returns a message if it rolled back."""
    if not os.path.exists(TRIAL):
        return None
    try:
        bad = json.load(open(TRIAL)).get("version", "")
    except Exception:
        bad = ""
    backup = os.path.join(HERE, ".update-backup")
    n = 0
    if os.path.isdir(backup):
        for name in os.listdir(backup):
            if name in KEEP or name.startswith("."):
                continue
            shutil.copy2(os.path.join(backup, name), os.path.join(HERE, name))
            n += 1
    open(SKIP, "w").write(bad)
    trial_ok()
    msg = (f"The new version ({bad}) didn't start on this Mac, so the previous one was put back "
           f"({n} files). It will update again when a newer version comes out.")
    _notify(msg)
    return msg


def _mark_trial(info):
    try:
        json.dump({"version": info.get("version"), "t": time.time()}, open(TRIAL, "w"))
    except OSError:
        pass


def install(info, timeout=60):
    """Download, verify and put the new program files in place. Returns (ok, message)."""
    try:
        with urllib.request.urlopen(info["zip"], timeout=timeout) as r:
            data = r.read(50_000_000)
    except Exception as ex:
        return False, f"download failed: {ex}"
    want = (info.get("sha256") or "").lower()
    got = hashlib.sha256(data).hexdigest()
    if not want or got != want:
        return False, "the download didn't match its fingerprint (sha256) - nothing was changed"
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return False, "the download isn't a valid zip - nothing was changed"
    with tempfile.TemporaryDirectory() as tmp:
        for n in z.namelist():                         # no paths outside the folder
            if n.startswith("/") or ".." in n.split("/"):
                return False, "the zip has unsafe paths - nothing was changed"
        z.extractall(tmp)
        src = tmp
        entries = [e for e in os.listdir(tmp) if not e.startswith(".")]
        if len(entries) == 1 and os.path.isdir(os.path.join(tmp, entries[0])):
            src = os.path.join(tmp, entries[0])         # zip with one top folder
        if not os.path.exists(os.path.join(src, "fisch_macro.py")):
            return False, "the zip doesn't look like Fisch Macro - nothing was changed"
        old_req = _read(os.path.join(HERE, "requirements.txt"))
        backup = os.path.join(HERE, ".update-backup")
        shutil.rmtree(backup, ignore_errors=True)
        os.makedirs(backup)
        changed = 0
        for name in os.listdir(src):
            if name in KEEP or name.startswith(".") or not name.endswith(CODE_EXT):
                continue
            dst = os.path.join(HERE, name)
            if os.path.exists(dst):
                shutil.copy2(dst, os.path.join(backup, name))
            shutil.copy2(os.path.join(src, name), dst)
            if name.endswith((".sh", ".command")):
                os.chmod(dst, 0o755)
            changed += 1
        if _read(os.path.join(HERE, "requirements.txt")) != old_req:
            py = os.path.join(HERE, ".venv", "bin", "python")
            if os.path.exists(py):
                os.system(f'"{py}" -m pip install -q -r "{os.path.join(HERE, "requirements.txt")}"')
    _mark_trial(info)
    return True, f"updated to {info.get('version')} ({changed} files). Old files are in .update-backup."


def _read(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


def ask_and_install(info):
    """Small window: 'Version X is out. Update now?'"""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    notes = (info.get("notes") or "").strip()
    yes = messagebox.askyesno(
        "Fisch Macro update",
        f"A new version is out: {info.get('version')} (you have {local_version()}).\n\n"
        + (notes[:600] + "\n\n" if notes else "") + "Update now? Your settings stay as they are.")
    msg = None
    if yes:
        ok, msg = install(info)
        messagebox.showinfo("Fisch Macro update", ("✓ " if ok else "✗ ") + msg)
    root.destroy()
    return yes and msg is not None


def _notify(text):
    """A small macOS notification (nothing on other systems)."""
    try:
        import subprocess
        t = text.replace('"', "'")
        subprocess.run(["osascript", "-e", f'display notification "{t}" with title "Fisch Macro"'],
                       timeout=5, capture_output=True)
    except Exception:
        pass


def auto_install(info):
    """Install without asking (setting update_ask false, the default): settings are kept and the
    old files go to .update-backup. Says what happened in a notification."""
    old = local_version()
    ok, msg = install(info)
    if ok:
        _notify(f"Updated to {info.get('name') or info.get('version')}. Your settings are kept.")
    else:
        _notify(f"Couldn't update to {info.get('name') or info.get('version')}: {msg}")
    print(msg)
    return ok


if __name__ == "__main__":
    trial_check()                       # a new version that didn't start last time -> roll back
    if "--trial-check" in sys.argv:
        sys.exit(0)
    info = check()
    if "--check" in sys.argv:
        print(f"this version: {local_version()}")
        print(f"update available: {info['version']}" if info else "no update (or update_url not set)")
    elif info:
        if _cfg().get("update_ask", False):
            ask_and_install(info)
        else:
            auto_install(info)
