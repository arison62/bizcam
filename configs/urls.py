# configs/urls.py
"""
URL configuration for bizcam project.
https://docs.djangoproject.com/en/6.0/topics/http/urls/
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.core.api.api import api
from apps.iam.api.routers import register_iam_routers
from apps.iam.views import index

# Enregistre tous les routeurs IAM (préfixes définis dans apps/iam/api/routers/__init__.py).
register_iam_routers(api)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", api.urls),
    path("", index, name="home"),  # type: ignore
]

if settings.DEBUG:
    urlpatterns += [path("__debug__/", include("debug_toolbar.urls"))]