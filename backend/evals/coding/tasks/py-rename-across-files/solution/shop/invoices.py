from shop import pricing


def invoice_line(order):
    return f"Invoice {order['id']}: {pricing.compute_total(order['lines']):.2f}"
