"""End-to-end tests on generated photos: python -m unittest"""
import http.client
import json
import os
import shutil
import socket
import tempfile
import threading
import unittest
from unittest import mock
from http.server import ThreadingHTTPServer

import cv2
import numpy as np
from PIL import Image

import analyze
from library import MOVES, REMOVED, Library
from photo_cull import App, Handler, find_port


def scene(seed, w=2400, h=1600):
    rng = np.random.default_rng(seed)
    img = cv2.resize(rng.integers(40, 200, (4, 6, 3), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    for _ in range(140):
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        x, y, r = int(rng.integers(w)), int(rng.integers(h)), int(rng.integers(15, 160))
        if rng.random() < .5:
            cv2.circle(img, (x, y), r, c, -1, cv2.LINE_AA)
        else:
            cv2.fillPoly(img, [np.int32([x, y]) + rng.integers(-r, r, (3, 2)).astype(np.int32)], c, cv2.LINE_AA)
    return img


def save(root, name, img, taken=None, quality=92):
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im, exif = Image.fromarray(img[:, :, ::-1]), Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = taken
    im.save(path, quality=quality, exif=exif)
    return path


def blur(img, s):
    return cv2.GaussianBlur(img, (0, 0), s)


def reframe(img, n):
    """Handheld drift between burst frames: a few percent sideways and down."""
    return img[n * 40:1300 + n * 40, n * 70:2000 + n * 70]


def build(root):
    a, b, c, d, e = (scene(i) for i in range(1, 6))
    save(root, "trip/sharp.jpg", a, "2020:01:01 10:00:00")
    save(root, "trip/soft.jpg", blur(b, 8), "2020:01:01 11:00:00")
    bokeh = blur(c, 15)
    bokeh[500:1100, 900:1500] = c[500:1100, 900:1500]
    save(root, "trip/portrait.jpg", bokeh, "2020:01:01 12:00:00")
    for n, s in ((1, 2.5), (2, 0), (3, 1.2)):  # burst: middle frame is the sharp one
        save(root, f"burst/b{n}.jpg", blur(reframe(d, n), s) if s else reframe(d, n),
             f"2020:01:02 10:00:0{n}")
    save(root, "burst/b4.jpg", scene(20), "2020:01:02 10:00:04")  # turned to another view mid-burst
    rng = np.random.default_rng(0)
    for n, img, k in (("sharp", scene(21), .2), ("soft", blur(scene(22), 8), .2), ("black", scene(23), .015)):
        under = np.clip(img * k + rng.normal(0, .6, img.shape), 0, 255).round().astype(np.uint8)
        save(root, f"under/{n}_under.jpg", under)
    fog = blur(scene(30), 60)  # nothing in it to focus on, bar one small sharp boat
    cv2.fillPoly(fog, [np.int32([[1200, 800], [1290, 800], [1245, 720]])], (20, 20, 20), cv2.LINE_AA)
    save(root, "under/fog.jpg", fog)
    for n, k in ((1, 1), (2, .6), (3, .35)):
        save(root, f"bracket/e{n}.jpg", (scene(24) * k).astype(np.uint8), f"2020:01:04 10:00:0{n}")
    for n, x in ((1, 700), (2, 1500), (3, None)):  # bird flies off; the empty frame is the sharpest
        img = blur(scene(31), 0.1 if x is None else 1.5)
        if x:
            cv2.ellipse(img, (x, 800), (170, 90), 20, 0, 360, (230, 140, 20), -1, cv2.LINE_AA)
        save(root, f"flight/f{n}.jpg", img, f"2020:01:05 10:00:0{n}")
    orig = save(root, "copies/orig.jpg", e, "2020:01:03 10:00:00")
    shutil.copy2(orig, os.path.join(root, "copies/orig copy.jpg"))
    save(root, "copies/small.jpg", cv2.resize(e, (900, 600), interpolation=cv2.INTER_AREA), quality=80)
    # same scene a year apart: not a duplicate
    save(root, "tripod/y1.jpg", scene(9), "2020:05:01 10:00:00")
    save(root, "tripod/y2.jpg", np.roll(scene(9), 4, 1), "2021:05:01 10:00:00")
    # RAW + JPG + sidecars are one photo
    save(root, "pair/p1.jpg", blur(scene(11), 8))
    for n in ("pair/p1.ARW", "pair/p1.xmp", "pair/p1.ARW.xmp", "pair/notes.txt"):
        with open(os.path.join(root, n), "w") as f:
            f.write("raw " + n)
    save(root, "Astro 2020/stars.jpg", scene(12))
    save(root, "trip/@eaDir/sharp.jpg", a)
    with open(os.path.join(root, "trip/broken.jpg"), "wb") as f:
        f.write(b"not a photo")


def tree(root):
    return {os.path.relpath(os.path.join(d, f), root).replace("\\", "/"): os.path.getsize(os.path.join(d, f))
            for d, _, fs in os.walk(root) for f in fs}


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = tempfile.mkdtemp()
        build(cls.template)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.template)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "photos")
        shutil.copytree(self.template, self.root)
        self.lib = Library(self.root, os.path.join(self.tmp, "data"))
        self.lib.scan(["Astro*"])
        self.all = {s["name"]: s for s in self.lib.blurry(101, 0, False)}

    def tearDown(self):
        self.lib.db.close()
        shutil.rmtree(self.tmp)

    def test_log(self):
        with open(self.lib.log_file, encoding="utf-8") as f:
            first, *photos = map(json.loads, f)
        self.assertEqual(first["folder"], self.lib.root)
        self.assertEqual(first["to_check"], len(photos))
        by = {os.path.basename(d["photo"]): d for d in photos}
        self.assertLess(by["soft.jpg"]["edges"], by["sharp.jpg"]["edges"])
        self.assertIn("limit", by["sharp.jpg"])
        with mock.patch("library.LOG_MOST", 10):
            self.lib.log([dict(photo="next")])
        self.assertTrue(os.path.exists(self.lib.log_file + ".old"))
        with mock.patch("builtins.open", side_effect=PermissionError):
            self.lib.log([dict(photo="locked")])  # doesn't raise

    def test_scan_and_focus(self):
        self.assertEqual(self.lib.status["message"], "Finished.")
        self.assertNotIn("stars.jpg", self.all)
        self.assertEqual(len(self.all), 21)
        self.assertEqual(self.lib.summary()["failed"], 1)
        self.assertLess(self.all["soft.jpg"]["sharp"], 45)
        self.assertGreater(self.all["sharp.jpg"]["sharp"], 55)
        self.assertGreater(self.all["portrait.jpg"]["sharp"], 55)
        self.assertEqual(self.all["p1.jpg"]["files"], ["p1.jpg", "p1.ARW", "p1.xmp", "p1.ARW.xmp"])

    def test_underexposed(self):
        self.assertGreater(self.all["sharp_under.jpg"]["sharp"], 55)
        self.assertLess(self.all["soft_under.jpg"]["sharp"], 45)
        self.assertEqual([s["name"] for s in self.lib.blurry(45, 0, False, unsure=True)], ["black_under.jpg", "fog.jpg"])

    def test_bracket_is_flagged(self):
        flags = {g["items"][0]["folder"]: g["mixed"] for g in self.lib.duplicates(0, True)["groups"]}
        self.assertEqual(flags, {"bracket": True, "burst": False, "flight": False, "copies": False})

    def test_dark_photo_is_checked_from_raw(self):
        black = os.path.join(self.root, "under", "black_under.jpg")
        self.assertTrue(analyze.analyze(black, black[:-3] + "ARW")["unsure"])  # no readable RAW: stays unsure
        grain = np.random.default_rng(1).normal(0, 1, (1600, 2400, 1))
        soft, lit = blur(scene(23), 12), scene(23)
        for raw, unsure, low, high in ((lit, 0, 55, 100), (soft, 0, 0, 40), (soft + grain * 45, 1, 0, 100), (None, 1, 0, 100)):
            raw = None if raw is None else np.clip(raw, 0, 255).astype(np.uint8)
            with mock.patch.object(analyze, "develop", return_value=raw) as dev:
                r = analyze.analyze(black, "x.ARW")
                self.assertEqual((r["unsure"], r["developed"]), (unsure, 1 - unsure))
                self.assertTrue(low <= r["sharp"] <= high, r["sharp"])
                dev.assert_called_once()
                dev.reset_mock()
                analyze.analyze(os.path.join(self.root, "trip", "sharp.jpg"), "x.ARW")
                dev.assert_not_called()  # RAW files are only opened when needed

    def test_older_saved_results_are_upgraded(self):
        self.lib.decide({self.all["sharp.jpg"]["id"]: "keep"})
        with self.lib.db as db:
            db.execute("ALTER TABLE shots DROP COLUMN developed")
        lib = Library(self.root, os.path.join(self.tmp, "data"))
        try:
            lib.scan(["Astro*"])
            self.assertEqual(lib.status["total"], 3)  # two unsure photos and the broken file
            kept = [s["name"] for s in lib.blurry(101, 0, False) if s["decision"] == "keep"]
            self.assertEqual(kept, ["sharp.jpg"])
        finally:
            lib.db.close()

    def test_saved_results_from_before_shake_detection(self):
        self.lib.decide({self.all["soft.jpg"]["id"]: "remove"})
        with self.lib.db as db:
            again = db.execute("SELECT COUNT(*) FROM shots WHERE sharp>=40 AND unsure=0 OR sharp IS NULL").fetchone()[0]
            db.execute("ALTER TABLE shots DROP COLUMN shaken")
        lib = Library(self.root, os.path.join(self.tmp, "data"))
        try:
            lib.scan(["Astro*"])
            self.assertEqual(lib.status["total"], again)
            self.assertEqual({s["name"]: s["sharp"] for s in lib.blurry(101, 0, False)},
                             {n: s["sharp"] for n, s in self.all.items()})
            self.assertEqual(lib.summary()["marked"], 1)
        finally:
            lib.db.close()

    def test_shaken_photo(self):
        rng = np.random.default_rng(5)
        img = cv2.resize(scene(40), (3600, 2400)).astype(np.float32)
        img = np.clip(img + rng.normal(0, 30, (2400, 3600, 1)), 0, 255)  # texture, as on a stone wall
        for angle in (0, 30, 90, 135):
            with self.subTest(angle):
                k = np.zeros((25, 25), np.float32)
                d = np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))]) * 10
                cv2.line(k, tuple(int(v) for v in (12 - d).round()), tuple(int(v) for v in (12 + d).round()), 1)
                shaken = cv2.filter2D(img, -1, k / k.sum()).astype(np.uint8)
                score, _, _, _, flag = analyze.focus(cv2.cvtColor(shaken, cv2.COLOR_BGR2GRAY))
                self.assertLess(score, 40)
        score, _, _, _, flag = analyze.focus(cv2.cvtColor(img.astype(np.uint8), cv2.COLOR_BGR2GRAY))
        self.assertGreater(score, 55)
        self.assertFalse(flag)

    def test_smooth_pictures_are_not_called_shaken(self):
        img = np.full((2400, 3600), 200, np.uint8)  # a drawing: clean outlines in few directions, no texture
        rng = np.random.default_rng(3)
        for level in (150, 110, 70, 30):
            for x in range(0, 3600, 60):
                y = 600 + (150 - level) * 12 + int(rng.integers(-80, 80))
                cv2.fillPoly(img, [np.int32([[x - 50, y + 160], [x + 50, y + 160], [x, y]])], level, cv2.LINE_AA)
            cv2.rectangle(img, (0, 600 + (150 - level) * 12 + 100), (3600, 2400), level, -1)
        smooth = cv2.cvtColor(cv2.resize(scene(41), (3600, 2400), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2GRAY)
        smooth = cv2.bilateralFilter(smooth, 9, 25, 4)  # noise removal, as in phones
        for name, g in (("drawing", img), ("smoothed", smooth)):
            with self.subTest(name):
                score, _, _, _, shaken = analyze.focus(g)
                self.assertGreater(score, 55)
                self.assertFalse(shaken)

    def test_fog(self):
        rng = np.random.default_rng(8)
        view = cv2.cvtColor(cv2.resize(scene(42), (3600, 2400)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        faint = 170 + (view - view.mean()) * .12  # fog takes away contrast, not sharpness
        for name, img, unsure in (("sharp", faint, False), ("soft", blur(faint, 14), True), ("only grain", np.full_like(faint, 170), True)):
            with self.subTest(name):
                why = {}
                g = np.clip(img + rng.normal(0, 1.5, img.shape), 0, 255).astype(np.uint8)
                score, _, no_verdict, _, shaken = analyze.focus(g, why)
                self.assertEqual((no_verdict, shaken), (unsure, False))
                if not unsure:
                    self.assertLess(why["least"], analyze.CLEAR)
                    self.assertGreater(score, 45)

    def test_long_shake_in_a_mostly_empty_photo(self):
        rng = np.random.default_rng(9)
        img = np.full((2400, 3600), 225, np.float32)
        for _ in range(500):  # a tree in the corner of an empty sky
            x, y = int(rng.integers(2700, 3600)), int(rng.integers(1500, 2400))
            dx, dy = (int(v) for v in rng.integers(-90, 90, 2))
            cv2.line(img, (x, y), (x + dx, y + dy), int(rng.integers(20, 140)), int(rng.integers(3, 14)), cv2.LINE_AA)
        for length, expected in ((0, False), (70, True)):
            with self.subTest(length):
                why = {}
                g = cv2.blur(img, (length, 1)) if length else img
                score, _, _, _, shaken = analyze.focus(g.astype(np.uint8), why)
                if length:
                    self.assertIn("long_limit", why)  # too little texture for the usual test
                self.assertEqual((shaken, score < 40), (expected, expected))

    def test_results_from_before_fog_was_judged(self):
        again = sum(40 <= s["sharp"] < 65 for s in self.all.values()) + 3  # two unsure photos and the broken file
        self.lib.decide({self.all["sharp.jpg"]["id"]: "keep"})
        with self.lib.db as db:
            db.execute("PRAGMA user_version=1")
        lib = Library(self.root, os.path.join(self.tmp, "data"))
        try:
            lib.scan(["Astro*"])
            self.assertEqual(lib.status["total"], again)
            self.assertEqual([s["name"] for s in lib.blurry(101, 0, False) if s["decision"] == "keep"], ["sharp.jpg"])
        finally:
            lib.db.close()
        lib = Library(self.root, os.path.join(self.tmp, "data"))
        try:
            lib.scan(["Astro*"])
            self.assertEqual(lib.status["total"], 1)  # only once; the broken file is always tried again
        finally:
            lib.db.close()

    def test_results_from_versions_that_overdid_shake(self):
        self.lib.decide({self.all["sharp.jpg"]["id"]: "keep"})
        with self.lib.db as db:
            db.execute("UPDATE shots SET sharp=20, shaken=1 WHERE path LIKE '%sharp.jpg'")
            db.execute("PRAGMA user_version=0")
        lib = Library(self.root, os.path.join(self.tmp, "data"))
        try:
            lib.scan(["Astro*"])
            s = next(s for s in lib.blurry(101, 0, False) if s["name"] == "sharp.jpg")
            self.assertEqual((s["sharp"], s["shaken"], s["decision"]), (self.all["sharp.jpg"]["sharp"], False, "keep"))
            lib.scan(["Astro*"])
            self.assertEqual(lib.status["total"], 1)  # only the broken file is tried again
        finally:
            lib.db.close()

    def test_possible_edits_are_flagged(self):
        flags = {g["items"][0]["folder"]: g["versions"] for g in self.lib.duplicates(0, True)["groups"]}
        self.assertEqual(flags, {"bracket": False, "burst": False, "flight": False, "copies": True})

    def test_no_suggestion_when_something_moved(self):
        groups = {g["items"][0]["folder"]: g for g in self.lib.duplicates(0, True)["groups"]}
        self.assertTrue(groups["flight"]["moved"])
        self.assertIsNone(groups["flight"]["best"])
        self.assertEqual([i["name"] for i in groups["flight"]["items"]], ["f1.jpg", "f2.jpg", "f3.jpg"])
        self.assertFalse(groups["burst"]["moved"])
        self.assertFalse(groups["copies"]["moved"])

    def test_saved_summary(self):
        before = tree(self.root)
        r = self.lib.save_summary(os.path.join(self.tmp, "review"))
        self.assertEqual((r["groups"], r["sheets"]), (4, 1))
        with open(os.path.join(r["path"], "summary.md"), encoding="utf-8") as f:
            text = f.read()
        flight = text[text.index("- f1.jpg") - 80:text.index("- f1.jpg")]
        self.assertIn("Suggested: none. Notes: something moved", flight)
        self.assertIn("## What to do", text)
        self.assertIn("Suggested: b2.jpg", text)
        self.assertEqual(sorted(os.listdir(r["path"])), ["sheet-01.jpg", "summary.md"])
        self.assertEqual(tree(self.root), before)

    def test_duplicates(self):
        got = {frozenset(i["name"] for i in g["items"]): g for g in self.lib.duplicates(0, True)["groups"]}
        self.assertEqual(set(got), {frozenset(["b1.jpg", "b2.jpg", "b3.jpg"]),
                                    frozenset(["orig.jpg", "orig copy.jpg", "small.jpg"]),
                                    frozenset(["e1.jpg", "e2.jpg", "e3.jpg"]),
                                    frozenset(["f1.jpg", "f2.jpg", "f3.jpg"])})
        best = {g["items"][0]["name"] for g in got.values() if not g["mixed"] and not g["moved"]}
        self.assertEqual(best, {"b2.jpg", "orig.jpg"})
        # rejecting as blurry removes a photo from its duplicate group
        self.lib.decide({self.all["b1.jpg"]["id"]: "remove"})
        names = [{i["name"] for i in g["items"]} for g in self.lib.duplicates(0, True)["groups"]]
        self.assertIn({"b2.jpg", "b3.jpg"}, names)

    def test_move_and_restore(self):
        before = tree(self.root)
        self.lib.decide({self.all[n]["id"]: "remove" for n in ("p1.jpg", "soft.jpg")})
        self.assertEqual(self.lib.move_marked(), dict(moved=2, problems=[]))
        after = tree(self.root)
        self.assertTrue(after.pop(f"{REMOVED}/{MOVES}"))
        self.assertEqual(sorted(k for k in after if k.startswith(REMOVED)), sorted(
            f"{REMOVED}/{p}" for p in ("trip/soft.jpg", "pair/p1.jpg", "pair/p1.ARW", "pair/p1.xmp", "pair/p1.ARW.xmp")))
        self.assertIn("pair/notes.txt", after)
        self.assertEqual(sorted(after.values()), sorted(before.values()))
        self.lib.scan(["Astro*"])
        self.assertEqual(self.lib.status["total"], 1)  # only the broken file is retried
        self.assertEqual(self.lib.restore(), dict(restored=2, problems=[]))
        self.assertEqual(tree(self.root), before)

    def lose_data(self, root=None):
        """Start again with an empty data folder, as if the old one was deleted."""
        self.lib.db.close()
        self.lib = Library(root or self.root, tempfile.mkdtemp(dir=self.tmp))
        self.lib.sync_moves()  # what a check does first

    def test_put_back_without_the_data_folder(self):
        before = tree(self.root)
        self.lib.decide({self.all[n]["id"]: "remove" for n in ("p1.jpg", "soft.jpg")})
        self.lib.move_marked()
        elsewhere = os.path.join(self.tmp, "other drive")
        os.rename(self.root, elsewhere)
        self.lose_data(elsewhere)
        self.assertEqual(self.lib.summary()["moved"], 2)
        self.lib.sync_moves()
        self.assertEqual(self.lib.summary()["moved"], 2)
        self.assertEqual(self.lib.restore(), dict(restored=2, problems=[]))
        self.assertEqual(tree(elsewhere), before)
        self.lib.scan(["Astro*"])
        self.assertIn("soft.jpg", {s["name"] for s in self.lib.blurry(101, 0, False)})

    def test_scan_finds_photos_moved_before(self):
        self.lib.decide({self.all["soft.jpg"]["id"]: "remove"})
        self.lib.move_marked()
        self.lib.db.close()
        self.lib = Library(self.root, os.path.join(self.tmp, "data2"))
        self.lib.scan(["Astro*"])
        self.assertEqual(self.lib.summary()["moved"], 1)
        self.assertNotIn("soft.jpg", {s["name"] for s in self.lib.blurry(101, 0, False)})

    def test_moves_from_older_versions_get_a_list(self):
        before = tree(self.root)
        self.lib.decide({self.all["p1.jpg"]["id"]: "remove"})
        self.lib.move_marked()
        os.remove(os.path.join(self.root, REMOVED, MOVES))
        self.lib.sync_moves()
        self.lose_data()
        self.assertEqual(self.lib.restore(), dict(restored=1, problems=[]))
        self.assertEqual(tree(self.root), before)

    def test_damaged_list_of_moves(self):
        self.lib.decide({self.all["soft.jpg"]["id"]: "remove"})
        self.lib.move_marked()
        file = os.path.join(self.root, REMOVED, MOVES)
        with open(file, encoding="utf-8") as f:
            good = f.read()
        outside = os.path.join(self.tmp, "outside.jpg")
        with open(outside, "w") as f:
            f.write("not ours")
        lines = [json.dumps(dict(files=f)) for f in ([["../stolen.jpg", "trip/soft.jpg"]], [["a.jpg", "../../outside.jpg"]],
                                                     [[outside, outside]], [["gone.jpg", "gone.jpg"]], [[1, 2]], 5)]
        with open(file, "w", encoding="utf-8") as f:
            f.write("\n".join([*lines, "[]", good[:20]]) + good)
        self.lose_data()
        self.assertEqual(self.lib.summary()["moved"], 1)
        self.assertEqual(self.lib.restore(), dict(restored=1, problems=[]))
        self.assertTrue(os.path.exists(os.path.join(self.root, "trip", "soft.jpg")))
        self.assertTrue(os.path.exists(outside))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "stolen.jpg")))

    def test_list_keeps_what_could_not_be_put_back(self):
        self.lib.decide({self.all[n]["id"]: "remove" for n in ("sharp.jpg", "soft.jpg")})
        self.lib.move_marked()
        src = os.path.join(self.root, "trip", "sharp.jpg")
        with open(src, "w") as f:
            f.write("new file")
        self.assertEqual(self.lib.restore()["restored"], 1)
        self.lose_data()
        self.assertEqual(self.lib.summary()["moved"], 1)
        os.remove(src)
        self.assertEqual(self.lib.restore(), dict(restored=1, problems=[]))
        self.assertGreater(os.path.getsize(src), 1000)

    def test_no_move_without_the_list(self):
        self.lib.decide({self.all["soft.jpg"]["id"]: "remove"})
        with mock.patch.object(self.lib, "_list", side_effect=PermissionError("locked")):
            r = self.lib.move_marked()
        self.assertEqual((r["moved"], len(r["problems"])), (0, 1))
        self.assertTrue(os.path.exists(os.path.join(self.root, "trip", "soft.jpg")))

    def test_changed_or_occupied_files_are_safe(self):
        soft = os.path.join(self.root, "trip", "soft.jpg")
        self.lib.decide({self.all["soft.jpg"]["id"]: "remove"})
        with open(soft, "ab") as f:
            f.write(b"edited")
        r = self.lib.move_marked()
        self.assertEqual((r["moved"], len(r["problems"])), (0, 1))
        self.assertTrue(os.path.exists(soft))
        self.lib.decide({self.all["sharp.jpg"]["id"]: "remove"})
        self.lib.move_marked()
        src = os.path.join(self.root, "trip", "sharp.jpg")
        with open(src, "w") as f:
            f.write("new file")
        self.assertEqual(len(self.lib.restore()["problems"]), 1)
        with open(src) as f:
            self.assertEqual(f.read(), "new file")

    def test_page_left_on_another_folder_cannot_change_this_one(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.app = App(self.tmp)
        server.app.lib = self.lib
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for key, code in (("other", 409), ("", 409), (self.lib.key, 200)):
                c = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
                c.request("POST", "/api/decide", json.dumps({self.all["soft.jpg"]["id"]: "remove"}),
                          {"X-Photo-Cull": "1", "X-Library": key})
                r = c.getresponse()
                r.read()
                self.assertEqual(r.status, code)
                c.close()
                self.assertEqual(self.lib.summary()["marked"], int(code == 200))
        finally:
            server.shutdown()
            server.server_close()

    def test_another_program_on_the_port(self):
        for address in ("127.0.0.1", "0.0.0.0"):
            with self.subTest(address), socket.socket() as other:
                other.bind((address, 0))
                other.listen()
                threading.Thread(target=self.not_a_website, args=(other,), daemon=True).start()
                port = other.getsockname()[1]
                server, url = find_port(port)
                self.assertIsNone(url)
                self.assertGreater(server.server_address[1], port)
                server.app = App(self.tmp)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:  # a second start finds the copy that is open, even though it moved to another port
                    again, url = find_port(port)
                    self.assertIsNone(again)
                    self.assertEqual(url, f"http://127.0.0.1:{server.server_address[1]}/")
                finally:
                    server.shutdown()
                    server.server_close()

    @staticmethod
    def not_a_website(listener):
        try:
            while True:
                c = listener.accept()[0]
                c.recv(1000)
                c.sendall(b"hello\r\n")
                c.close()
        except OSError:
            pass

    def test_failed_move_keeps_pair_together(self):
        before = tree(self.root)
        self.lib.decide({self.all["p1.jpg"]["id"]: "remove"})
        real = os.rename

        def flaky(a, b):
            if a.endswith(".ARW"):
                raise PermissionError("in use")
            real(a, b)
        os.rename = flaky
        try:
            r = self.lib.move_marked()
        finally:
            os.rename = real
        self.assertEqual((r["moved"], len(r["problems"])), (0, 1))
        self.assertEqual(tree(self.root), before)
        self.assertEqual(self.lib.summary()["moved"], 0)


if __name__ == "__main__":
    unittest.main()
