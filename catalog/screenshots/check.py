"""Screenshots and documents: is this a picture of a screen or of paper, not a photo? Asks a model in LM Studio on this computer."""
import base64
import json
import re
import urllib.error
import urllib.request

import cv2
import numpy as np

SERVER = "http://127.0.0.1:1234"    # LM Studio's own address on this computer; photos are sent nowhere else
SEEN = 1024         # the model gets a copy this size
# Used in this order if no model is loaded yet. All three were tested
BEST = ["google/gemma-4-12b-qat", "qwen/qwen3.5-9b", "qwen3.5-9b", "qwen/qwen3.5-4b", "qwen3.5-4b"]
QUESTION = ("What is this picture: an ordinary photo of a real scene, a screenshot of a computer or phone, "
            "or a document or receipt? Answer only: photo, screenshot or document.")


def call(path, body=None, seconds=25):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(SERVER + path, data, {"Content-Type": "application/json"})
    # No proxy: this address is always this computer
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=seconds) as r:
        return json.load(r)


def choose():
    """The loaded model that can look at pictures, or else the best one that is downloaded."""
    try:
        models = [m for m in call("/api/v0/models", seconds=5)["data"] if m.get("type") == "vlm"]
    except (OSError, ValueError, KeyError) as e:
        raise RuntimeError("LM Studio isn't answering. Open it, turn on its local server, then check again") from e
    if not models:
        raise RuntimeError("LM Studio has no model that can look at pictures. Download one, then check again")
    loaded = [m["id"] for m in models if m.get("state") == "loaded"]
    known = [b for b in BEST if any(m["id"] == b for m in models)]
    if not loaded and not known:
        raise RuntimeError("no model is loaded in LM Studio. Load one that can look at pictures, then check again")
    return (loaded or known)[0]


def ask(pixels, seconds=9):
    """Which of the kinds the model says it is."""
    s = min(1, SEEN / max(pixels.shape[:2]))
    small = cv2.resize(pixels, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    jpeg = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])[1]
    picture = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    try:
        reply = call("/v1/chat/completions", dict(
            model=MODEL, temperature=0, max_tokens=60, reasoning_effort="none",
            messages=[dict(role="user", content=[dict(type="image_url", image_url=dict(url=picture)),
                                                 dict(type="text", text=QUESTION)])]), seconds)
        return re.search("screenshot|document|receipt|photo", reply["choices"][0]["message"]["content"].lower())[0]
    except urllib.error.HTTPError as e:
        raise RuntimeError("LM Studio couldn't use the model: " + e.read(300).decode(errors="replace")) from e
    except TimeoutError as e:
        raise RuntimeError("the model in LM Studio is too slow. Make sure the graphics card is turned on, then close "
                           "LM Studio completely and open it again. If that doesn't help, try a smaller model") from e
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise RuntimeError(f"the model in LM Studio gave no usable answer ({type(e).__name__})") from e


MODEL = choose()
ask(np.zeros((64, 64, 3), np.uint8), seconds=50)    # makes LM Studio load the model now, which can take a while


def check(photo):
    kind = ask(photo.pixels)
    if kind == "screenshot":
        return 10, "Looks like a screenshot, or a photo of a screen"
    if kind in ("document", "receipt"):
        return 20, "Looks like a document or receipt"
    return 90, "Looks like a photo"
