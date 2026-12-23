from fastapi import APIRouter

from .models import Order
from .service import place_order

router = APIRouter()
router.post("/orders")(place_order)
__all__ = ["Order"]
