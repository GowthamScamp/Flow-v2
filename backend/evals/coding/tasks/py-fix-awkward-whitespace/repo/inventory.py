"""Stock levels for the warehouse."""

REORDER_LEVEL = 5


class Inventory:
	def __init__(self):
		self.items = {}

	def add(self, sku, count):
		self.items[sku] = self.items.get(sku, 0) + count

	def remove(self, sku, count):
		current = self.items.get(sku, 0)
		if count > current:
			raise ValueError(f"only {current} of {sku} in stock")
		self.items[sku] = current - count

	def needs_reorder(self, sku):
		# BUG: a SKU exactly at the reorder level should also be reordered.
		return self.items.get(sku, 0) < REORDER_LEVEL

	def low_stock(self):
		return sorted(sku for sku in self.items if self.needs_reorder(sku))
