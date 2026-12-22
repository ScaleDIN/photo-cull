"""Tests for extra checks: running them, broken ones, and installing them from a pretend GitHub"""
import http.client
import http.server
import importlib.util
import json
import os
import shutil
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

import photo_cull
import plugins
import update
from library import Library
from plugins import Failed, Plugin, Plugins, Runner

CATALOG = os.path.join(os.path.dirname(update.HERE), "catalog")
spec = importlib.util.spec_from_file_location("make_index", os.path.join(CATALOG, "make_index.py"))
make_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_index)

BRIGHT = "def check(photo):\n    return photo.pixels.mean() / 2.55, photo.name\n"


def github(url, seconds, most):
    path = os.path.join(CATALOG, *url.removeprefix(plugins.CATALOG).split("/"))
    with open(path, "rb") as f:
        return f.read()


class Extra(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Windows can hold a log a moment longer
        self.addCleanup(tmp.cleanup)
        self.root, self.data = os.path.join(tmp.name, "photos"), os.path.join(tmp.name, "data")
        self.folder = os.path.join(tmp.name, "plugins")
        for d in (self.root, self.data):
            os.mkdir(d)
        self.plugins = Plugins(self.folder, self.data)

    def add(self, folder="demo", code=BRIGHT, **changes):
        key, folder = folder, os.path.join(self.folder, folder)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "plugin.json"), "w") as f:
            json.dump({**dict(key=key, title=key.title(), version="1.0", api=1, limit=50), **changes}, f)
        with open(os.path.join(folder, "check.py"), "w") as f:
            f.write(code)
        return Plugin(folder)

    def photo(self, name, level):
        img = np.random.default_rng(level).integers(level - 20, level + 20, (300, 400, 3), np.uint8)
        cv2.imwrite(os.path.join(self.root, name), img)

    def scan(self):
        lib = Library(self.root, self.data, self.plugins)
        self.addCleanup(lib.db.close)
        lib.scan()
        self.assertEqual(lib.status["message"], "Finished.")
        return lib

    def ask(self, code, times=1):
        r = Runner(self.add(code=code), os.path.join(self.data, "log.txt"))
        self.addCleanup(r.close)
        out = []
        for _ in range(times):
            try:
                out.append(r.check(np.full((20, 30, 3), 100, np.uint8), dict(name="a.jpg", width=30, height=20, taken=None)))
            except Failed as e:
                out.append(str(e))
        return out, r

    def test_answers(self):
        self.assertEqual(self.ask("def check(p):\n    print('hello')\n    return p.width + p.pixels.shape[0], 'ok'", 2)[0], [(50, "ok")] * 2)
        self.assertEqual(self.ask("def check(p):\n    return 900, 'high'")[0], [(100, "high")])
        self.assertEqual(self.ask("def check(p):\n    return None")[0], [(None, "")])

    def test_broken_plugins_are_stopped(self):
        with mock.patch.dict(os.environ, PHOTO_CULL_CHECK_SECONDS="0.5"):
            for label, code in (("error", "def check(p):\n    1/0"), ("nonsense", "def check(p):\n    return 'good'"),
                                ("not a number", "def check(p):\n    return float('nan'), ''"), ("no check", "x = 1"),
                                ("bad code", "def ("), ("quits", "import os\ndef check(p):\n    os._exit(3)"),
                                ("hangs", "def check(p):\n    while True: pass")):
                with self.subTest(label):
                    out, r = self.ask(code, 4)
                    self.assertTrue(all(isinstance(o, str) for o in out), out)
                    self.assertTrue(r.trouble)
                    self.assertIsNone(r.proc)

    def test_one_crash_does_not_stop_the_rest(self):
        flag = os.path.join(self.data, "crashed").replace("\\", "/")
        out, r = self.ask(f"import os\ndef check(p):\n    if not os.path.exists('{flag}'):\n        open('{flag}', 'w').close()\n"
                          "        os._exit(1)\n    return 1, 'ok'", 3)
        self.assertEqual(out[1:], [(1, "ok")] * 2)
        self.assertIsNone(r.trouble)

    def test_soft_planes(self):
        spec = importlib.util.spec_from_file_location("soft_planes", os.path.join(CATALOG, "soft-planes", "check.py"))
        soft = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(soft)

        def score(img):
            out = soft.check(SimpleNamespace(pixels=cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)))
            return out and out[0]
        sky = np.full((1600, 2400), 170, np.uint8)
        plane = sky.copy()
        for shape in ([(700, 800), (1500, 740), (1700, 800), (1500, 860)], [(1100, 780), (900, 400), (1000, 400), (1300, 780)],
                      [(1100, 820), (900, 1200), (1000, 1200), (1300, 820)]):
            cv2.fillPoly(plane, [np.array(shape)], 50, cv2.LINE_AA)
        smoke = plane.copy()
        cv2.circle(smoke, (400, 1200), 200, 250, -1)
        smoke[900:1600, :800] = cv2.GaussianBlur(smoke, (0, 0), 12)[900:1600, :800]
        self.assertGreater(score(plane), 60)
        self.assertGreater(score(smoke), 60)
        self.assertLess(score(cv2.GaussianBlur(plane, (0, 0), 2.5)), 40)
        self.assertIsNone(score(sky))
        self.assertIsNone(score(np.random.default_rng(1).integers(0, 255, (100, 150), np.uint8).repeat(16, 0).repeat(16, 1)))

    def lm_studio(self, key):
        """A pretend LM Studio, and a plugin's code changed to ask it. It says yes unless answers holds something else."""
        asked, models, answers = [], [], []

        class LMStudio(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, d):
                body = json.dumps(d).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(dict(data=models))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                asked.append(body["model"])
                self.reply(dict(choices=[dict(message=dict(content=answers.pop(0) if answers else "Yes."))]))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LMStudio)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with open(os.path.join(CATALOG, key, "check.py"), encoding="utf-8") as f:
            code = f.read()
        self.assertIn('"http://127.0.0.1:1234"', code)
        return code.replace(":1234", f":{server.server_address[1]}"), server, asked, models, answers

    def test_cut_off(self):
        code, server, asked, models, answers = self.lm_studio("cut-off")
        sky = np.full((600, 900, 3), 170, np.uint8)
        inside, across = sky.copy(), sky.copy()
        inside[250:300, 300:600] = across[250:300, 600:] = 40

        def run():
            runner = Runner(self.add("cut-off", code), os.path.join(self.data, "log.txt"))
            self.addCleanup(runner.close)
            out = []
            for img in (inside, across):
                try:
                    out.append(runner.check(img, dict(name="a.jpg", width=900, height=600, taken=None))[0])
                except Failed as e:
                    out.append(str(e))
            return out
        self.assertIn("no model that can look at pictures", run()[0])
        models += [dict(id="text", type="llm", state="loaded"), dict(id="other", type="vlm", state="not-loaded")]
        self.assertIn("no model is loaded", run()[0])
        models.append(dict(id="eyes", type="vlm", state="loaded"))
        self.assertEqual(run(), [100, 10])
        self.assertEqual(asked, ["eyes"] * 2)  # once to load the model, once for the photo with something at its edge
        for close_up, score in (("Aircraft.", 10), ("Airplane", 10), ("Flares", 90)):  # the whole photo looks fine, so it looks closer
            answers[:] = ["No", "No", close_up, close_up]
            self.assertEqual(run(), [100, score])
        answers[:] = ["No", "Not sure"]
        self.assertIn("no usable answer", run()[1])
        server.shutdown()
        server.server_close()
        self.assertIn("LM Studio isn't answering", run()[0])

    def test_screenshots(self):
        code, server, asked, models, answers = self.lm_studio("screenshots")
        models.append(dict(id="eyes", type="vlm", state="loaded"))
        answers[:] = ["Photo", "Screenshot.", "A document", "Receipt", "photo", "No idea"]  # the first is for loading the model
        runner = Runner(self.add("screenshots", code), os.path.join(self.data, "log.txt"))
        self.addCleanup(runner.close)

        def check():
            return runner.check(np.zeros((60, 90, 3), np.uint8), dict(name="a.jpg", width=90, height=60, taken=None))
        self.assertEqual([check()[0] for _ in range(4)], [10, 20, 20, 90])
        self.assertRaisesRegex(Failed, "no usable answer", check)

    def test_unusable_folders(self):
        self.assertIsNone(self.add().problem)
        self.assertIn("another version", self.add(api=2).problem)
        self.assertIn("named", self.add("other", key="demo").problem)
        os.mkdir(os.path.join(self.folder, "empty"))
        self.assertIn("plugin.json", Plugin(os.path.join(self.folder, "empty")).problem)
        with self.assertRaises(ValueError):
            self.plugins.switch("empty", True)

    def test_scan(self):
        for n, level in (("dark.jpg", 40), ("mid.jpg", 120), ("light.jpg", 220)):
            self.photo(n, level)
        p = self.add()
        lib = self.scan()  # not turned on yet
        self.assertEqual(lib.check_counts(p), dict(checked=0, unsure=0, left=3))
        ids = {s["name"]: s["id"] for s in lib.blurry(101, 0, False, True) + lib.blurry(101, 0, False)}
        lib.decide({ids["dark.jpg"]: "keep"})
        self.plugins.switch("demo", True)
        with mock.patch("analyze.analyze", side_effect=AssertionError("checked again")):
            lib = self.scan()  # only the new check runs
        self.assertEqual(lib.status["total"], 3)
        self.assertEqual(lib.check_counts(p), dict(checked=3, unsure=0, left=0))
        low = lib.low(p, 50, 0, False)
        self.assertEqual([(s["name"], s["decision"], s["notes"]) for s in low],
                         [("dark.jpg", "keep", ["Demo: dark.jpg"]), ("mid.jpg", None, ["Demo: mid.jpg"])])
        self.assertEqual([s["name"] for s in lib.low(p, 50, 0, True)], ["mid.jpg"])
        self.assertEqual(sum(lib.histogram(p)), 3)
        self.assertEqual(self.scan().status["total"], 0)
        self.photo("mid.jpg", 200)  # edited since
        os.utime(os.path.join(self.root, "mid.jpg"), (1, 1))
        lib = self.scan()
        self.assertEqual(lib.status["total"], 1)
        self.assertEqual([s["name"] for s in lib.low(p, 50, 0, False)], ["dark.jpg"])
        p = self.add(version="1.1")  # a new version looks again
        self.assertEqual(self.scan().status["total"], 3)
        self.plugins.switch("demo", False)
        self.assertEqual(lib.low(p, 50, 0, False)[0]["notes"], [])

    def test_scan_survives_a_broken_plugin(self):
        for n in range(6):
            self.photo(f"{n}.jpg", 60 + n * 20)
        self.add(code="def check(p):\n    raise RuntimeError('oops')")
        good = self.add("good")
        self.plugins.switch("demo", True)
        self.plugins.switch("good", True)
        lib = self.scan()
        self.assertEqual((lib.summary()["photos"], lib.summary()["failed"]), (6, 0))
        self.assertEqual(lib.check_counts(good)["checked"], 6)
        self.assertIn("oops", self.plugins.trouble["demo"])
        self.add(version="1.0")  # repaired: tried again without changing the version
        lib = self.scan()
        self.assertEqual((lib.status["total"], self.plugins.trouble), (6, {}))

    def test_list_matches_the_plugins(self):
        with open(os.path.join(CATALOG, "index.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), make_index.index(), "run: python catalog/make_index.py")

    def test_install_update_remove(self):
        with mock.patch.object(update, "fetch", github):
            self.assertIn("overexposed", [d["key"] for d in self.plugins.available()])
            self.plugins.install("overexposed")
            self.assertEqual([p.key for p in self.plugins.on()], ["overexposed"])
            self.assertNotIn("overexposed", [d["key"] for d in self.plugins.available()])
            manifest = os.path.join(self.folder, "overexposed", "plugin.json")
            with open(manifest) as f:
                old = f.read().replace('"1.0.0"', '"0.9"')
            with open(manifest, "w") as f:
                f.write(old)
            self.assertEqual([d["update"] for d in self.plugins.available() if d["key"] == "overexposed"], [True])

            def damaged(url, *a):
                return github(url, *a) + (b"#" if url.endswith(".py") else b"")
            with mock.patch.object(update, "fetch", damaged), self.assertRaises(OSError):
                self.plugins.install("overexposed")
            with open(manifest) as f:
                self.assertEqual(f.read(), old)  # the old one still works
            self.plugins.install("overexposed")
            self.assertEqual(os.listdir(self.folder), ["overexposed"])
            self.plugins.remove("overexposed")
            self.assertEqual((os.listdir(self.folder), self.plugins.on()), ([], []))
            self.add("overexposed")  # someone's own work is never replaced or deleted
            self.assertNotIn("overexposed", [d["key"] for d in self.plugins.available()])
            for act in (self.plugins.install, self.plugins.remove):
                with self.assertRaises(OSError):
                    act("overexposed")
            self.assertTrue(os.path.exists(os.path.join(self.folder, "overexposed", "check.py")))

    def test_bad_lists(self):
        def entry(**changes):
            return {**dict(key="x", title="X", version="1", api=1, files={"plugin.json": "0", "check.py": "0"}), **changes}
        bad = [entry(key="../x"), entry(api=2), entry(files={"check.py": "0"}),
               entry(files={"plugin.json": "0", "check.py": "0", "../evil.py": "0"}),
               entry(files={"plugin.json": "0", "check.py": "0", "C:/evil.py": "0"})]
        with mock.patch.object(update, "fetch", return_value=json.dumps(dict(plugins=bad)).encode()):
            self.assertEqual(self.plugins.available(), [])
        with mock.patch.object(update, "fetch", return_value=b"<html>"), self.assertRaises(OSError):
            self.plugins.available()

    def test_overexposed(self):
        folder = os.path.join(self.folder, "overexposed")
        shutil.copytree(os.path.join(CATALOG, "overexposed"), folder)
        r = Runner(Plugin(folder), os.path.join(self.data, "log.txt"))
        self.addCleanup(r.close)
        img = np.full((200, 300, 3), 128, np.uint8)
        info = dict(name="a", width=300, height=200, taken=None)
        self.assertEqual(r.check(img, info)[0], 100)
        img[:60, :, 2] = 255
        self.assertEqual(r.check(img, info)[0], 100)  # bright red still has colour in it
        img[:60] = 255
        score, note = r.check(img, info)
        self.assertLess(score, 1)
        self.assertEqual(note, "30% of the photo is pure white")

    def test_through_the_page(self):
        self.photo("dark.jpg", 40)
        server = photo_cull.Server(("127.0.0.1", 0), photo_cull.Handler)
        server.app = app = photo_cull.App(self.data)
        app.plugins = self.plugins
        threading.Thread(target=server.serve_forever).start()

        def ask(method, path, body=None, mine="1"):
            c = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
            c.request(method, path, json.dumps(body) if body else None, {"X-Photo-Cull": mine})
            r = c.getresponse()
            out = r.status, json.loads(r.read())
            c.close()
            return out
        try:
            with mock.patch.object(update, "fetch", github):
                self.assertIn("overexposed", [d["key"] for d in ask("GET", "/api/catalog")[1]])
                want = dict(key="overexposed", do="install")
                self.assertEqual(ask("POST", "/api/plugins", want, mine="")[0], 403)
                with mock.patch.object(app, "busy", return_value=True):
                    self.assertEqual(ask("POST", "/api/plugins", want)[0], 409)
                self.assertEqual(ask("POST", "/api/plugins", want), (200, {}))
            self.assertEqual(ask("POST", "/api/scan", dict(root=self.root))[0], 200)
            app.worker.join(30)
            p = ask("GET", "/api/plugins")[1]["plugins"][0]
            self.assertEqual((p["on"], p["checked"], p["left"], p["trouble"]), (True, 1, 0, None))
            self.assertEqual(len(ask("GET", "/api/low?plugin=overexposed&limit=101")[1]), 1)
            self.assertEqual(ask("GET", "/api/low?plugin=nothing&limit=101")[0], 409)
            self.assertEqual(ask("POST", "/api/plugins", dict(key="overexposed", do="remove")), (200, {}))
        finally:
            server.shutdown()
            server.server_close()
            if app.lib:
                app.lib.db.close()


if __name__ == "__main__":
    unittest.main()
