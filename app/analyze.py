"""Image analysis: decoding, focus score, perceptual hashes, duplicate grouping."""
import bisect
import functools
import hashlib
import io
import os
from datetime import datetime

import cv2
import exifread
import numpy as np
import pillow_heif
import rawpy
from PIL import Image, ImageDraw, ImageFont, ImageOps

pillow_heif.register_heif_opener()
cv2.setNumThreads(1)  # parallelism comes from the scanner's worker threads
Image.MAX_IMAGE_PIXELS = 400_000_000

RAW = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".dng", ".iiq", ".orf", ".rw2", ".pef", ".srw"}
JPEG = {".jpg", ".jpeg"}
HEIF = {".heic", ".heif"}
OTHER = {".png", ".tif", ".tiff", ".webp", ".bmp"}
IMAGES = RAW | JPEG | HEIF | OTHER

WORK = 1600  # every photo is scored at this long edge, so scores are comparable


# ---------- decoding ----------

def _flip(img, flip):
    code = {3: cv2.ROTATE_180, 5: cv2.ROTATE_90_COUNTERCLOCKWISE, 6: cv2.ROTATE_90_CLOCKWISE}.get(flip)
    return img if code is None else cv2.rotate(img, code)


def _pil_bgr(im):
    im = ImageOps.exif_transpose(im).convert("RGB")
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def load(path):
    """Return (BGR pixels, (sensor width, height), content hash, capture time)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in RAW:
        with rawpy.imread(path) as raw:
            dims, flip = (raw.sizes.width, raw.sizes.height), raw.sizes.flip
            img = None
            try:
                th = raw.extract_thumb()
                if th.format == rawpy.ThumbFormat.JPEG:
                    img = cv2.imdecode(np.frombuffer(th.data, np.uint8),
                                       cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
                    if img is not None:
                        img = _flip(img, flip)
            except rawpy.LibRawError:
                pass
            if img is None or max(img.shape[:2]) < 1000:  # no usable embedded preview
                img = cv2.cvtColor(raw.postprocess(half_size=True, use_camera_wb=True), cv2.COLOR_RGB2BGR)
        with open(path, "rb") as f:
            taken = taken_at(f)
        return img, dims, _sampled_hash(path), taken
    with open(path, "rb") as f:
        data = f.read()
    digest = hashlib.blake2b(data, digest_size=16).hexdigest()
    img = None
    if ext in JPEG:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        with Image.open(io.BytesIO(data)) as im:
            img = _pil_bgr(im)
    return img, (img.shape[1], img.shape[0]), digest, taken_at(io.BytesIO(data))


MAX_PUSH = 256  # 8 stops; past that there is mostly noise


def develop(path):
    """Brightened half-size image from the RAW data, or None if there is too little light in it."""
    with rawpy.imread(path) as raw:
        lin = raw.postprocess(half_size=True, use_camera_wb=True, no_auto_bright=True, gamma=(1, 1), output_bps=16)
    white = float(np.percentile(lin[::8, ::8, 1], 99)) / 65535
    if white * MAX_PUSH < .6:
        return None
    levels = np.arange(65536, dtype=np.float32) / 65535 * max(1.0, .6 / white)
    curve = (np.minimum(levels, 1) ** (1 / 2.2) * 255).astype(np.uint8)
    return cv2.cvtColor(curve[lin], cv2.COLOR_RGB2BGR)


def noisy(gray):
    """Whether grain is strong enough, even in the smoothest areas, to pass for sharp edges."""
    return grain(fit(gray, WORK), 20) > 4


def grain(gray, share):
    """Strength of the finest detail in the area that is smoother than all but this percentage of the areas."""
    g = cv2.GaussianBlur(gray, (0, 0), 0.7).astype(np.float32)
    rough = (g - cv2.GaussianBlur(g, (0, 0), 2)) ** 2
    return float(np.percentile(np.sqrt(cv2.blur(rough, (32, 32))[16::32, 16::32]), share))


def _sampled_hash(path, block=1 << 17):
    """RAW files are huge: hash the size plus five blocks instead of every byte."""
    size = os.path.getsize(path)
    h = hashlib.blake2b(str(size).encode(), digest_size=16)
    with open(path, "rb") as f:
        for i in range(5):
            f.seek(max(0, (size - block) * i // 4))
            h.update(f.read(block))
    return "s" + h.hexdigest()


def taken_at(f):
    """EXIF capture time as epoch seconds (camera local time), or None."""
    try:
        tags = exifread.process_file(f, details=False)
        t = str(tags.get("EXIF DateTimeOriginal") or "")[:19]
        return (datetime.strptime(t, "%Y:%m:%d %H:%M:%S") - datetime(1970, 1, 1)).total_seconds()
    except Exception:
        return None


def fit(img, edge):
    s = edge / max(img.shape[:2])
    if s >= 1:
        return img
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


# ---------- focus ----------

CLEAR = 30            # light/dark difference that an edge needs, in pixel values
FAINT = (20, 15, 12)  # tried in turn if a photo has too few clear edges, as in fog


def _tile_scores(gray, rows, cols, least=CLEAR):
    """Edge steepness per tile, 0-100, or -1 where a tile has no usable edges.

    At each edge, slope divided by the local light/dark difference is about 1/(edge width).
    That makes it independent of contrast. Edges are split into four directions and
    the softest direction counts, because motion blur leaves edges parallel to it sharp.
    """
    g = cv2.GaussianBlur(gray, (0, 0), 0.7).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, scale=1 / 8)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, scale=1 / 8)
    mag = cv2.magnitude(gx, gy)
    k = np.ones((9, 9), np.uint8)
    span = cv2.dilate(g, k) - cv2.erode(g, k)
    # The steepest slope in a 9x9 window is at least span / diagonal (0.088). Anything lower
    # is smooth surface next to an edge, not an edge itself.
    ridge = (span > least) & (mag > 0.08 * span) & (mag >= cv2.dilate(mag, np.ones((3, 3), np.uint8)))
    y, x = np.nonzero(ridge)
    out = np.full(rows * cols, -1.0)
    if len(y) == 0:
        return out
    ratio = mag[y, x] / span[y, x] * 200
    ang = np.degrees(np.arctan2(gy[y, x], gx[y, x])) % 180
    direction = (((ang + 22.5) // 45) % 4).astype(int)
    h, w = gray.shape
    key = ((y * rows // h) * cols + x * cols // w) * 4 + direction
    order = np.argsort(key, kind="stable")
    key, ratio = key[order], ratio[order]
    starts = np.r_[0, np.nonzero(np.diff(key))[0] + 1, len(key)]
    for a, b in zip(starts[:-1], starts[1:]):
        if b - a >= 12:
            t = key[a] // 4
            v = float(np.percentile(ratio[a:b], 75))
            out[t] = v if out[t] < 0 else min(out[t], v)
    return out


MAX_LIFT = 8  # about 6 stops, since pixel values are gamma-encoded


def _faint_tiles(small, rows, cols):
    """(tile scores, difference used) from faint edges, or None if they don't show that the photo is sharp.

    Fog hides contrast, not sharpness. But soft faint edges may just be cloud, so they are no proof of blur.
    Grain has steep edges too, so only differences far above it count.
    """
    rough = grain(small, 50)
    for least in FAINT:
        if least < 10 * rough:
            return None
        tiles = _tile_scores(small, rows, cols, least)
        if (tiles >= 0).sum() >= 5:
            return (tiles, least) if np.sort(tiles)[-5:].mean() >= 45 else None
    return None


SHAKE_WORK, SHAKE_TILE = 3200, 256
LONG_WORK, LONG_TILE = 1200, 128


@functools.lru_cache(2)
def _shake_filters(n):
    """A soft-edged window, and masks for coarse and fine detail in eight directions."""
    window = np.outer(np.hanning(n), np.hanning(n)).astype(np.float32)
    fy, fx = np.meshgrid(np.fft.fftfreq(n), np.fft.rfftfreq(n), indexing="ij")
    freq, direction = np.hypot(fx, fy), (np.degrees(np.arctan2(fy, fx)) % 180 + 11.25) // 22.5 % 8

    def masks(lo, hi):
        m = np.stack([((freq >= lo) & (freq < hi) & (direction == k)).ravel() for k in range(8)]).astype(np.float32)
        return m / m.sum(1, keepdims=True)
    return window, masks(.02, .06), masks(.10, .22)


def _outlines(gray):
    """How steep the clearest outlines are in the softest direction, and that compared with the sharpest one."""
    g = cv2.GaussianBlur(gray, (0, 0), 0.8).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, scale=1 / 8), cv2.Sobel(g, cv2.CV_32F, 0, 1, scale=1 / 8)
    mag, k = cv2.magnitude(gx, gy), np.ones((13, 13), np.uint8)
    span = cv2.dilate(g, k) - cv2.erode(g, k)
    ridge = (span > 40) & (mag > .04 * span) & (mag >= cv2.dilate(mag, np.ones((5, 5), np.uint8)))
    direction = (np.degrees(np.arctan2(gy[ridge], gx[ridge])) % 180 + 11.25) // 22.5 % 8
    steep = mag[ridge] / span[ridge]
    found = [np.percentile(steep[direction == d], 95) for d in range(8) if (direction == d).sum() >= 150]
    return (min(found), min(found) / max(found)) if len(found) >= 6 else (1.0, 1.0)


def _fine_detail(g, n, step):
    """Fine compared with coarse detail in eight directions, for each area with structure, and whether it is textured."""
    window, coarse, fine = _shake_filters(n)
    h, w = g.shape
    ratios, textured = [], []
    for y in range(0, h - n + 1, step):
        row = np.stack([g[y:y + n, x:x + n] for x in range(0, w - n + 1, step)]) if w >= n else []
        row = [t - t.mean() for t in row if t.std() >= 8]
        if not row:
            continue
        power = np.abs(np.fft.rfft2(np.stack(row) * window)).reshape(len(row), -1) ** 2 / (window ** 2).sum()
        lo, hi = power @ coarse.T, power @ fine.T
        ok = (lo >= 150).all(1)
        ratios.append(np.log10((hi[ok] + 1e-3) / lo[ok]))
        textured.append((lo[ok].min(1) >= .06 * lo[ok].max(1)))
    return (np.concatenate(ratios), np.concatenate(textured)) if ratios else (np.empty((0, 8)), np.empty(0, bool))


def _lacking(r):
    """(fine detail in the best areas, how much one direction lacks it across the frame)."""
    best = np.sort(r.min(1))[-5:].mean()
    shared = np.ptp(np.median(r - r.mean(1, keepdims=True), 0))
    return best, shared


def _long_shake_limit(g, score, why):
    """For photos where the usual test finds too little texture, such as a tree against an empty sky.

    A long smear wipes out coarse detail too, so that nothing seems textured. In a smaller copy the smear is shorter.
    Few areas make this less certain, so only a clear case counts: the sharpest planes and birds against the sky
    reach 3.6, and nearly all photos given a long smear are above 4.
    """
    r, even = _fine_detail(fit(g, LONG_WORK), LONG_TILE, LONG_TILE // 4)
    why.update(long_areas=int(even.sum()))
    if even.sum() < 12:
        return 100.0
    best, shared = _lacking(r[even])
    limit = float(np.clip(40 + (3.9 - (shared - best)) * 300, 0, 100))
    why.update(long_best=float(best), long_shared=float(shared), long_limit=limit)
    return limit + (100 - limit) * float(np.clip((score - 73.5) / 4.5, 0, 1))


def shake_limit(gray_full, score, why=None):
    """Highest score a photo deserves given its edge score and its shake or movement blur, 0-100 (100 = no sign of it).

    Edges that run along a shake stay sharp, so the edge score can miss it. Here each area with structure
    in all directions is asked how much fine detail it has in its weakest direction. A photo is shaken if
    even its best areas lack fine detail, more so if the missing direction is the same across the frame.
    Lines on a plain background (a rope, a stem) look like shake, so without enough real texture there is
    no verdict. Tuned on photos of birds, landscapes, streets and balloons, checked by eye near the limit.
    """
    why = {} if why is None else why
    g = fit(gray_full, SHAKE_WORK).astype(np.float32)
    r, even = _fine_detail(g, SHAKE_TILE, SHAKE_TILE * 3 // 4)
    why.update(shake_areas=len(r), shake_textured=int(even.sum()))
    if even.sum() >= 12:
        r = r[even]
    elif len(r) < 40:
        return _long_shake_limit(g, score, why)
    best, shared = _lacking(r)
    limit = float(np.clip(40 + (3.05 - (shared - best)) * 60, 0, 100))
    why.update(shake_best=float(best), shake_shared=float(shared), shake_first_limit=limit)
    if limit >= score:
        return limit
    # Noise removal and drawings lack fine detail too. In a shaken photo the outlines are also soft in one direction.
    softest, evenness = _outlines(g)
    why.update(outline_softest=float(softest), outline_evenness=float(evenness))
    doubt = max((score - 73.5) / 4.5, (softest - .235) / .02, (evenness - .68) / .07)
    return limit + (100 - limit) * float(np.clip(doubt, 0, 1))


def focus(gray_full, why=None):
    """(score at WORK size, score of the best areas at full resolution, unsure, underexposed, shaken).

    Only the sharpest few tiles count, so a sharp subject on a soft background passes.
    Unsure means too dark, or too little detail (fog, plain sky), for the score to be trusted.
    Underexposed photos (say, shot for ISO invariance) are brightened before scoring.
    why, if given, is filled with the measurements behind the result, for the log.
    """
    why = {} if why is None else why
    white = float(np.percentile(fit(gray_full, 400), 99))
    lift = 1.0 if white >= 150 else 200 / max(white, 1)
    if lift > 1:
        gray_full = gray_full.astype(np.float32) * min(lift, MAX_LIFT)
    rows, cols = (8, 12) if gray_full.shape[1] >= gray_full.shape[0] else (12, 8)
    small, least = fit(gray_full, WORK), CLEAR
    tiles = _tile_scores(small, rows, cols)
    if lift == 1 and (tiles >= 0).sum() < 5:
        tiles, least = _faint_tiles(small, rows, cols) or (tiles, least)
    best = [t for t in np.argsort(-tiles)[:5] if tiles[t] >= 0]
    why.update(white=white, lift=lift, tiles_with_edges=int((tiles >= 0).sum()), tiles=rows * cols, least=least,
               best_tiles=[[int(t) // cols, int(t) % cols, round(float(tiles[t]), 1)] for t in best])
    if not best:
        return 0.0, 0.0, True, lift > 1, False
    score = float(np.mean(tiles[best]))
    h, w = gray_full.shape
    fine = []
    for t in best:
        r, c = divmod(int(t), cols)
        crop = gray_full[r * h // rows:(r + 1) * h // rows, c * w // cols:(c + 1) * w // cols]
        full = _tile_scores(crop, 1, 1, least)[0]
        fine.append(full if full >= 0 else 0.0 if least == CLEAR else tiles[t])
    score, fine = min(100.0, score), min(100.0, float(np.mean(fine)))
    limit = shake_limit(gray_full, score, why)
    why.update(edges=score, edges_full_size=fine, limit=limit)
    return min(score, limit), min(fine, limit), lift > MAX_LIFT or len(best) < 5, lift > 1, limit < min(score, 40)


# ---------- similarity ----------

def hashes(gray):
    """(64-bit pHash, 256-bit dHash)."""
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    d = cv2.dct(small)[:8, :8].ravel()
    p = np.packbits(d > np.median(d[1:])).tobytes()
    s = cv2.resize(gray, (17, 16), interpolation=cv2.INTER_AREA).astype(np.int16)
    return p, np.packbits(s[:, 1:] > s[:, :-1]).tobytes()


def analyze(path, raw=None, loaded=None, why=None):
    """Measure one photo. raw is its RAW file, used only if the photo is too dark to judge. For why, see focus."""
    img, dims, digest, taken = loaded or load(path)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sharp, fine, unsure, under, shaken = focus(gray, why)
    srch, srcw = gray.shape
    developed = False
    if unsure and under and raw:
        try:
            lit = develop(raw)
        except Exception:  # damaged or unsupported RAW: the photo simply stays "couldn't be judged"
            lit = None
        if lit is not None:
            lit = cv2.cvtColor(lit, cv2.COLOR_BGR2GRAY)
            seen = {}
            again = focus(lit, seen)
            if not again[2] and not noisy(lit):
                (sharp, fine, unsure, _, shaken), (srch, srcw), developed = again, lit.shape, True
                if why is not None:
                    why.clear()
                    why.update(seen)
    p, d = hashes(fit(gray, WORK))
    ok, thumb = cv2.imencode(".jpg", fit(img, 360), [cv2.IMWRITE_JPEG_QUALITY, 75])
    return dict(sharp=sharp, fine=fine, srcw=srcw, srch=srch, w=dims[0], h=dims[1],
                phash=p, dhash=d, contrast=float(gray.std()), bright=float(gray.mean()), unsure=int(unsure), developed=int(developed), shaken=int(shaken), chash=digest,
                taken=taken, thumb=thumb.tobytes())


def _compatible(a, b, max_gap):
    # A lone RAW and a lone JPG of one shot (often kept in separate folders) are not duplicates.
    if (a["kind"], b["kind"]) in (("raw", "img"), ("img", "raw")):
        return False
    if a["chash"] == b["chash"]:
        return True
    if min(a["contrast"], b["contrast"]) < 8:  # near-blank frames all look alike
        return False
    if a["taken"] is not None and b["taken"] is not None and abs(a["taken"] - b["taken"]) > max_gap:
        return False
    return True


def mixed_exposure(members):
    """Same view at clearly different brightness (about a stop or more): maybe a bracket."""
    b = [m["bright"] for m in members]
    return max(b) > 1.3 * min(b) and max(b) - min(b) > 8


# Tuned on 73 real bursts of a kingfisher: every flight and dive group exceeded one of these.
MOVED_CHANGE = 25   # strongest local change between two frames, in Lab colour units
MOVED_FRAMING = .12  # share of the view lost because the camera followed something


def motion_view(thumb):
    m = fit(cv2.imdecode(np.frombuffer(thumb, np.uint8), cv2.IMREAD_REDUCED_COLOR_2), 180)
    return cv2.GaussianBlur(cv2.cvtColor(m, cv2.COLOR_BGR2LAB), (0, 0), 1).astype(np.float32)


def something_moved(a, b):
    """Whether two look-alike frames differ in content, such as a bird that has flown off."""
    h, w = a.shape[:2]
    if abs(b.shape[1] / b.shape[0] - w / h) > .03:
        return True
    if b.shape != a.shape:
        b = cv2.resize(b, (w, h), interpolation=cv2.INTER_AREA)
    la, lb = (v[..., 0] - cv2.GaussianBlur(v[..., 0], (0, 0), 17) for v in (a, b))
    (dx, dy), _ = cv2.phaseCorrelate(la, lb, cv2.createHanningWindow((w, h), cv2.CV_32F))
    dx, dy = round(dx), round(dy)
    if 1 - (1 - abs(dx) / w) * (1 - abs(dy) / h) > MOVED_FRAMING:
        return True
    a = a[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
    b = b[max(0, dy):h - max(0, -dy), max(0, dx):w - max(0, -dx)]
    b = b + (np.median(a, (0, 1)) - np.median(b, (0, 1)))
    k = np.ones((7, 7), np.uint8)  # ignore changes that a 3-pixel nudge would explain

    def outside(p, q):
        return np.maximum(0, np.maximum(p - cv2.dilate(q, k), cv2.erode(q, k) - p))

    change = np.sqrt((np.maximum(outside(a, b), outside(b, a)) ** 2).sum(2))
    return float(cv2.blur(change, (9, 9)).max()) > MOVED_CHANGE


def mixed_versions(members):
    """Different files at different sizes or in different folders: one may be an edited export."""
    if len({m["chash"] for m in members}) == 1:
        return False
    return (len({os.path.dirname(m["path"]) for m in members}) > 1
            or len({tuple(sorted((m["w"], m["h"]))) for m in members}) > 1)


def comparable_sharpness(s):
    """A small copy packs the same blur into fewer pixels; scale so that it doesn't win."""
    return s["sharp"] * min(1.0, max(s["srcw"], s["srch"]) / WORK)


def pick_best(members):
    """Sharpest wins. Within 5% is a tie: prefer more pixels, then the bigger file."""
    pool = [m for m in members if m["kind"] != "img"] or members  # never trade a RAW for a JPG
    same = len({tuple(sorted((m["srcw"], m["srch"]))) for m in pool}) == 1
    val = (lambda m: m["fine"]) if same else comparable_sharpness
    top = max(val(m) for m in pool)
    return max((m for m in pool if val(m) >= top * 0.95),
               key=lambda m: (m["kind"] == "both", m["w"] * m["h"], m["size"], -len(m["path"]), m["path"]))


SHEET_COLUMNS, SHEET_ROWS = 6, 7


def sheet(cells, w=250, h=190):
    """Labelled preview grid from (label, thumbnail, highlighted) entries."""
    rows = -(-len(cells) // SHEET_COLUMNS)
    page = Image.new("RGB", (SHEET_COLUMNS * w, rows * h), (30, 30, 30))
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(14)
    for n, (label, thumb, marked) in enumerate(cells):
        x, y = n % SHEET_COLUMNS * w, n // SHEET_COLUMNS * h
        im = Image.open(io.BytesIO(thumb))
        im.thumbnail((w - 8, h - 28))
        page.paste(im, (x + 4, y + 22))
        draw.text((x + 4, y + 3), label if len(label) < 32 else label[:14] + "..." + label[-14:], (255, 255, 255), font)
        if marked:
            draw.rectangle((x + 2, y + 20, x + 5 + im.width, y + 23 + im.height), outline=(255, 215, 0), width=3)
    return page


BURST_SECONDS = 10
BURST_MATCH = 0.7  # measured: burst frames mostly 0.7-0.99, unrelated photos under 0.3


def burst_view(thumb):
    """Small, evenly lit version of a thumbnail for comparing burst frames."""
    g = cv2.imdecode(np.frombuffer(thumb, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_2)
    s = 128 / max(g.shape)
    g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA).astype(np.float32)
    return g - cv2.GaussianBlur(g, (0, 0), 12)


def aligned_match(a, b):
    """Correlation after sliding one frame over the other, so small reframing doesn't matter."""
    if a.shape != b.shape:
        return 0.0
    h, w = a.shape
    (dx, dy), _ = cv2.phaseCorrelate(a, b, cv2.createHanningWindow((w, h), cv2.CV_32F))
    dx, dy = round(dx), round(dy)
    if abs(dx) > w * .25 or abs(dy) > h * .25:
        return 0.0
    a = a[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
    b = b[max(0, dy):h - max(0, -dy), max(0, dx):w - max(0, -dx)]
    a, b = cv2.GaussianBlur(a, (0, 0), 1), cv2.GaussianBlur(b, (0, 0), 1)
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))


def group(shots, thumb_of=None, max_gap=600, p_max=8, d_max=44):
    """Group look-alikes. Every member directly resembles its group's leader, so long
    sequences can't chain into one group whose ends have nothing in common."""
    shots = sorted(shots, key=comparable_sharpness, reverse=True)
    n = len(shots)
    if n < 2:
        return []
    P = np.frombuffer(b"".join(s["phash"] for s in shots), np.uint64)
    D = np.frombuffer(b"".join(s["dhash"] for s in shots), np.uint64).reshape(n, 4)
    near = {}
    for a in range(0, n, 1024):
        dist = np.bitwise_count(P[a:a + 1024, None] ^ P[None, a:])
        i, j = np.nonzero(dist <= p_max)
        i, j = i + a, j + a
        keep = j > i
        i, j = i[keep], j[keep]
        keep = np.bitwise_count(D[i] ^ D[j]).sum(1) <= d_max
        for x, y in zip(i[keep].tolist(), j[keep].tolist()):
            near.setdefault(x, []).append(y)
    timed = sorted((s["taken"], i) for i, s in enumerate(shots) if s["taken"] is not None)
    spot = {i: k for k, (_, i) in enumerate(timed)}
    small = functools.lru_cache(4000)(lambda i: burst_view(thumb_of(shots[i]["id"])))

    def burst_mates(i):
        if thumb_of is None or i not in spot:
            return
        k, t = spot[i], shots[i]["taken"]
        lo = max(k - 60, bisect.bisect_left(timed, (t - BURST_SECONDS,)))
        for when, j in timed[lo:k + 61]:
            if when > t + BURST_SECONDS:
                break
            if j != i and j not in used and aligned_match(small(i), small(j)) >= BURST_MATCH:
                yield j

    used, groups = set(), []
    for i in range(n):
        if i in used:
            continue
        mates = [j for j in dict.fromkeys([*near.get(i, ()), *burst_mates(i)])
                 if j not in used and _compatible(shots[i], shots[j], max_gap)]
        if mates:
            used.update(mates, [i])
            groups.append([shots[i]] + [shots[j] for j in mates])
    return groups
