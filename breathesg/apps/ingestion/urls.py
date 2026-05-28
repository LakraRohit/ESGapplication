from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    RecordViewSet,
    SAPUploadView,
    TravelUploadView,
    UploadListView,
    UtilityUploadView,
)

router = DefaultRouter()
router.register(r"records", RecordViewSet, basename="record")

urlpatterns = [
    # Upload endpoints
    path("upload/sap", SAPUploadView.as_view(), name="upload-sap"),
    path("upload/utility", UtilityUploadView.as_view(), name="upload-utility"),
    path("upload/travel", TravelUploadView.as_view(), name="upload-travel"),
    # Upload history
    path("uploads", UploadListView.as_view(), name="upload-list"),
    # Records (list, detail, patch, approve, reject, lock)
    path("", include(router.urls)),
]
