from rest_framework import serializers

from .models import Approval, ReviewIssue


class ReviewIssueSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReviewIssue
        fields = [
            "id", "issue_type", "severity", "field_name",
            "raw_value", "description", "status", "created_at",
        ]
        read_only_fields = ["id", "created_at"]


class ApprovalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Approval
        fields = [
            "id", "analyst", "decision", "reason", "notes", "created_at",
        ]
        read_only_fields = ["id", "analyst", "created_at"]
