def stock_lines(store):
    return [f"{name}: {count}" for name, count in sorted(store.items.items())]


def low_stock_lines(store, threshold):
    return [f"{name}: {store.count(name)}" for name in store.low_stock(threshold)]
