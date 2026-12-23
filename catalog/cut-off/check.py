"""Plane cut off: does a plane or helicopter run out of the frame? Asks a model in LM Studio on this computer."""
import base64
import json
import re
import urllib.error
import urllib.request

import cv2
import numpy as np

SERVER = "http://127.0.0.1:1234"    # LM Studio's own address on this computer; photos are sent nowhere else
SEEN = 1024         # the model gets a copy this size
STEP = 12           # brightness jump along the photo's edge that could be a plane crossing it
# Used in this order if no model is loaded yet. All three were tested on photos from an airshow.
BEST = ["google/gemma-4-12b-qat", "qwen/qwen3.5-9b", "qwen3.5-9b", "qwen/qwen3.5-4b", "qwen3.5-4b"]
QUESTION = ("Is any aircraft in this photo cut off by the edge of the photo, so that part of it is missing? "
            "Smoke trails and flares that reach the edge do not count. Answer only yes or no.")
# With yes or no here, flares, wingtip trails and clouds were often called planes
CLOSER = ("What touches the {} edge of this picture? Choose one: aircraft, smoke, flare, cloud, plant, other, nothing. "
          "Answer with one word.")
PLANES = ("aircraft", "airplane", "plane", "jet", "helicopter")  # some models don't keep to the list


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


def ask(pixels, question, allowed="yes|no", seconds=9):
    """The first word of the model's answer."""
    s = min(1, SEEN / max(pixels.shape[:2]))
    small = cv2.resize(pixels, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    jpeg = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])[1]
    picture = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    try:
        reply = call("/v1/chat/completions", dict(
            model=MODEL, temperature=0, max_tokens=60, reasoning_effort="none",
            messages=[dict(role="user", content=[dict(type="image_url", image_url=dict(url=picture)),
                                                 dict(type="text", text=question)])]), seconds)
        return re.match(rf"\W*({allowed})\b", reply["choices"][0]["message"]["content"].lower())[1]
    except urllib.error.HTTPError as e:
        raise RuntimeError("LM Studio couldn't use the model: " + e.read(300).decode(errors="replace")) from e
    except TimeoutError as e:
        raise RuntimeError("the model in LM Studio is too slow. Make sure the graphics card is turned on, then close "
                           "LM Studio completely and open it again. If that doesn't help, try a smaller model") from e
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        raise RuntimeError(f"the model in LM Studio gave no usable answer ({type(e).__name__})") from e


def crossings(pixels):
    """(side, place along it) where something crosses the edge of the photo, clearest first."""
    s = min(1, 800 / max(pixels.shape[:2]))
    g = cv2.resize(cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY), None, fx=s, fy=s, interpolation=cv2.INTER_AREA).astype(np.float32)
    found = []
    for side, strip in (("top", g[1:7]), ("bottom", g[-7:-1]), ("left", g[:, 1:7].T), ("right", g[:, -7:-1].T)):
        along = cv2.GaussianBlur(strip.mean(0)[None], (0, 0), 1)[0]
        jump = np.abs(along[8:] - along[:-8])
        if jump.max() >= STEP:
            at = np.nonzero(jump >= max(STEP, jump.max() / 2))[0]
            found.append((float(jump.max()), side, ((at[0] + at[-1]) / 2 + 4) / s))
    return [f[1:] for f in sorted(found, reverse=True)]


def close_up(pixels, side, place):
    """A square that touches that side of the photo, around the place where something crosses it."""
    h, w = pixels.shape[:2]
    n = min(h, w, int(max(h, w) * .35))
    start = int(np.clip(place - n / 2, 0, (w if side in ("top", "bottom") else h) - n))
    return {"top": pixels[:n, start:start + n], "bottom": pixels[h - n:, start:start + n],
            "left": pixels[start:start + n, :n], "right": pixels[start:start + n, w - n:]}[side]


MODEL = choose()
ask(np.zeros((64, 64, 3), np.uint8), QUESTION, seconds=50)    # makes LM Studio load the model now, which can take a while


def check(photo):
    places = crossings(photo.pixels)
    if not places:
        return 100, "Nothing reaches the edge"  # so there is no need to ask the model
    # In the whole photo the model can miss a clipped wing, and in a close-up it can miss what the object is
    if ask(photo.pixels, QUESTION) == "yes" or any(
            ask(close_up(photo.pixels, *p), CLOSER.format(p[0]), "[a-z]+") in PLANES for p in places[:2]):
        return 10, "A plane looks cut off"
    return 90, "No plane looks cut off"
