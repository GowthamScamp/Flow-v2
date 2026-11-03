from .report import stock_lines
from .store import Store

STORE = Store({"bolts": 3, "nuts": 40, "washers": 1})


def main(arguments):
    if arguments[:1] == ["all"]:
        for line in stock_lines(STORE):
            print(line)
