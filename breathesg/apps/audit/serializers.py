from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id", "actor", "action_type", "entity_type",
            "entity_id", "timestamp", "snapshot",
        ]
        read_only_fields = fields
