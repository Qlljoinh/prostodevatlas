# Imports gateway back: a real cycle that runs while the modules load.
from shop.payments import gateway


def print_receipt(order) -> None:
    print(gateway.__name__, order)
