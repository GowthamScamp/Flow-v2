from release import VERSION


def test_the_version_matches_the_next_release():
    assert VERSION == "1.5.0"
