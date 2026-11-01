TAX_RATE = 0.2


def compute_total(lines):
    """The total of (price, quantity) lines, with tax."""
    net = sum(price * quantity for price, quantity in lines)
    return round(net * (1 + TAX_RATE), 2)
