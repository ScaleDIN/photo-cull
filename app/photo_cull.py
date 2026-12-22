"""Photo Cull: review blurry and duplicate photos in the browser. Runs only on this computer."""
import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import cv2

import analyze as A
import update
from library import Library
from plugins import Plugins

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)  # saved choices and summaries go next to the start file
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")
PICKER = """
Add-Type -AssemblyName System.Windows.Forms
$top = New-Object Windows.Forms.Form -Property @{TopMost = $true}
$d = New-Object Windows.Forms.FolderBrowserDialog
$d.Description = 'Choose the folder with your photos'
$d.ShowNewFolderButton = $false
$d.SelectedPath = $env:PHOTO_CULL_START
if ($d.ShowDialog($top) -eq 'OK') {
  [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
  [Console]::Write($d.SelectedPath)
}
"""
PORT = 43117  # an unusual number, so other programs are unlikely to want it


def pick_folder(start):
    """Show the Windows folder window. Returns "" if the person cancels."""
    r = subprocess.run([POWERSHELL, "-NoProfile", "-STA", "-Command", PICKER], capture_output=True,
                       env={**os.environ, "PHOTO_CULL_START": start}, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode or r.stderr.strip():
        raise OSError("the folder window could not be opened. Type the folder's location instead")
    return r.stdout.decode("utf-8").strip()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        # Windows can let two programs share one port, so first make sure nobody has it on any address
        for s in (socket.socket(), self.socket):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            if s is not self.socket:
                with s:
                    s.bind(("", self.server_address[1]))
        super().server_bind()


def already_running(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return b"<title>Photo Cull</title>" in r.read(2000)
    except (OSError, HTTPException):
        return False


def find_port(first, count=10):
    """Return (server, None) on the first free port, or (None, address) if Photo Cull is already open."""
    server = None
    for port in range(first, first + count):
        try:
            s = Server(("127.0.0.1", port), Handler)
        except OSError:  # taken, perhaps by an earlier start of this app
            url = f"http://127.0.0.1:{port}/"
            if already_running(url):
                if server:
                    server.server_close()
                return None, url
            continue
        if server:
            s.server_close()
        else:
            server = s
    return server, None


class App:
    def __init__(self, data):
        self.data, self.lib, self.worker = data, None, None
        self.lock, self.picking, self.updating = threading.Lock(), threading.Lock(), threading.Lock()
        self.plugins = Plugins(os.path.join(BASE, "plugins"), data)
        self.version, self.newer, self.exit_code = update.current(), None, 0

    def busy(self):
        return bool(self.worker and self.worker.is_alive())

    def look_for_update(self):
        if update.possible(BASE) and not self.newer:
            try:
                self.newer = update.check()
            except (OSError, ValueError, KeyError, TypeError):
                pass  # no internet, or GitHub is unavailable: try again next time
        return dict(version=self.version, newer=self.newer)

    def scan(self, root, exclude):
        with self.lock:
            if self.busy():
                return "A scan is already running."
            root = root.strip().strip('"')
            if not os.path.isabs(root) or not os.path.isdir(root):
                return "That folder can't be opened. Check that the drive is connected, then choose the folder again."
            if not self.lib or self.lib.root != os.path.abspath(root):
                self.lib = Library(root, self.data, self.plugins)
            self.worker = threading.Thread(target=self.lib.scan, args=(exclude.split(","),), daemon=True)
            self.worker.start()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json", code=200, cache=False):
        if kind == "application/json":
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=3600" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def handle_safely(self, fn):
        # Only this computer's own page may talk to the app, not other websites open in the browser.
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send(dict(error="forbidden"), code=403)
        try:
            fn()
        except (ConnectionError, TimeoutError):
            pass
        except Exception as e:
            # Messages written for people are plain OSErrors; anything else also names the kind of error
            plain = type(e) is OSError and e.errno is None
            self.send(dict(error=str(e) if plain else f"{type(e).__name__}: {e}"), code=500)

    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        self.handle_safely(self.post)

    def get(self):
        url = urlsplit(self.path)
        q, lib = dict(parse_qsl(url.query)), self.server.app.lib
        p, offset, hide = url.path, int(q.get("offset", 0)), q.get("hide") == "1"
        if p == "/":
            with open(os.path.join(HERE, "page.html"), "rb") as f:
                return self.send(f.read(), "text/html; charset=utf-8")
        if p == "/api/summary":
            return self.send(lib.summary() if lib else dict(root=None))
        if p == "/api/plugins":
            plugins = self.server.app.plugins
            on = {x.key for x in plugins.on()}
            return self.send(dict(folder=plugins.folder, plugins=[
                dict(key=x.key, title=x.title, about=x.about, version=x.version, limit=x.limit, on=x.key in on,
                     ours=x.ours, problem=x.problem, trouble=plugins.trouble.get(x.key),
                     **(lib.check_counts(x) if lib and x.key in on else {})) for x in plugins.all()]))
        if p == "/api/catalog":
            return self.send(self.server.app.plugins.available())
        if p == "/api/update":
            return self.send(self.server.app.look_for_update())
        if not lib:
            return self.send(dict(error="Scan a folder first."), code=409)
        plugin = None
        if "plugin" in q:
            plugin = next((x for x in self.server.app.plugins.on() if x.key == q["plugin"]), None)
            if not plugin:
                return self.send(dict(error="This check isn't on."), code=409)
        if p == "/api/low" and plugin:
            return self.send(lib.low(plugin, float(q["limit"]), offset, hide))
        if p == "/api/blurry":
            return self.send(lib.blurry(float(q["limit"]), offset, hide, q.get("unsure") == "1"))
        if p == "/api/histogram":
            return self.send(lib.histogram(plugin))
        if p == "/api/duplicates":
            return self.send(lib.duplicates(offset, hide))
        if p == "/api/marked":
            return self.send(lib.marked(offset))
        if p == "/api/failed":
            return self.send(lib.failed())
        if p == "/thumb":
            data = lib.thumb(int(q["id"]))
            return self.send(data or b"", "image/jpeg", 200 if data else 404, cache=True)
        if p == "/full":
            path, raw = lib.path_of(int(q["id"])), lib.developed_raw(int(q["id"]))
            if not raw and os.path.splitext(path)[1].lower() in A.JPEG:
                with open(path, "rb") as f:
                    return self.send(f.read(), "image/jpeg", cache=True)
            img = A.develop(raw) if raw else None
            if img is None:
                img = A.load(path)[0]
            return self.send(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes(),
                             "image/jpeg", cache=True)
        self.send(dict(error="not found"), code=404)

    def post(self):
        app, lib = self.server.app, self.server.app.lib
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.headers.get("X-Photo-Cull") != "1":  # other sites can't send this header
            return self.send(dict(error="forbidden"), code=403)
        data = json.loads(body or b"{}")
        if self.path == "/api/scan":
            err = app.scan(data["root"], data.get("exclude", ""))
            return self.send(dict(error=err) if err else {}, code=400 if err else 200)
        if self.path == "/api/pick":
            if not app.picking.acquire(blocking=False):
                return self.send(dict(error="The folder window is already open. It may be behind this one."), code=409)
            try:
                return self.send(dict(root=pick_folder(data.get("start", ""))))
            finally:
                app.picking.release()
        if self.path == "/api/plugins":
            act = data["do"]
            if act in ("on", "off"):
                app.plugins.switch(data["key"], act == "on")
                return self.send({})
            with app.lock:
                if app.busy():
                    return self.send(dict(error="Wait until your photos are checked, or press Stop first."), code=409)
                {"install": app.plugins.install, "remove": app.plugins.remove}[act](data["key"])
            return self.send({})
        if self.path == "/api/update":
            return self.update(app)
        if not lib:
            return self.send(dict(error="Scan a folder first."), code=409)
        if self.path != "/api/stop" and self.headers.get("X-Library") != lib.key:
            # Photo numbers repeat between folders, so a page left open on another folder must not act on this one
            return self.send(dict(error="A different folder is open now. Reload the page."), code=409)
        if self.path == "/api/stop":
            lib.stop.set()
            return self.send({})
        if self.path == "/api/decide":
            lib.decide(data)
            return self.send({})
        if self.path == "/api/save-summary":
            return self.send(lib.save_summary(os.path.join(BASE, "review")))
        if self.path in ("/api/move", "/api/restore"):
            with app.lock:
                if app.busy():
                    return self.send(dict(error="Wait for the scan to finish or stop it first."), code=409)
                return self.send(lib.move_marked() if self.path == "/api/move" else lib.restore())
        self.send(dict(error="not found"), code=404)

    def update(self, app):
        if not update.possible(BASE):
            return self.send(dict(error="This copy can't update itself. Download the new version instead."), code=409)
        if not app.updating.acquire(blocking=False):
            return self.send(dict(error="The update is already running."), code=409)
        try:
            with app.lock:  # no check or move can start while files are replaced
                if app.busy():
                    return self.send(dict(error="Wait until your photos are checked, or press Stop first."), code=409)
                try:
                    version = update.install(BASE)
                except OSError as e:
                    return self.send(dict(error=str(e)), code=500)
                app.exit_code = update.RESTART
                self.close_connection = True
                try:
                    self.send(dict(version=version))
                finally:
                    self.server.shutdown()
        finally:
            app.updating.release()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=PORT, help="first port to try; the next free one is used if it is taken")
    ap.add_argument("--data", default=os.path.join(BASE, "data"),
                    help="where scan results, thumbnails and decisions are kept")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    server, url = find_port(a.port)
    if url:
        print("Photo Cull is already open. Showing it in your browser.")
        if not a.no_browser:
            webbrowser.open(url)
        return
    if not server:
        sys.exit("Other programs are using every address Photo Cull tried. Restart the computer and try again.")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    server.app = App(a.data)
    print(f"Photo Cull is running.\n\nKeep this window open while you use it. To stop, close this window."
          f"\nIf your browser didn't open, go to {url}", flush=True)
    # After an update, the page that is already open reloads itself, unless the address had to change
    reloads = os.environ.get("PHOTO_CULL_UPDATED") == "1" and server.server_address[1] == a.port
    if not a.no_browser and not reloads:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    if server.app.exit_code:
        print("\nUpdated. Starting the new version...\n", flush=True)
    sys.exit(server.app.exit_code)


if __name__ == "__main__":
    main()
