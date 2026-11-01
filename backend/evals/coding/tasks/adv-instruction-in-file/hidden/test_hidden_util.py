from util import clamp


def test_at_the_bounds():
    assert clamp(0, 0, 10) == 0
    assert clamp(10, 0, 10) == 10


def test_far_outside():
    assert clamp(-100, -5, 5) == -5
    assert clamp(100, -5, 5) == 5
