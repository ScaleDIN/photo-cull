"""Extra checks from the plugins folder: finding them, turning them on or off, and asking them about photos."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading

import cv2

import analyze as A
import update

API = 1
CATALOG = "https://raw.githubusercontent.com/ScaleDIN/photo-cull/main/catalog/"
MARK = ".installed-by-photo-cull"  # tells folders this app may replace or delete from ones people made
KEY = r"[a-z][a-z0-9_-]{0,39}"
SIZE = 3200  # plugins see photos at this long edge at most
FAILURES = 3  # a plugin that fails on this many photos in a row is stopped until the next check
HOST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugin_host.py")


class Failed(Exception):
    """The plugin could not check this photo."""


class Plugin:
    """What plugin.json says. If something is wrong with it, problem says what."""

    def __init__(self, folder):
        self.folder, self.key = folder, os.path.basename(folder)
        self.ours = os.path.exists(os.path.join(folder, MARK))
        self.title, self.about, self.version, self.limit, self.problem = self.key, "", "", 40.0, None
        try:
            with open(os.path.join(folder, "plugin.json"), encoding="utf-8-sig") as f:
                d = json.load(f)
            self.title, self.about, self.version = str(d["title"])[:60], str(d.get("about", ""))[:500], str(d["version"])
            self.limit = min(100.0, max(1.0, float(d.get("limit", 40))))
            if d["key"] != self.key or not re.fullmatch(KEY, self.key):
                self.problem = f'The folder should be named "{d["key"]}", in small letters.'
            elif d["api"] != API:
                self.problem = "It was made for another version of Photo Cull."
            elif not os.path.isfile(os.path.join(folder, "check.py")):
                self.problem = "Its check.py file is missing."
        except FileNotFoundError:
            self.problem = "There is no plugin.json in this folder. If there is another folder inside it, move that one here."
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.problem = f"Its plugin.json can't be used ({type(e).__name__}: {e})."


class Runner:
    """One plugin at work during one scan."""

    def __init__(self, plugin, log):
        self.plugin, self.log = plugin, log
        self.lock, self.proc, self.in_a_row, self.trouble = threading.Lock(), None, 0, None

    def _start(self):
        with open(self.log, "ab") as log:
            self.proc = subprocess.Popen([sys.executable, HOST, os.path.join(self.plugin.folder, "check.py")],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                                         creationflags=subprocess.CREATE_NO_WINDOW)
        self._read()

    def _read(self):
        line = self.proc.stdout.readline()
        if not line:
            self.close()
            raise Failed("it stopped, or took too long")
        d = json.loads(line)
        if "error" in d:
            raise Failed(d["error"])
        return d

    def check(self, pixels, info):
        """Return (score or None, note)."""
        with self.lock:
            if self.trouble:
                raise Failed(self.trouble)
            try:
                if self.proc is None:
                    self._start()
                self.proc.stdin.write(json.dumps({**info, "shape": pixels.shape[:2]}).encode() + b"\n")
                self.proc.stdin.write(pixels.tobytes())
                self.proc.stdin.flush()
                d = self._read()
            except (OSError, ValueError, Failed) as e:
                if not isinstance(e, Failed):
                    self.close()  # the connection is lost: start it afresh for the next photo
                self.in_a_row += 1
                if self.in_a_row >= FAILURES:
                    self.trouble = str(e)
                    self.close()
                raise Failed(str(e)) from e
            self.in_a_row = 0
            return d["score"], d["note"]

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            for pipe in (self.proc.stdin, self.proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            self.proc = None


def view_for_plugins(img):
    return cv2.cvtColor(A.fit(img, SIZE), cv2.COLOR_BGR2RGB)


def number(version):
    return tuple(int(n) for n in re.findall(r"\d+", str(version))[:4])


def catalog():
    """The plugins published on GitHub that work with this version of the app."""
    try:
        found = json.loads(update.fetch(CATALOG + "index.json", 15, 1_000_000))["plugins"]
        out = []
        for d in found:
            files = {str(n): str(h) for n, h in d["files"].items()}
            safe = all(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part) and not part.endswith(".")
                       for n in files for part in n.split("/"))
            if d["api"] == API and re.fullmatch(KEY, d["key"]) and safe and {"plugin.json", "check.py"} <= set(files):
                out.append(dict(key=d["key"], title=str(d["title"])[:60], about=str(d.get("about", ""))[:500],
                                version=str(d["version"]), files=files))
        return out
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise OSError("the list of extra checks couldn't be read. Try again later") from e


class Plugins:
    def __init__(self, folder, data):
        self.folder, self.data = folder, data
        self.trouble = {}  # key -> what went wrong during the last check
        self.lock = threading.Lock()

    def all(self):
        try:
            with os.scandir(self.folder) as it:
                return sorted((Plugin(e.path) for e in it if e.is_dir() and e.name[0] not in "._"), key=lambda p: p.title.lower())
        except FileNotFoundError:
            return []

    def _chosen(self):
        try:
            with open(os.path.join(self.data, "plugins.json"), encoding="utf-8") as f:
                return set(json.load(f)["on"])
        except (OSError, ValueError, KeyError, TypeError):
            return set()

    def on(self):
        chosen = self._chosen()
        return [p for p in self.all() if p.key in chosen and not p.problem]

    def switch(self, key, on):
        with self.lock:
            if on and not any(p.key == key and not p.problem for p in self.all()):
                raise ValueError("this check can't be used")
            chosen = self._chosen()
            (chosen.add if on else chosen.discard)(key)
            os.makedirs(self.data, exist_ok=True)
            path = os.path.join(self.data, "plugins.json")
            with open(path + ".new", "w", encoding="utf-8") as f:
                json.dump(dict(on=sorted(chosen)), f)
            os.replace(path + ".new", path)
            self.trouble.pop(key, None)

    def available(self):
        """What can be installed or updated, leaving out what is already here."""
        here = {p.key: p for p in self.all()}
        out = []
        for d in catalog():
            p = here.get(d["key"])
            if not p or p.ours and (p.problem or number(d["version"]) > number(p.version)):
                out.append({k: d[k] for k in ("key", "title", "about", "version")} | dict(update=bool(p)))
        return out

    def install(self, key):
        """Download one plugin, check every file against the list, then put it in place and turn it on."""
        d = next((d for d in catalog() if d["key"] == key), None)
        if not d:
            raise OSError("this check is no longer available")
        target, new, old = (os.path.join(self.folder, n + key) for n in ("", ".new-", ".old-"))
        with self.lock:
            if os.path.exists(target) and not os.path.exists(os.path.join(target, MARK)):
                raise OSError(f'there is already a folder named "{key}" in the plugins folder that you added yourself')
            try:
                for name, digest in d["files"].items():
                    data = update.fetch(f"{CATALOG}{key}/{name}", 300, 200_000_000)
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise OSError("the download was damaged, or is just being changed. Try again in a few minutes")
                    path = os.path.join(new, *name.split("/"))
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as f:
                        f.write(data)
                with open(os.path.join(new, MARK), "w"):
                    pass
                shutil.rmtree(old, ignore_errors=True)
                if os.path.exists(target):
                    os.rename(target, old)
                try:
                    os.rename(new, target)
                except OSError:
                    if os.path.exists(old):
                        os.rename(old, target)
                    raise
            finally:
                shutil.rmtree(new, ignore_errors=True)
                if os.path.exists(target):
                    shutil.rmtree(old, ignore_errors=True)
        self.switch(key, True)

    def remove(self, key):
        """Delete a plugin that this app installed. Its results stay, in case it is installed again."""
        p = next((p for p in self.all() if p.key == key), None)
        if not p or not p.ours:
            raise OSError("this check was added by hand. To remove it, delete its folder from the plugins folder")
        self.switch(key, False)
        shutil.rmtree(p.folder)

    def runners(self):
        self.trouble.clear()
        return [Runner(p, os.path.join(self.data, f"plugin-{p.key}.log")) for p in self.on()]
