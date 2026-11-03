from .report import low_stock_lines, stock_lines
from .store import Store

STORE = Store({"bolts": 3, "nuts": 40, "washers": 1})


def main(arguments):
    if arguments[:1] == ["all"]:
        for line in stock_lines(STORE):
            print(line)
    if arguments[:1] == ["low"]:
        for line in low_stock_lines(STORE, int(arguments[1])):
            print(line)
