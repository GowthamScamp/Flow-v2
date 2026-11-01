from report.models import Row
from report.render import render_text


def test_text():
    assert render_text([Row("a", 1), Row("b", 2)]) == "a: 1\nb: 2"
