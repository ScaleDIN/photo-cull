"""Scanning, saved results and decisions, and moving rejected photos (with undo)."""
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import analyze as A
import update
from plugins import Failed, view_for_plugins

REMOVED = "_PhotoCull_Removed"
MOVES = "put-back-list.jsonl"  # inside REMOVED: where the photos came from, in case the data folder is lost
SKIP = {"@eadir", "#recycle", "#snapshot", "$recycle.bin", "system volume information", REMOVED.lower()}
COMPANIONS = {".xmp", ".aae", ".mov", ".mp4"}  # sidecars and Live Photo clips follow their photo
WORKERS = 8
LOG, LOG_MOST = "check-log.jsonl", 20_000_000  # bytes; then a new log is started and one old one is kept

SCHEMA = """
CREATE TABLE IF NOT EXISTS shots(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, files TEXT, kind TEXT, sig TEXT, size INT, seen INT,
  sharp REAL, fine REAL, srcw INT, srch INT, w INT, h INT, phash BLOB, dhash BLOB, contrast REAL, bright REAL, unsure INT, developed INT, shaken INT,
  chash TEXT, taken REAL, thumb BLOB, error TEXT, decision TEXT, removed INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS moves(
  id INTEGER PRIMARY KEY, shot INT, src TEXT, dst TEXT, at REAL, state TEXT);
CREATE TABLE IF NOT EXISTS checks(
  shot INT, plugin TEXT, version TEXT, sig TEXT, score REAL, note TEXT, PRIMARY KEY(shot, plugin));
"""
# A plugin's result counts only for the same version of the plugin and an unchanged photo
CHECKED = "JOIN checks c ON c.shot=shots.id AND c.sig=shots.sig AND c.plugin=? AND c.version=?"
FIELDS = "id,path,files,kind,size,sharp,fine,srcw,srch,w,h,phash,dhash,contrast,bright,chash,taken,decision,developed,shaken"
RESULTS = ("sharp", "fine", "srcw", "srch", "w", "h", "phash", "dhash", "contrast", "bright", "unsure", "developed", "shaken", "chash", "taken", "thumb")


def bundle(folder, entries):
    """Turn one folder's files into shots: RAW + JPG + sidecars sharing a name are one photo."""
    by_stem = {}
    for name, size, mtime in entries:
        stem, ext = os.path.splitext(name)
        by_stem.setdefault(stem.lower(), []).append((name, ext.lower(), size, mtime))
    shots = []
    for stem, files in by_stem.items():
        camera = [f for f in files if f[1] in A.RAW | A.JPEG | A.HEIF]
        for f in files:
            if f[1] in A.OTHER:  # PNG/TIFF may be a finished edit: always its own photo
                shots.append((folder, "img", [f]))
        if not camera:
            continue
        raws = [f for f in camera if f[1] in A.RAW]
        pics = [f for f in camera if f[1] not in A.RAW]
        extra = [f for f in files if f[1] in COMPANIONS]
        for f in camera:  # darktable style: photo.arw.xmp
            extra += [g for g in by_stem.get(f[0].lower(), ()) if g[1] == ".xmp"]
        kind = "both" if raws and pics else "raw" if raws else "img"
        shots.append((folder, kind, pics + raws + extra))
    return shots


class Library:
    def __init__(self, root, data_dir, plugins=None):
        self.plugins = plugins
        self.root = os.path.abspath(root)
        os.makedirs(data_dir, exist_ok=True)
        self.log_file = os.path.join(data_dir, LOG)
        self.key = hashlib.sha1(os.path.normcase(self.root).encode()).hexdigest()[:12]
        self.db = sqlite3.connect(os.path.join(data_dir, self.key + ".sqlite"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)
        columns = [r["name"] for r in self.db.execute("PRAGMA table_info(shots)")]
        with self.db:  # saved by an older version: check again what it could have missed, keep all choices
            saved_by = self.db.execute("PRAGMA user_version").fetchone()[0]
            if "developed" not in columns:
                self.db.execute("ALTER TABLE shots ADD COLUMN developed INT")
                self.db.execute("UPDATE shots SET sharp=NULL WHERE unsure=1")
            if "shaken" not in columns:
                self.db.execute("ALTER TABLE shots ADD COLUMN shaken INT")
                self.db.execute("UPDATE shots SET sharp=NULL WHERE sharp>=40 AND unsure=0")
            elif saved_by < 1:  # versions 2 and 3 called some sharp pictures shaken
                self.db.execute("UPDATE shots SET sharp=NULL WHERE sharp<60 AND unsure=0")
            if saved_by < 2:  # up to version 7: sharp photos in fog couldn't be judged, some long shakes were missed
                self.db.execute("UPDATE shots SET sharp=NULL WHERE unsure=1 OR sharp>=40 AND sharp<65")
            self.db.execute("PRAGMA user_version=2")
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.status = dict(phase="idle", found=0, total=0, done=0, errors=0, unreadable=[], message="", eta=None)
        self.groups = []
        self.stamp = 0
        self.moved_cache = {}

    def log(self, lines):
        """Add what was measured to a file on this computer, to find out later why a photo was judged wrongly."""
        try:
            if os.path.exists(self.log_file) and os.path.getsize(self.log_file) > LOG_MOST:
                os.replace(self.log_file, self.log_file + ".old")
            with open(self.log_file, "a", encoding="utf-8") as f:
                for d in lines:
                    f.write(json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()}, ensure_ascii=False) + "\n")
        except (OSError, ValueError):
            pass  # a full disk, a locked file or an odd file name must not stop the check

    # ---------- scan ----------

    def walk(self, exclude):
        found, bad = [], []

        def visit(folder):
            dirs, files = [], []
            with os.scandir(folder) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        low = e.name.lower()
                        if low not in SKIP and not any(fnmatch.fnmatch(low, p) for p in exclude):
                            dirs.append(e.path)
                    elif os.path.splitext(e.name)[1].lower() in A.IMAGES | COMPANIONS and not e.name.startswith("._"):
                        st = e.stat()
                        files.append((e.name, st.st_size, st.st_mtime))
            return dirs, bundle(folder, files)

        with ThreadPoolExecutor(WORKERS * 2) as pool:
            pending = {pool.submit(visit, self.root): self.root}
            while pending:
                finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                for fut in finished:
                    folder = pending.pop(fut)
                    try:
                        dirs, shots = fut.result()
                    except OSError:
                        bad.append(folder)
                        continue
                    found += shots
                    self.status["found"] = len(found)
                    if not self.stop.is_set():
                        pending.update({pool.submit(visit, d): d for d in dirs})
        return found, bad

    def scan(self, exclude=()):
        self.stop.clear()
        self.status.update(phase="listing", found=0, total=0, done=0, errors=0, unreadable=[], message="", eta=None)
        try:
            self._scan([p.strip().lower() for p in exclude if p.strip()])
        except Exception as e:
            self.status.update(phase="idle", message=f"Something went wrong: {e}")

    def _scan(self, exclude):
        found, bad = self.walk(exclude)
        self.status["unreadable"] = bad[:20]
        if self.stop.is_set():
            self.status.update(phase="idle", message="Stopped before any photos were checked.")
            return
        self.sync_moves()
        todo, raws, sigs = [], {}, {}
        runners = self.plugins.runners() if self.plugins else []
        full = set()  # photos that need the app's own checks; the others only need a plugin
        with self.lock, self.db:
            old = {r["path"]: r for r in self.db.execute("SELECT id,path,sig,sharp,error FROM shots")}
            have = {(r["shot"], r["plugin"], r["version"], r["sig"]) for r in self.db.execute("SELECT * FROM checks")}
            self.db.execute("UPDATE shots SET seen=0")
            for folder, kind, files in found:
                path = os.path.join(folder, files[0][0])
                raws[path] = next((os.path.join(folder, f[0]) for f in files if f[1] in A.RAW), None)
                sig = f"{files[0][2]}:{files[0][3]:.0f}"
                sigs[path] = sig
                listing = json.dumps([[f[0], f[2], round(f[3])] for f in files])
                size = sum(f[2] for f in files)
                was = old.get(path)
                if was and was["sig"] == sig:
                    self.db.execute("UPDATE shots SET seen=1,removed=0,files=?,kind=?,size=? WHERE id=?",
                                    (listing, kind, size, was["id"]))
                    if was["sharp"] is None:
                        full.add(path)
                        todo.append(path)
                    elif any((was["id"], r.plugin.key, r.plugin.version, sig) not in have for r in runners):
                        todo.append(path)
                else:
                    self.db.execute(
                        "INSERT INTO shots(path,files,kind,sig,size,seen) VALUES(?,?,?,?,?,1) "
                        "ON CONFLICT(path) DO UPDATE SET files=excluded.files,kind=excluded.kind,sig=excluded.sig,"
                        "size=excluded.size,seen=1,removed=0,sharp=NULL,error=NULL,decision=NULL",
                        (path, listing, kind, sig, size))
                    full.add(path)
                    todo.append(path)
        self.status.update(phase="analyzing", total=len(todo))
        self.log([dict(check=time.strftime("%Y-%m-%d %H:%M:%S"), app=update.current(), folder=self.root, found=len(found),
                       to_check=len(todo), extra_checks={r.plugin.key: r.plugin.version for r in runners})])
        start = time.time()
        todo_iter, batch = iter(todo), []

        def work(path):
            why = {}
            try:
                loaded = A.load(path)
                res = A.analyze(path, raws[path], loaded, why) if path in full else {}
            except Exception as e:
                return path, None, f"{type(e).__name__}: {e}", [], why
            extra = []
            if any(not r.trouble for r in runners):
                view = view_for_plugins(loaded[0])
                info = dict(name=os.path.basename(path), width=loaded[1][0], height=loaded[1][1], taken=loaded[3])
                for r in runners:
                    try:
                        extra.append((r.plugin.key, r.plugin.version, sigs[path], *r.check(view, info)))
                    except Failed as e:  # tried again at the next check
                        self.plugins.trouble[r.plugin.key] = str(e)
            return path, res, None, extra, why

        def save():
            sets = ",".join(f"{c}=:{c}" for c in RESULTS)
            with self.lock, self.db:
                for path, res, err, extra, _ in batch:
                    self.db.executemany("INSERT OR REPLACE INTO checks SELECT id,?,?,?,?,? FROM shots WHERE path=?",
                                        [(*e, path) for e in extra])
                    if res == {}:
                        continue
                    if res:
                        self.db.execute(f"UPDATE shots SET {sets},error=NULL WHERE path=:path", {**res, "path": path})
                    elif path in full:
                        self.db.execute("UPDATE shots SET error=? WHERE path=?", (err, path))
            self.log([dict(photo=path, **({k: res[k] for k in ("sharp", "fine", "unsure", "shaken", "developed", "contrast", "bright", "srcw", "srch")}
                                          if res else {}), **why, **(dict(error=err) if err else {}),
                           **({"extra": {e[0]: [e[3], e[4]] for e in extra}} if extra else {}))
                      for path, res, err, extra, why in batch])
            batch.clear()

        with ThreadPoolExecutor(WORKERS) as pool:
            pending = set()
            while True:
                while len(pending) < WORKERS * 2 and not self.stop.is_set():
                    path = next(todo_iter, None)
                    if path is None:
                        break
                    pending.add(pool.submit(work, path))
                if not pending:
                    break
                finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                for fut in finished:
                    batch.append(fut.result())
                    self.status["done"] += 1
                    self.status["errors"] += batch[-1][2] is not None
                done = self.status["done"]
                self.status["eta"] = (time.time() - start) / done * (len(todo) - done)
                if len(batch) >= 50:
                    save()
        save()
        for r in runners:
            r.close()
        self.status["phase"] = "grouping"
        self.regroup()
        self.status.update(phase="idle", eta=None, message="Stopped."
                           if self.stop.is_set() else "Finished.")

    def regroup(self):
        with self.lock:
            rows = [dict(r) for r in self.db.execute(
                f"SELECT {FIELDS} FROM shots WHERE seen=1 AND removed=0 AND sharp IS NOT NULL")]
        self.groups = [[m["id"] for m in g] for g in A.group(rows, self.thumb)]
        self.stamp += 1

    # ---------- queries ----------

    def _rows(self, where, args=(), join=""):
        with self.lock:
            return [dict(r) for r in self.db.execute(
                f"SELECT {FIELDS} FROM shots {join} WHERE seen=1 AND removed=0 AND sharp IS NOT NULL AND {where}", args)]

    def public(self, s):
        # v changes with the photo, so the browser never reuses a picture of something else
        return dict(id=s["id"], v=s["chash"], name=os.path.basename(s["path"]),
                    folder=os.path.relpath(os.path.dirname(s["path"]), self.root),
                    files=[f[0] for f in json.loads(s["files"])], size=s["size"], w=s["w"], h=s["h"],
                    sharp=round(s["sharp"], 1), fine=round(s["fine"], 1), taken=s["taken"], decision=s["decision"], developed=bool(s["developed"]),
                    shaken=bool(s["shaken"]), notes=self.notes(s["id"]))

    def notes(self, sid):
        """What the plugins found wrong with a photo."""
        out = []
        for p in self.plugins.on() if self.plugins else ():
            with self.lock:
                r = self.db.execute(f"SELECT c.score,c.note FROM shots {CHECKED} WHERE shots.id=?", (p.key, p.version, sid)).fetchone()
            if r and r["score"] is not None and r["score"] < p.limit:
                out.append(f"{p.title}: {r['note'] or 'score ' + str(round(r['score']))}")
        return out

    def check_counts(self, p):
        """How many photos a plugin has checked, could not judge, and has still to check."""
        with self.lock:
            photos = self.db.execute("SELECT COUNT(sharp) FROM shots WHERE seen=1 AND removed=0").fetchone()[0]
            done, judged = self.db.execute(f"SELECT COUNT(*),COUNT(c.score) FROM shots {CHECKED} WHERE seen=1 AND removed=0 "
                                           "AND sharp IS NOT NULL", (p.key, p.version)).fetchone()
        return dict(checked=done, unsure=done - judged, left=photos - done)

    def low(self, p, limit, offset, hide_decided):
        """Photos a plugin gave a low score, worst first."""
        extra = " AND decision IS NULL" if hide_decided else ""
        return [self.public(s) for s in self._rows(f"c.score<?{extra} ORDER BY c.score,id LIMIT 60 OFFSET ?",
                                                   (p.key, p.version, limit, offset), CHECKED)]

    def summary(self):
        with self.lock:
            r = dict(self.db.execute(
                "SELECT COUNT(sharp) photos, SUM(unsure) unsure, SUM(decision='remove') marked, SUM(error IS NOT NULL) failed, "
                "SUM(CASE WHEN decision='remove' THEN size ELSE 0 END) bytes "
                "FROM shots WHERE seen=1 AND removed=0").fetchone())
            r["moved"] = self.db.execute("SELECT COUNT(DISTINCT shot) FROM moves WHERE state='moved'").fetchone()[0]
        return {**{k: v or 0 for k, v in r.items()}, "groups": len(self.groups), "stamp": self.stamp,
                "root": self.root, "key": self.key, "removed_dir": os.path.join(self.root, REMOVED), "status": self.status}

    def histogram(self, p=None):
        what, join, only, args = ("c.score", CHECKED, "c.score IS NOT NULL", (p.key, p.version)) if p else ("sharp", "", "unsure=0", ())
        with self.lock:
            rows = self.db.execute(f"SELECT MIN(99,CAST({what} AS INT)) b, COUNT(*) n FROM shots {join} "
                                   f"WHERE seen=1 AND removed=0 AND sharp IS NOT NULL AND {only} GROUP BY b", args).fetchall()
        out = [0] * 100
        for r in rows:
            out[r["b"]] = r["n"]
        return out

    def blurry(self, limit, offset, hide_decided, unsure=False):
        extra = " AND decision IS NULL" if hide_decided else ""
        which = "unsure=1 AND 101>?" if unsure else "unsure=0 AND sharp<?"
        rows = self._rows(f"{which}{extra} ORDER BY sharp,id LIMIT 60 OFFSET ?", (limit, offset))
        return [self.public(s) for s in rows]

    def moved(self, best, members):
        """Compare the would-be keeper with each other member; results are remembered."""
        view = None
        for m in members:
            if m["chash"] == best["chash"]:
                continue
            pair = (best["chash"], m["chash"])
            if pair not in self.moved_cache:
                if view is None:
                    view = A.motion_view(self.thumb(best["id"]))
                self.moved_cache[pair] = A.something_moved(view, A.motion_view(self.thumb(m["id"])))
            if self.moved_cache[pair]:
                return True
        return False

    def open_groups(self, hide_decided):
        """Groups still worth reviewing; photos already rejected as blurry drop out."""
        live = {s["id"]: s for s in self._rows("1")}
        out = []
        for n, ids in enumerate(self.groups, 1):
            members = [live[i] for i in ids if i in live]
            if hide_decided:
                members = [m for m in members if m["decision"] != "remove"]
                if len(members) < 2 or all(m["decision"] for m in members):
                    continue
            if len(members) >= 2:
                out.append((n, members))
        return out

    def describe(self, n, members):
        best = A.pick_best(members)
        moved = self.moved(best, members)
        if moved:  # sharpness can't tell which moment matters, so suggest nothing
            members.sort(key=lambda m: (m["taken"] or 0, m["path"]))
        else:
            members.sort(key=lambda m: (m is not best, -A.comparable_sharpness(m)))
        same = len({tuple(sorted((m["srcw"], m["srch"]))) for m in members}) == 1
        return dict(key=n, best=None if moved else best["id"], moved=moved,
                    identical=len({m["chash"] for m in members}) == 1,
                    mixed=A.mixed_exposure(members), versions=A.mixed_versions(members), same_size=same,
                    items=[self.public(m) for m in members])

    def duplicates(self, offset, hide_decided):
        groups = self.open_groups(hide_decided)
        return dict(total=len(groups), groups=[self.describe(n, m) for n, m in groups[offset:offset + 20]])

    def save_summary(self, base):
        """Write unfinished groups as a short text file plus preview sheets, for a second opinion."""
        name = re.sub(r"[^\w -]+", "_", os.path.basename(self.root) or "photos")
        out = os.path.join(base, f"{name} {self.key[:6]}")
        os.makedirs(out, exist_ok=True)
        for f in os.listdir(out):  # sheets from an earlier save
            if re.fullmatch(r"sheet-\d+\.jpg", f):
                os.remove(os.path.join(out, f))
        groups = [self.describe(n, m) for n, m in self.open_groups(True)]
        lines, cells = [], []
        for g in groups:
            notes = [t for k, t in (("identical", "identical copies"), ("moved", "something moved"),
                                    ("mixed", "exposures differ"), ("versions", "different sizes or folders")) if g[k]]
            best = next((i["name"] for i in g["items"] if i["id"] == g["best"]), "none")
            lines += [f"## Group {g['key']}", f"Suggested: {best}. Notes: {', '.join(notes) or 'none'}.", ""]
            for i in g["items"]:
                where = "" if i["folder"] == "." else f" in {i['folder']}"
                lines.append(f"- {i['name']}{where}: sharpness {i['sharp']}, fine detail {i['fine']}, "
                             f"{i['w']}x{i['h']}" + (f", marked {i['decision']}" if i["decision"] else ""))
                cells.append((g["key"], i["name"], i["id"], i["id"] == g["best"]))
            lines.append("")
        per = A.SHEET_COLUMNS * A.SHEET_ROWS
        sheets = 0
        for a in range(0, len(cells), per):
            sheets += 1
            part = [(f"{n}: {name}", self.thumb(i), best) for n, name, i, best in cells[a:a + per]]
            A.sheet(part).save(os.path.join(out, f"sheet-{sheets:02}.jpg"), quality=85)
        head = ["# Photo Cull summary", "", f"Folder: {self.root}",
                f"Groups still to decide: {len(groups)}, with {len(cells)} photos.", "",
                "## What to do", "",
                "Help the owner choose which photos to keep. For each group, name the best photo or photos by group number",
                "and file name, with a short reason. Look at the subject, the moment, the pose and the framing. Say so when",
                "a choice is too close to call or the previews don't show enough. The owner makes the final decision.", "",
                "## How to read this", "",
                "The preview sheets (sheet-01.jpg and so on) show the photos in the order listed here. Each label is the group number and file name.",
                "A yellow frame marks the app's suggestion. It is based on sharpness only and knows nothing about the subject.",
                "Previews are too small to judge fine focus, so use the numbers (0-100, higher is sharper) or open the original.",
                ""]
        with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(head + lines))
        return dict(path=out, groups=len(groups), sheets=sheets)

    def marked(self, offset):
        live = {s["id"]: s["decision"] for s in self._rows("1")}
        wiped = sum(1 for g in self.groups
                    if len([i for i in g if i in live]) > 1 and all(live.get(i, "remove") == "remove" for i in g))
        rows = self._rows("decision='remove' ORDER BY path LIMIT 60 OFFSET ?", (offset,))
        return dict(items=[self.public(s) for s in rows], wiped=wiped)

    def failed(self):
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT path,error FROM shots WHERE seen=1 AND removed=0 AND error IS NOT NULL ORDER BY path LIMIT 500")]

    def decide(self, changes):
        with self.lock, self.db:
            self.db.executemany("UPDATE shots SET decision=? WHERE id=?",
                                [(d if d in ("keep", "remove") else None, int(i)) for i, d in changes.items()])

    def thumb(self, sid):
        with self.lock:
            r = self.db.execute("SELECT thumb FROM shots WHERE id=?", (sid,)).fetchone()
        return r and r["thumb"]

    def developed_raw(self, sid):
        """The RAW file of a photo that was judged from its RAW, otherwise None."""
        with self.lock:
            r = self.db.execute("SELECT path,files FROM shots WHERE id=? AND developed=1", (sid,)).fetchone()
        if r:
            for name, *_ in json.loads(r["files"]):
                if os.path.splitext(name)[1].lower() in A.RAW:
                    return os.path.join(os.path.dirname(r["path"]), name)

    def path_of(self, sid):
        with self.lock:
            r = self.db.execute("SELECT path FROM shots WHERE id=?", (sid,)).fetchone()
        return r and r["path"]

    # ---------- moving ----------

    def _listed(self):
        """The list beside the moved photos: (line, [(src, dst), ...]) for each photo. No pairs if a line can't be used."""
        try:
            with open(os.path.join(self.root, REMOVED, MOVES), encoding="utf-8", errors="replace") as f:
                lines = [line for line in f.read().split("\n") if line.strip()]
        except FileNotFoundError:
            return []
        out = []
        for line in lines:
            try:
                pairs = [tuple(os.path.normpath(os.path.join(self.root, p)) for p in (src, os.path.join(REMOVED, dst)))
                         for src, dst in json.loads(line)["files"]]
                inside = all(self._within(src, self.root) and self._within(dst, os.path.join(self.root, REMOVED)) for src, dst in pairs)
                out.append((line, pairs if inside else []))
            except (ValueError, KeyError, TypeError):  # cut short, or changed by hand
                out.append((line, []))
        return out

    @staticmethod
    def _within(path, folder):
        return os.path.normcase(path).startswith(os.path.join(os.path.normcase(folder), ""))

    def _line(self, pairs):
        # Relative, so that it still works if the drive gets another letter or the whole folder is moved
        return json.dumps(dict(files=[[os.path.relpath(src, self.root), os.path.relpath(dst, os.path.join(self.root, REMOVED))]
                                      for src, dst in pairs]))

    def _list(self, photos):
        with open(os.path.join(self.root, REMOVED, MOVES), "a", encoding="utf-8") as f:
            for pairs in photos:
                f.write("\n" + self._line(pairs))  # starts a new line, in case the last one was cut short

    def _unlist(self, gone):
        """Take files that are back in their place off the list."""
        gone, file = {os.path.normcase(p) for p in gone}, os.path.join(self.root, REMOVED, MOVES)
        try:
            lines = []
            for line, pairs in self._listed():
                left = [p for p in pairs if os.path.normcase(p[1]) not in gone]
                if left or not pairs:
                    lines.append(line if left == pairs else self._line(left))
            if lines:
                with open(file + ".new", "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                os.replace(file + ".new", file)
            elif os.path.exists(file):
                os.remove(file)
        except OSError:
            pass  # files that are no longer in REMOVED are ignored when the list is read

    def sync_moves(self):
        """Learn about moved photos from the list if the saved results don't know them, and the other way round."""
        if not os.path.isdir(os.path.join(self.root, REMOVED)):
            return
        try:
            listed = [pairs for _, pairs in self._listed()]
            with self.lock:
                rows = [dict(r) for r in self.db.execute("SELECT * FROM moves WHERE state='moved' ORDER BY id")]
            known, on_list = {os.path.normcase(m["dst"]) for m in rows}, {os.path.normcase(p[1]) for pairs in listed for p in pairs}
            for pairs in reversed(listed):  # if a name was used twice, the last move counts
                new = [p for p in pairs if os.path.normcase(p[1]) not in known and os.path.exists(p[1])]
                if not new:
                    continue
                known.update(os.path.normcase(p[1]) for p in new)
                with self.lock, self.db:
                    self.db.execute("INSERT OR IGNORE INTO shots(path,files,sig,seen,removed) VALUES(?,'[]','',0,1)", (pairs[0][0],))
                    sid = self.db.execute("SELECT id FROM shots WHERE path=?", (pairs[0][0],)).fetchone()[0]
                    self.db.executemany("INSERT INTO moves(shot,src,dst,at,state) VALUES(?,?,?,?,'moved')",
                                        [(sid, src, dst, time.time()) for src, dst in new])
            missing = {}  # moved by version 8 or older
            for m in rows:
                if os.path.normcase(m["dst"]) not in on_list and os.path.exists(m["dst"]):
                    missing.setdefault(m["shot"], []).append((m["src"], m["dst"]))
            if missing:
                self._list(missing.values())
        except OSError:
            pass  # tried again at the next check

    def move_marked(self):
        """Rename rejected photos into REMOVED on the same share. Never deletes or overwrites."""
        moved, problems = 0, []
        for s in self._rows("decision='remove'"):
            folder, files = os.path.dirname(s["path"]), json.loads(s["files"])
            target = os.path.join(self.root, REMOVED, os.path.relpath(folder, self.root))
            done, pairs, stuck = [], [], set()
            try:
                for name, size, mtime in files:
                    st = os.stat(os.path.join(folder, name))
                    if st.st_size != size or abs(st.st_mtime - mtime) > 2:
                        raise OSError(f"{name} changed since the scan")
                os.makedirs(target, exist_ok=True)
                pairs = [(os.path.join(folder, name), self._free(os.path.join(target, name))) for name, _, _ in files]
                self._list([pairs])
                for src, dst in pairs:
                    with self.lock, self.db:  # written down before the file moves
                        mid = self.db.execute("INSERT INTO moves(shot,src,dst,at,state) VALUES(?,?,?,?,'moved')",
                                              (s["id"], src, dst, time.time())).lastrowid
                    done.append((mid, src, dst, False))
                    os.rename(src, dst)
                    done[-1] = (mid, src, dst, True)
                with self.lock, self.db:
                    self.db.execute("UPDATE shots SET removed=1 WHERE id=?", (s["id"],))
                moved += 1
            except OSError as e:
                for mid, src, dst, renamed in reversed(done):  # keep RAW+JPG together
                    try:
                        if renamed:
                            os.rename(dst, src)
                        with self.lock, self.db:
                            self.db.execute("DELETE FROM moves WHERE id=?", (mid,))
                    except OSError:
                        stuck.add(dst)
                self._unlist([dst for _, dst in pairs if dst not in stuck])
                problems.append(f"{s['path']}: {e}")
        return dict(moved=moved, problems=problems)

    @staticmethod
    def _free(path):
        stem, ext = os.path.splitext(path)
        n = 1
        while os.path.exists(path):
            path = f"{stem} ({n}){ext}"
            n += 1
        return path

    def restore(self):
        """Put every moved photo back where it came from."""
        with self.lock:
            rows = [dict(r) for r in self.db.execute("SELECT * FROM moves WHERE state='moved' ORDER BY id DESC")]
        problems, bad, shots, back = [], set(), set(), []
        for m in rows:
            shots.add(m["shot"])
            try:
                if os.path.exists(m["dst"]):
                    if os.path.exists(m["src"]):
                        raise OSError("a file with that name is there again")
                    os.makedirs(os.path.dirname(m["src"]), exist_ok=True)
                    os.rename(m["dst"], m["src"])
                elif not os.path.exists(m["src"]):
                    raise OSError("no longer in the removed folder")
                with self.lock, self.db:
                    self.db.execute("UPDATE moves SET state='restored' WHERE id=?", (m["id"],))
                back.append(m["dst"])
            except OSError as e:
                bad.add(m["shot"])
                problems.append(f"{m['src']}: {e}")
        with self.lock, self.db:
            self.db.executemany("UPDATE shots SET removed=0,decision=NULL WHERE id=?", [(i,) for i in shots - bad])
        self._unlist(back)
        return dict(restored=len(shots - bad), problems=problems)
