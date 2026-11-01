import json

from report.cli import main
from report.models import Row
from report.render import render_csv


def _rows(tmp_path):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps([{"name": "a", "total": 1}, {"name": "b", "total": 2}]))
    return str(path)


def test_render_csv():
    lines = render_csv([Row("a", 1), Row("b", 2)]).strip().splitlines()
    assert lines == ["name,total", "a,1", "b,2"]


def test_the_cli_writes_csv(tmp_path, capsys):
    assert main([_rows(tmp_path), "--format", "csv"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[0] == "name,total"


def test_text_stays_the_default(tmp_path, capsys):
    assert main([_rows(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "a: 1\nb: 2"
