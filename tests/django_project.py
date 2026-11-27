"""Tiny Django project used as ROOT_URLCONF by test_django.py."""

from django.http import HttpResponse, JsonResponse
from django.urls import include, path, re_path
from django.views import View

from fastbridge import hidden, tool


def item(request, pk: int):
    """Fetch an item."""
    return JsonResponse({"pk": pk, "q": request.GET.get("q")})


class Things(View):
    """Things collection."""

    def get(self, request):
        """List things."""
        return JsonResponse({"things": []})

    def post(self, request):
        # Deliberately NOT csrf_exempt: the bridge must still be able to call it.
        import json

        return JsonResponse({"created": json.loads(request.body)})


def legacy(request, slug):
    return JsonResponse({"slug": slug})


def secret(request):
    if request.headers.get("Authorization") != "Bearer ok":
        return JsonResponse({"detail": "nope"}, status=403)
    return JsonResponse({"secret": 42})


def page(request):
    return HttpResponse("<h1>hi</h1>")


@hidden
def hidden_view(request):
    return JsonResponse({})


@tool
def marked_view(request):
    return JsonResponse({"marked": True})


@tool
class MarkedCBV(View):
    def get(self, request):
        return JsonResponse({"cbv": True})


def ping(request, ver):
    return JsonResponse({"ver": ver})


def admin_index(request):
    return JsonResponse({"admin": True})


urlpatterns = [
    path("items/<int:pk>/", item, name="get_item"),
    path("things/", Things.as_view(), name="things"),
    re_path(r"^legacy/(?P<slug>[-\w]+)/$", legacy, name="legacy"),
    path("secret/", secret, name="secret"),
    path("page/", page, name="page"),
    path("hidden/", hidden_view),
    path("marked/", marked_view, name="marked"),
    path("cbv/", MarkedCBV.as_view(), name="marked_cbv"),
    path("api/", include([path("v<int:ver>/ping/", ping, name="ping")])),
    path("admin/", include(([path("", admin_index)], "admin"))),
]
