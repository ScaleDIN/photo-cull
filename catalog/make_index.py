"""Write index.json, the list the app shows. Run this after changing or adding a plugin: python catalog/make_index.py"""
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def entry(folder):
    files = {}
    for where, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in sorted(names):
            with open(os.path.join(where, n), "rb") as f:
                files[os.path.relpath(os.path.join(where, n), folder).replace("\\", "/")] = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(folder, "plugin.json"), encoding="utf-8") as f:
        d = json.load(f)
    return dict(key=d["key"], title=d["title"], about=d["about"], version=d["version"], api=d["api"], files=files)


def index():
    folders = sorted(e.path for e in os.scandir(HERE) if e.is_dir() and e.name[0] not in "._")
    return json.dumps(dict(plugins=[entry(f) for f in folders]), indent=2) + "\n"


if __name__ == "__main__":
    with open(os.path.join(HERE, "index.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(index())
