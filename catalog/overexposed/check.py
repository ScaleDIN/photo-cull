"""Overexposed: how much of the photo is pure white, with no detail left?"""
import numpy as np

WHITE = 250     # a pixel counts when red, green and blue are all at least this (the most is 255)
WORST = 0.30    # with this share of the photo white, or more, the score is 0


def check(photo):
    white = float((photo.pixels.min(axis=2) >= WHITE).mean())
    # The square root makes the first few percent count most: 1% scores 82, 5% scores 59, 10% scores 42.
    score = 100 * (1 - np.sqrt(min(1, white / WORST)))
    return score, f"{white:.0%} of the photo is pure white"
