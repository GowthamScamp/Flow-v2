from shop.pricing import calc_total


def order_summary(order):
    return {"id": order["id"], "total": calc_total(order["lines"])}
