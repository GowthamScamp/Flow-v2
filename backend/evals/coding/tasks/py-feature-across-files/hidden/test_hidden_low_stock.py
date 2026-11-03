import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from inventory.cli import main
from inventory.report import low_stock_lines
from inventory.store import Store


def test_the_store_names_what_is_low():
    store = Store({"b": 1, "a": 2, "c": 9})
    assert store.low_stock(5) == ["a", "b"]


def test_the_threshold_itself_is_not_low():
    assert Store({"a": 5}).low_stock(5) == []


def test_the_report_has_a_line_each():
    assert low_stock_lines(Store({"a": 2}), 5) == ["a: 2"]


def test_the_command(capsys):
    main(["low", "5"])
    assert capsys.readouterr().out.splitlines() == ["bolts: 3", "washers: 1"]


def test_the_old_command_still_works(capsys):
    main(["all"])
    assert "nuts: 40" in capsys.readouterr().out
