"""
API views for the ingestion app.

Endpoints:
  POST /api/upload/sap
  POST /api/upload/utility
  POST /api/upload/travel
  GET  /api/uploads
  GET  /api/records
  GET  /api/records/:id
  PATCH /api/records/:id
  POST /api/records/:id/approve
  POST /api/records/:id/reject
  POST /api/records/:id/lock
"""
import logging

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from apps.audit.service import AuditService
from apps.reviews.models import Approval, ReviewIssue
from apps.tenants.managers import get_current_tenant
from apps.tenants.views import TenantScopedViewSet

from .models import NormalizedRecord, Upload
from .pipeline.runner import IngestionPipeline
from .pipeline.validators import ValidationError
from .serializers import (
    NormalizedRecordDetailSerializer,
    NormalizedRecordEditSerializer,
    NormalizedRecordListSerializer,
    UploadSerializer,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Upload views
# ---------------------------------------------------------------------------

class UploadView(APIView):
    """Handles CSV file uploads for a specific source type."""
    parser_classes = [MultiPartParser, FormParser]

    source_type: str = ""  # set by subclasses

    def post(self, request):
        tenant = get_current_tenant()
        if tenant is None:
            return Response(
                {"error": "no_tenant", "message": "Your account is not associated with a tenant."},
                status=status.HTTP_403_FORBIDDEN,
            )

        file = request.FILES.get("file")
        if file is None:
            return Response(
                {"error": "missing_file", "message": "No file was provided. Send a 'file' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pipeline = IngestionPipeline()
        try:
            upload = pipeline.run(
                file=file,
                source_type=self.source_type,
                tenant=tenant,
                uploader=request.user.username,
            )
        except ValidationError as exc:
            return Response(
                {"error": exc.code, "message": exc.message},
                status=exc.status,
            )

        serializer = UploadSerializer(upload)
        return Response(serializer.data, status=status.HTTP_202_ACCEPTED)


class SAPUploadView(UploadView):
    source_type = "sap"


class UtilityUploadView(UploadView):
    source_type = "utility"


class TravelUploadView(UploadView):
    source_type = "travel"


class UploadListView(APIView):
    """GET /api/uploads — paginated upload history for the current tenant."""

    def get(self, request):
        qs = Upload.objects.all().order_by("-created_at")

        # Filters
        src = request.query_params.get("source_type")
        if src:
            qs = qs.filter(source_type=src)
        st = request.query_params.get("status")
        if st:
            qs = qs.filter(status=st)

        # Pagination
        page_size = min(int(request.query_params.get("page_size", 20)), 100)
        page = max(int(request.query_params.get("page", 1)), 1)
        start = (page - 1) * page_size
        end = start + page_size
        total = qs.count()
        results = qs[start:end]

        serializer = UploadSerializer(results, many=True)
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": serializer.data,
        })


# ---------------------------------------------------------------------------
# Records viewset
# ---------------------------------------------------------------------------

class RecordViewSet(TenantScopedViewSet):
    """
    ViewSet for NormalizedRecord CRUD + approval workflow actions.
    """
    queryset = NormalizedRecord.objects.all()
    http_method_names = ["get", "patch", "post", "head", "options"]

    def get_serializer_class(self):
        if self.action == "retrieve":
            return NormalizedRecordDetailSerializer
        if self.action == "partial_update":
            return NormalizedRecordEditSerializer
        return NormalizedRecordListSerializer

    def get_queryset(self):
        qs = NormalizedRecord.objects.prefetch_related("issues").order_by("-created_at")

        params = self.request.query_params
        src = params.get("source_type")
        if src:
            qs = qs.filter(source_type=src)
        upload_id = params.get("upload_id")
        if upload_id:
            qs = qs.filter(upload_id=upload_id)
        norm_status = params.get("normalization_status")
        if norm_status:
            qs = qs.filter(normalization_status=norm_status)
        appr_status = params.get("approval_status")
        if appr_status:
            qs = qs.filter(approval_status=appr_status)
        has_issues = params.get("has_issues")
        if has_issues and has_issues.lower() == "true":
            qs = qs.filter(issues__status="open").distinct()

        # Ordering
        ordering = params.get("ordering", "-created_at")
        allowed_orderings = {
            "date", "-date", "quantity", "-quantity", "co2e_kg", "-co2e_kg",
            "approval_status", "-approval_status", "normalization_status",
            "-normalization_status", "created_at", "-created_at",
        }
        if ordering in allowed_orderings:
            qs = qs.order_by(ordering)

        return qs

    def list(self, request, *args, **kwargs):
        qs = self.get_queryset()
        page_size = min(int(request.query_params.get("page_size", 50)), 200)
        page = max(int(request.query_params.get("page", 1)), 1)
        start = (page - 1) * page_size
        end = start + page_size
        total = qs.count()
        results = qs[start:end]
        serializer = NormalizedRecordListSerializer(results, many=True)
        return Response({"count": total, "page": page, "page_size": page_size, "results": serializer.data})

    def partial_update(self, request, *args, **kwargs):
        record = self.get_object()
        if record.approval_status in ("approved", "locked"):
            return Response(
                {
                    "error": "state_conflict",
                    "message": f"Cannot edit a record with status '{record.approval_status}'.",
                    "current_status": record.approval_status,
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Capture before values for audit log
        editable_fields = ["date", "quantity", "site_location", "extra_fields"]
        before = {f: str(getattr(record, f)) for f in editable_fields if f in request.data}

        serializer = NormalizedRecordEditSerializer(record, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        record.refresh_from_db()

        after = {f: str(getattr(record, f)) for f in before}
        changes = {f: {"before": before[f], "after": after[f]} for f in before if before[f] != after[f]}

        if changes:
            AuditService.log(
                actor=request.user.username,
                action_type="record_edited",
                entity=record,
                snapshot={"changes": changes},
            )

        return Response(NormalizedRecordDetailSerializer(record).data)

    @action(detail=True, methods=["post"], url_path="approve")
    def approve(self, request, pk=None):
        record = self.get_object()

        if record.approval_status == "locked":
            return Response(
                {"error": "state_conflict", "message": "Cannot approve a locked record.", "current_status": "locked"},
                status=status.HTTP_409_CONFLICT,
            )

        blocking = list(record.issues.filter(severity="error", status="open"))
        if blocking:
            return Response(
                {
                    "error": "approval_blocked",
                    "message": "Cannot approve: record has open error-severity issues.",
                    "blocking_issues": [
                        {"id": str(i.pk), "issue_type": i.issue_type, "field_name": i.field_name, "description": i.description}
                        for i in blocking
                    ],
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        notes = request.data.get("notes", "")
        with transaction.atomic():
            record.approval_status = "approved"
            record.save(update_fields=["approval_status", "updated_at"])
            approval = Approval.objects.create(
                normalized_record=record,
                tenant=record.tenant,
                analyst=request.user.username,
                decision="approved",
                notes=notes or None,
            )
            AuditService.log(
                actor=request.user.username,
                action_type="record_approved",
                entity=record,
                snapshot={"decision": "approved", "notes": notes, "analyst": request.user.username},
            )

        from apps.reviews.serializers import ApprovalSerializer
        return Response({
            "id": str(record.pk),
            "approval_status": record.approval_status,
            "approval": ApprovalSerializer(approval).data,
        })

    @action(detail=True, methods=["post"], url_path="reject")
    def reject(self, request, pk=None):
        record = self.get_object()

        if record.approval_status == "locked":
            return Response(
                {"error": "state_conflict", "message": "Cannot reject a locked record.", "current_status": "locked"},
                status=status.HTTP_409_CONFLICT,
            )

        reason = request.data.get("reason", "").strip()
        if not reason or len(reason) < 10:
            return Response(
                {"error": "validation_error", "message": "A rejection reason of at least 10 characters is required.", "details": {"reason": ["Minimum 10 characters required."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        notes = request.data.get("notes", "")
        with transaction.atomic():
            record.approval_status = "rejected"
            record.save(update_fields=["approval_status", "updated_at"])
            approval = Approval.objects.create(
                normalized_record=record,
                tenant=record.tenant,
                analyst=request.user.username,
                decision="rejected",
                reason=reason,
                notes=notes or None,
            )
            AuditService.log(
                actor=request.user.username,
                action_type="record_rejected",
                entity=record,
                snapshot={"decision": "rejected", "reason": reason, "analyst": request.user.username},
            )

        from apps.reviews.serializers import ApprovalSerializer
        return Response({
            "id": str(record.pk),
            "approval_status": record.approval_status,
            "approval": ApprovalSerializer(approval).data,
        })

    @action(detail=True, methods=["post"], url_path="lock")
    def lock(self, request, pk=None):
        record = self.get_object()

        if record.approval_status != "approved":
            return Response(
                {
                    "error": "state_conflict",
                    "message": f"Only approved records can be locked. Current status: '{record.approval_status}'.",
                    "current_status": record.approval_status,
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        with transaction.atomic():
            record.approval_status = "locked"
            record.save(update_fields=["approval_status", "updated_at"])
            AuditService.log(
                actor=request.user.username,
                action_type="record_locked",
                entity=record,
                snapshot={"locked_by": request.user.username, "record_id": str(record.pk)},
            )

        return Response({
            "id": str(record.pk),
            "approval_status": "locked",
            "locked_at": record.updated_at.isoformat(),
            "locked_by": request.user.username,
        })
