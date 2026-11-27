from django.apps import AppConfig
from django.conf import settings

MIDDLEWARE = "fastbridge.django.middleware.BridgeMiddleware"


class FastBridgeConfig(AppConfig):
    """App config that installs :class:`~fastbridge.django.middleware.BridgeMiddleware`."""

    name = "fastbridge.django"
    label = "fastbridge"

    def ready(self):
        # Level 0: put the bridge first in the chain so users edit nothing but INSTALLED_APPS.
        # Skip if the user already placed it themselves.
        if MIDDLEWARE not in settings.MIDDLEWARE:
            settings.MIDDLEWARE = [MIDDLEWARE, *settings.MIDDLEWARE]
