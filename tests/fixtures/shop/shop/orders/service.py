from ..payments.gateway import charge
from .models import Order


class OrderService: ...


def place_order(order: Order) -> None:
    charge(order)
