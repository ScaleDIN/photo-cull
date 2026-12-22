"""Tests for updating the app, with a pretend GitHub"""
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import photo_cull
import update

BASE = os.path.dirname(update.HERE)


def package(version=99, leave_out=(), **extra):
    """A download like GitHub's: this app's own files, with another version number."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(update.NEEDED - set(leave_out)):
            with open(os.path.join(BASE, name), "rb") as f:
                z.writestr("photo-cull-main/" + name, f.read() if name != "app/version.json" else
                           json.dumps(dict(version=version, notes="Better.")))
        for name, text in extra.get("files", {}).items():
            z.writestr("photo-cull-main/" + name, text)
    return out.getvalue()


class Update(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = tmp.name
        for name in update.NEEDED | {"data/choices.sqlite"}:
            path = os.path.join(self.base, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("old")
        self.before = self.files()

    def files(self):
        found = {}
        for folder, _, names in os.walk(self.base):
            for n in names:
                with open(os.path.join(folder, n), "rb") as f:
                    found[os.path.relpath(os.path.join(folder, n), self.base).replace("\\", "/")] = f.read()
        return found

    def install(self, data):
        with mock.patch.object(update, "fetch", return_value=data):
            return update.install(self.base)

    def test_replaces_the_app_and_nothing_else(self):
        extra = {"app/new.py": "x = 1", "data/choices.sqlite": "bad", "python/tools/python.exe": "bad", ".gitignore": "x"}
        self.assertEqual(self.install(package(files=extra)), 99)
        after = self.files()
        self.assertEqual(set(after), set(self.before) | {"app/new.py"})  # no leftovers either
        self.assertEqual(after["data/choices.sqlite"], b"old")
        for name in update.NEEDED:
            self.assertNotEqual(after[name], b"old", name)

    def test_bad_downloads_change_nothing(self):
        good = package()
        flipped, garbled = bytearray(good), bytearray(good)
        flipped[len(good) // 3] ^= 255
        start = good.index(b"app/analyze.py") + 2000  # inside the packed data
        garbled[start:start + 50] = b"\xff" * 50
        for label, data in (("cut off", good[:len(good) // 2]), ("damaged", bytes(flipped)), ("garbled", bytes(garbled)), ("web page", b"<html>Sign in"),
                            ("incomplete", package(leave_out=["app/library.py"])), ("same version", package(update.current())),
                            ("broken code", package(files={"app/more.py": "def ("})),
                            ("outside the folder", package(files={"app/../../evil.py": "x = 1"}))):
            with self.subTest(label):
                with self.assertRaises(OSError):
                    self.install(data)
                self.assertEqual(self.files(), self.before)

    def test_old_version_returns_if_a_file_is_locked(self):
        real, base = os.replace, self.base

        def replace(a, b):
            if b == os.path.join(base, "app", "photo_cull.py") and os.sep + "new" + os.sep in a:
                raise PermissionError("in use")
            real(a, b)
        with mock.patch.object(update.os, "replace", replace), self.assertRaises(OSError):
            self.install(package(files={"app/a_new_file.py": "x = 1"}))
        self.assertEqual(self.files(), self.before)

    def test_when_to_offer(self):
        for version, offered in ((update.current(), False), (update.current() - 1, False), (update.current() + 1, True)):
            with mock.patch.object(update, "fetch", return_value=json.dumps(dict(version=version, notes="n")).encode()):
                self.assertEqual(bool(update.check()), offered)
        with mock.patch.dict(os.environ, PHOTO_CULL_STARTER="1"):
            self.assertTrue(update.possible(self.base))
            os.mkdir(os.path.join(self.base, ".git"))
            self.assertFalse(update.possible(self.base))
        with mock.patch.dict(os.environ, PHOTO_CULL_STARTER=""):
            self.assertFalse(update.possible(tempfile.gettempdir()))

    def test_only_secure_downloads(self):
        with self.assertRaises(OSError):
            update.fetch("http://127.0.0.1:9/", 5, 1000)

    def test_through_the_page(self):
        with tempfile.TemporaryDirectory() as data:
            server = photo_cull.Server(("127.0.0.1", 0), photo_cull.Handler)
            server.app = app = photo_cull.App(data)
            t = threading.Thread(target=server.serve_forever)
            t.start()

            def ask(method, headers=None):
                c = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
                c.request(method, "/api/update", b"{}" if method == "POST" else None, headers or {})
                r = c.getresponse()
                out = r.status, json.loads(r.read())
                c.close()
                return out
            mine = {"X-Photo-Cull": "1"}
            try:
                self.assertEqual(ask("POST", mine)[0], 409)  # not opened with the start file
                with mock.patch.object(update, "possible", return_value=True):
                    with mock.patch.object(update, "fetch", side_effect=OSError("no internet")):
                        self.assertEqual(ask("GET"), (200, dict(version=update.current(), newer=None)))
                        self.assertEqual(ask("POST", mine), (500, dict(error="no internet")))
                    with mock.patch.object(update, "fetch", return_value=b'{"version": 99, "notes": "Better."}'):
                        self.assertEqual(ask("GET")[1]["newer"], dict(version=99, notes="Better."))
                    with mock.patch.object(update, "install", return_value=99) as install:
                        self.assertEqual(ask("POST")[0], 403)  # another website
                        with mock.patch.object(app, "busy", return_value=True):
                            self.assertEqual(ask("POST", mine)[0], 409)
                        install.assert_not_called()
                        self.assertTrue(t.is_alive())
                        self.assertEqual(ask("POST", mine), (200, dict(version=99)))
                t.join(5)
                self.assertFalse(t.is_alive())
                self.assertEqual(app.exit_code, update.RESTART)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
