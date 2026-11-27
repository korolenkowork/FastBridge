import re


def slug(method: str, path: str) -> str:
    """Fallback tool name, e.g. get_items_item_id."""
    return re.sub(r"\W+", "_", f"{method.lower()}_{path}").strip("_")
