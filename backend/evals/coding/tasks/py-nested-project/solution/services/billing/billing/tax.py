def tax_rate(amount):
    if amount > 1000:
        return 0.2
    return 0.1


def tax_for(amount):
    return round(amount * tax_rate(amount), 2)
