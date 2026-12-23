from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.orm import DeclarativeBase

if TYPE_CHECKING:
    from .service import OrderService


class Order(DeclarativeBase):
    service: OrderService
