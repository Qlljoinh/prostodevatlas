def load() -> dict:
    # A lazy import breaks the start-up cycle, but the modules still depend on each other.
    from shop.catalog.service import warm_up

    return {"loader": warm_up.__name__}
