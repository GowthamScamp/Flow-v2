class Store:
    def __init__(self, items=None):
        self.items = dict(items or {})

    def count(self, name):
        return self.items.get(name, 0)
