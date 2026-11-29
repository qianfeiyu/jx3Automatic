import cv2
import numpy as np

import jx3auto.core.vision as vision


def _frames(dots: int):
    img = np.full((80, 400, 3), 20, dtype=np.uint8)
    for i in range(dots):
        cx = 30 + i * 18
        cv2.circle(img, (cx, 40), 5, (245, 245, 245), -1)
    return img


def test_counts_zero_dots():
    assert vision.count_dots(_frames(0), (0, 0, 400, 80)) == 0


def test_counts_six_dots():
    assert vision.count_dots(_frames(6), (0, 0, 400, 80)) == 6


def test_ignores_noise_below_min_area():
    img = _frames(2)
    cv2.circle(img, (300, 40), 1, (245, 245, 245), -1)
    assert vision.count_dots(img, (0, 0, 400, 80), min_area=8) == 2
