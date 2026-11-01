from pathlib import Path

from shop import invoices, orders, pricing


def test_the_new_name_works_everywhere():
    assert pricing.compute_total([(10, 1)]) == 12.0
    assert orders.order_summary({"id": 1, "lines": [(10, 1)]})["total"] == 12.0
    assert invoices.invoice_line({"id": 1, "lines": [(10, 1)]}) == "Invoice 1: 12.00"


def test_the_old_name_is_gone():
    for path in Path(".").rglob("*"):
        if not path.is_file() or "_hidden" in path.parts or "__pycache__" in path.parts:
            continue
        if path.suffix in {".py", ".md"}:
            assert "calc_total" not in path.read_text(encoding="utf-8"), path
