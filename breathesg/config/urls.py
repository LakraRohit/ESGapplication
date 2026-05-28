"""
Root URL configuration for the BreathESG project.
"""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("apps.ingestion.urls")),
    path("api/", include("apps.reviews.urls")),
    path("api/", include("apps.audit.urls")),
]
