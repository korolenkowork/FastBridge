"""Run: PYTHONPATH=src uvicorn litestar_app:app --app-dir examples --port 8003"""

from dataclasses import dataclass

from litestar import Litestar, Request, get, post
from litestar.exceptions import NotAuthorizedException, NotFoundException

from fastbridge.litestar import bridge


@dataclass
class NewItem:
    title: str
    price: float = 0


ITEMS = {1: {"id": 1, "title": "pen", "price": 1.5}}


@get("/items/{item_id:int}")
async def get_item(item_id: int, verbose: bool = False) -> dict:
    """Fetch one item by id."""
    if item_id not in ITEMS:
        raise NotFoundException("no such item")
    return {**ITEMS[item_id], "verbose": verbose}


@post("/items")
async def create_item(data: NewItem) -> dict:
    """Create an item."""
    new_id = max(ITEMS) + 1
    ITEMS[new_id] = {"id": new_id, "title": data.title, "price": data.price}
    return ITEMS[new_id]


@get("/me")
async def me(request: Request) -> dict:
    """Return the caller (needs a bearer token)."""
    if request.headers.get("authorization") != "Bearer secret":
        raise NotAuthorizedException("bad token")
    return {"user": "ihor"}


app = Litestar([get_item, create_item, me])
bridge(app)  # <- the only FastBridge line
