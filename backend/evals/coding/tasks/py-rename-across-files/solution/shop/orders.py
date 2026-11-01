from shop.pricing import compute_total


def order_summary(order):
    return {"id": order["id"], "total": compute_total(order["lines"])}
