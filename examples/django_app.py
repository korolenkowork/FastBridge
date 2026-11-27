"""Single-file Django app. Run: PYTHONPATH=src uvicorn django_app:application --app-dir examples --port 8002"""

import json

from django.conf import settings
from django.core.asgi import get_asgi_application
from django.http import JsonResponse
from django.urls import path
from django.views import View

settings.configure(
    DEBUG=False,
    SECRET_KEY="example",
    ALLOWED_HOSTS=["*"],
    ROOT_URLCONF=__name__,
    INSTALLED_APPS=["fastbridge.django"],
    MIDDLEWARE=["django.middleware.csrf.CsrfViewMiddleware"],
)

ITEMS = {1: {"id": 1, "title": "pen", "price": 1.5}}


def get_item(request, item_id):
    """Fetch one item by id."""
    if item_id not in ITEMS:
        return JsonResponse({"detail": "no such item"}, status=404)
    return JsonResponse({**ITEMS[item_id], "verbose": request.GET.get("verbose") == "true"})


class Items(View):
    """Items collection."""

    def post(self, request):
        """Create an item."""
        data = json.loads(request.body)
        new_id = max(ITEMS) + 1
        ITEMS[new_id] = {"id": new_id, **data}
        return JsonResponse(ITEMS[new_id])


def me(request):
    """Return the caller (needs a bearer token)."""
    if request.headers.get("Authorization") != "Bearer secret":
        return JsonResponse({"detail": "bad token"}, status=403)
    return JsonResponse({"user": "ihor"})


urlpatterns = [
    path("items/<int:item_id>/", get_item, name="get_item"),
    path("items/", Items.as_view(), name="create_item"),
    path("me/", me, name="me"),
]

application = get_asgi_application()
