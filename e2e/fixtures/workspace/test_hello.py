from hello import greet


def test_greet_returns_a_string():
    assert isinstance(greet("Ada"), str)
