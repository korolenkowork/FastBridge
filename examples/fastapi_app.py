"""Run: PYTHONPATH=src uvicorn fastapi_app:app --app-dir examples --port 8001"""

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from fastbridge.fastapi import bridge

app = FastAPI(title="Shop")
bridge(app)  # <- the only FastBridge line


class NewItem(BaseModel):
    title: str
    price: float = 0


ITEMS = {1: {"id": 1, "title": "pen", "price": 1.5}}


@app.get("/items/{item_id}")
def get_item(item_id: int, verbose: bool = False):
    """Fetch one item by id."""
    if item_id not in ITEMS:
        raise HTTPException(404, "no such item")
    return {**ITEMS[item_id], "verbose": verbose}


@app.post("/items")
def create_item(item: NewItem):
    """Create an item."""
    new_id = max(ITEMS) + 1
    ITEMS[new_id] = {"id": new_id, **item.model_dump()}
    return ITEMS[new_id]


@app.get("/me")
def me(authorization: str = Header(...)):
    """Return the caller (needs a bearer token)."""
    if authorization != "Bearer secret":
        raise HTTPException(403, "bad token")
    return {"user": "ihor"}
