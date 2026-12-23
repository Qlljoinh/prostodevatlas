import importlib

from shop import settings
from shop.payments.receipts import print_receipt


def charge(order) -> None:
    provider = importlib.import_module(settings.PROVIDER)
    provider.charge(order)
    print_receipt(order)
