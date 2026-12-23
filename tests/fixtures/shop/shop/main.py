from fastapi import FastAPI

from shop.catalog import service as catalog
from shop.orders import api

app = FastAPI()
app.include_router(api.router)
catalog.warm_up()
