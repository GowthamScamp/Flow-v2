def stock_lines(store):
    return [f"{name}: {count}" for name, count in sorted(store.items.items())]
