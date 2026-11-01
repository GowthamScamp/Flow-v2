import json
from dataclasses import dataclass


@dataclass
class Row:
    name: str
    total: int


def load_rows(path):
    with open(path, encoding="utf-8") as handle:
        return [Row(item["name"], item["total"]) for item in json.load(handle)]
