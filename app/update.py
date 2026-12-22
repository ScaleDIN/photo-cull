"""Look for a newer Photo Cull on GitHub and install it. Saved choices and photos are never touched."""
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = "https://raw.githubusercontent.com/ScaleDIN/photo-cull/main/app/version.json"
ZIP = "https://github.com/ScaleDIN/photo-cull/archive/refs/heads/main.zip"
CURL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\curl.exe")
START = "Start Photo Cull.cmd"
NEEDED = {START, "app/photo_cull.py", "app/library.py", "app/analyze.py", "app/update.py", "app/page.html",
          "app/requirements.txt", "app/version.json"}
RESTART = 75  # exit code that asks the start file to start the app again


def fetch(url, seconds, most):
    """Download with Windows' own tool, which trusts the same websites as the rest of Windows."""
    r = subprocess.run([CURL, "-fsSL", "--proto", "=https", "--connect-timeout", "5", "--max-time", str(seconds),
                        "--max-filesize", str(most), url], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise OSError("the download didn't work. Check your internet connection and try again")
    return r.stdout


def read_version(raw):
    d = json.loads(raw)
    return int(d["version"]), str(d.get("notes", ""))[:300]


def current():
    with open(os.path.join(HERE, "version.json"), "rb") as f:
        return read_version(f.read())[0]


def possible(base):
    """Only a copy opened with the start file can restart itself. A developer's copy is updated with git."""
    return os.environ.get("PHOTO_CULL_STARTER") == "1" and not os.path.exists(os.path.join(base, ".git"))


def check():
    """Return dict(version, notes) if there is a newer version, None if not. Raises if GitHub can't be reached."""
    version, notes = read_version(fetch(SITE, 10, 100_000))
    return dict(version=version, notes=notes) if version > current() else None


def unpack(archive, folder):
    """Unpack the app's own files, check that they are complete, and return their names."""
    names = []
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            name = item.filename.partition("/")[2]  # everything is inside one folder named after the project
            parts = name.split("/")
            if item.is_dir() or name.startswith(".") or len(parts) > 1 and parts[0] not in ("app", "docs"):
                continue
            if any(p in ("", ".", "..") or set(p) & set('\\:*?"<>|') for p in parts):
                raise ValueError("unexpected file name")
            path = os.path.join(folder, *parts)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(z.read(item))  # also checks that the file is undamaged
            names.append(name)
    if not NEEDED <= set(names):
        raise ValueError("files are missing")
    for name in names:
        if name.endswith(".py"):
            with open(os.path.join(folder, *name.split("/")), "rb") as f:
                compile(f.read(), name, "exec")
    return names


def install(base):
    """Replace the app's files with the newest ones. If anything goes wrong, the old ones stay or are put back."""
    data = fetch(ZIP, 300, 100_000_000)
    with tempfile.TemporaryDirectory(prefix="update-", dir=base, ignore_cleanup_errors=True) as work:
        archive, new, old = (os.path.join(work, n) for n in ("new.zip", "new", "old"))
        with open(archive, "wb") as f:
            f.write(data)
        try:
            names = unpack(archive, new)
            with open(os.path.join(new, "app", "version.json"), "rb") as f:
                version = read_version(f.read())[0]
        except (ValueError, KeyError, SyntaxError, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError) as e:
            raise OSError("the download was damaged. Nothing was changed. Try again later") from e
        if version <= current():
            raise OSError("the new version isn't ready to download yet. Try again in a few minutes")
        done = []
        try:
            for name in names:
                target, saved = os.path.join(base, *name.split("/")), os.path.join(old, *name.split("/"))
                existed = os.path.exists(target)
                if existed:
                    os.makedirs(os.path.dirname(saved), exist_ok=True)
                    shutil.copy2(target, saved)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.replace(os.path.join(new, *name.split("/")), target)
                done.append((target, saved if existed else None))
        except OSError as e:
            for target, saved in reversed(done):
                if saved:
                    os.replace(saved, target)
                else:
                    os.remove(target)
            raise OSError("the app's files could not be replaced, so the old version was kept") from e
    return version
