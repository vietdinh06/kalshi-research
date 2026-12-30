import numpy as np
from kalshiquant.explain import shares


def test_shares_add_up_and_ignore_the_average_column():
    c = np.array([[1., -3., 0., 99.], [-1., 3., 0., 99.]])
    s = shares(c, ["a", "b", "c"])
    assert list(s) == ["b", "a", "c"] and s == {"b": .75, "a": .25, "c": 0.0}
