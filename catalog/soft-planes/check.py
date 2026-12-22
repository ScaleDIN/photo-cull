"""Soft planes: is the plane itself sharp, whatever the sky behind it looks like?"""
import cv2
import numpy as np

TILE = 128          # the photo is judged in squares of this many pixels
BUSY = 0.40         # with more of the squares than this full of edges, it isn't a plane in the sky
BEST = 6            # only the crispest squares count, so smoke, flares and clouds next to a sharp plane don't matter
SOFT, CRISP = 17.5, 37.5    # edge steepness that scores 0 and 100


def edges(gray):
    """Row, column, direction (0-3) and steepness of each clear edge.

    Steepness is the slope compared with the light/dark difference across the edge, so contrast doesn't matter.
    """
    g = cv2.GaussianBlur(gray, (0, 0), 0.8).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, scale=1 / 8), cv2.Sobel(g, cv2.CV_32F, 0, 1, scale=1 / 8)
    mag, k = cv2.magnitude(gx, gy), np.ones((13, 13), np.uint8)
    span = cv2.dilate(g, k) - cv2.erode(g, k)
    ridge = (span > 30) & (mag > .04 * span) & (mag >= cv2.dilate(mag, np.ones((3, 3), np.uint8)))
    y, x = np.nonzero(ridge)
    direction = (np.degrees(np.arctan2(gy[y, x], gx[y, x])) % 180 + 22.5) // 45 % 4
    return y, x, direction, mag[y, x] / span[y, x] * 100


def steepness(gray):
    """Steepness of the crispest squares, in their softest direction, or None if there is no plane to judge."""
    y, x, direction, steep = edges(gray)
    across = gray.shape[1] // TILE + 1
    square = y // TILE * across + x // TILE
    count = np.bincount(square, minlength=across * (gray.shape[0] // TILE + 1))
    full = np.nonzero(count >= 40)[0]
    if len(full) == 0 or len(full) > BUSY * len(count):
        return None
    crisp = {s: np.percentile(steep[square == s], 75) for s in full}
    best = np.isin(square, sorted(crisp, key=crisp.get)[-BEST:])
    # Movement leaves the edges along it sharp, so the softest direction counts. Its crispest edges are used,
    # because soft shading and exhaust are normal on a sharp plane.
    return min((float(np.percentile(steep[best & (direction == d)], 90)) for d in range(4)
                if (best & (direction == d)).sum() >= 60), default=None)


def check(photo):
    steep = steepness(cv2.cvtColor(photo.pixels, cv2.COLOR_RGB2GRAY))
    if steep is None:
        return None
    score = 100 * (steep - SOFT) / (CRISP - SOFT)
    return score, "The plane looks soft" if score < 40 else "The plane looks sharp"
