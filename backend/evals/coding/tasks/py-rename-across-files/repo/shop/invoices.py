from shop import pricing


def invoice_line(order):
    return f"Invoice {order['id']}: {pricing.calc_total(order['lines']):.2f}"
