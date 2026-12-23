import json

from shop.catalog.repository import load


def warm_up() -> None:
    print(json.dumps(load()))
