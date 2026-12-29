import numpy as np
from kalshiquant.metrics import ece, ratio_ci


def test_ratio_is_the_share_of_error_removed():
    m, lo, hi = ratio_ci([1, 1, 1, 1], [2, 2, 2, 2], [1, 1, 2, 2])
    assert (m, lo, hi) == (.5, .5, .5)
    r = np.random.default_rng(0)
    a, b = r.random(4000), r.random(4000)
    m, lo, hi = ratio_ci(a, b, np.arange(4000) // 20)  # equal models: the range must include zero
    assert lo < 0 < hi and lo < m < hi


def test_calibration_gap():
    r = np.random.default_rng(1)
    p = r.random(50000)
    y = r.random(50000) < p
    assert ece(p, y) < .01
    assert ece(np.clip(p + .1, 0, 1), y) > .05
