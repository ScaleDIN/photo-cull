"""Runs one plugin in a program of its own, so that a crash or a hang can't stop Photo Cull.

Photos come in on stdin (a line of JSON, then the pixels). Each answer goes out as a line of JSON.
"""
import faulthandler
import importlib.util
import json
import os
import sys
import traceback
from types import SimpleNamespace

import numpy as np

LOAD_SECONDS, CHECK_SECONDS = 60, float(os.environ.get("PHOTO_CULL_CHECK_SECONDS", 30))


def answer(check, photo):
    result = check(photo)
    if result is None:
        return dict(score=None, note="")
    score, note = result
    score = float(score)
    if not np.isfinite(score):
        raise ValueError("the score is not a number")
    return dict(score=min(100.0, max(0.0, score)), note=str(note)[:200])


def main(file):
    replies = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # anything the plugin prints goes to its log, not into the answers
    sys.stdout = sys.stderr

    def reply(d):
        replies.write(json.dumps(d).encode() + b"\n")
        replies.flush()
    photos = sys.stdin.buffer
    sys.path = [p for p in sys.path if p != os.path.dirname(os.path.abspath(__file__))] + [os.path.dirname(file)]
    faulthandler.dump_traceback_later(LOAD_SECONDS, exit=True)  # ends this program if the plugin hangs
    try:
        spec = importlib.util.spec_from_file_location("photo_cull_plugin", file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        check = module.check
    except Exception as e:
        traceback.print_exc()
        return reply(dict(error=f"{type(e).__name__}: {e}"))
    faulthandler.cancel_dump_traceback_later()
    reply(dict(ready=True))
    while line := photos.readline():
        info = json.loads(line)
        h, w = info.pop("shape")
        pixels = np.frombuffer(photos.read(h * w * 3), np.uint8).reshape(h, w, 3).copy()
        faulthandler.dump_traceback_later(CHECK_SECONDS, exit=True)
        try:
            out = answer(check, SimpleNamespace(pixels=pixels, **info))
        except Exception as e:
            print(info["name"], file=sys.stderr)
            traceback.print_exc()
            out = dict(error=f"{type(e).__name__}: {e}")
        faulthandler.cancel_dump_traceback_later()
        reply(out)


if __name__ == "__main__":
    main(sys.argv[1])
