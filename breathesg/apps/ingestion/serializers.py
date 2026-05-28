from rest_framework import serializers

from apps.audit.serializers import AuditLogSerializer
from apps.reviews.serializers import ApprovalSerializer, ReviewIssueSerializer

from .models import NormalizedRecord, Upload


class UploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Upload
        fields = [
            "id", "source_type", "filename", "status", "uploader",
            "created_at", "updated_at", "row_count", "normalized_count",
            "issue_count", "error_message",
        ]
        read_only_fields = fields


class NormalizedRecordListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for the records list endpoint."""
    issues = ReviewIssueSerializer(many=True, read_only=True)
    has_errors = serializers.SerializerMethodField()
    issue_count = serializers.SerializerMethodField()

    class Meta:
        model = NormalizedRecord
        fields = [
            "id", "source_type", "date", "quantity", "quantity_unit",
            "original_quantity", "original_unit", "co2e_kg", "site_location",
            "normalization_status", "approval_status", "has_errors",
            "issue_count", "upload_id", "created_at", "updated_at",
            "issues",
        ]

    def get_has_errors(self, obj) -> bool:
        return obj.issues.filter(severity="error", status="open").exists()

    def get_issue_count(self, obj) -> int:
        return obj.issues.filter(status="open").count()


class NormalizedRecordDetailSerializer(serializers.ModelSerializer):
    """Full serializer for the record detail endpoint, including audit log."""
    issues = ReviewIssueSerializer(many=True, read_only=True)
    approvals = ApprovalSerializer(many=True, read_only=True)
    audit_log = serializers.SerializerMethodField()
    has_errors = serializers.SerializerMethodField()

    class Meta:
        model = NormalizedRecord
        fields = [
            "id", "raw_record_id", "upload_id", "source_type",
            "normalization_status", "approval_status",
            "date", "quantity", "quantity_unit",
            "original_quantity", "original_unit",
            "co2e_kg", "site_location", "extra_fields",
            "has_errors", "created_at", "updated_at",
            "issues", "approvals", "audit_log",
        ]

    def get_has_errors(self, obj) -> bool:
        return obj.issues.filter(severity="error", status="open").exists()

    def get_audit_log(self, obj):
        from apps.audit.models import AuditLog
        entries = AuditLog.unscoped.filter(
            entity_type="NormalizedRecord",
            entity_id=obj.pk,
        ).order_by("timestamp")
        return AuditLogSerializer(entries, many=True).data


class NormalizedRecordEditSerializer(serializers.ModelSerializer):
    """Serializer for PATCH /api/records/:id — only editable fields."""

    class Meta:
        model = NormalizedRecord
        fields = ["date", "quantity", "site_location", "extra_fields"]
