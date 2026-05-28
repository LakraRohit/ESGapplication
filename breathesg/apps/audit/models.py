"""
AuditLog model — immutable, append-only record of every state-changing action.

Every state change in the system (upload creation, normalization, record edit,
approval, rejection, lock) produces an AuditLog entry. Entries are never
updated or deleted — immutability is enforced at both the application layer
(via overridden save/delete) and the database layer (via a trigger added in
migration 0002).

Requirements: 10.1, 10.2, 10.3
"""
import uuid

from django.db import models

from apps.tenants.managers import TenantScopedManager


class AuditLog(models.Model):
    """
    An immutable log entry recording a single state-changing action.

    actor is the username of the authenticated user, or 'system' for
    actions performed by the ingestion pipeline.

    snapshot is a JSON object containing before/after field values relevant
    to the action, e.g.:
        {"changes": {"quantity": {"before": 450.0, "after": 460.0}}}

    Requirements: 10.1, 10.2, 10.3
    """

    ACTION_TYPE_CHOICES = [
        ("upload_created", "Upload Created"),
        ("normalization_completed", "Normalization Completed"),
        ("record_edited", "Record Edited"),
        ("record_approved", "Record Approved"),
        ("record_rejected", "Record Rejected"),
        ("record_locked", "Record Locked"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="audit_logs",
        help_text="Tenant that owns this audit log entry.",
    )
    actor = models.CharField(
        max_length=255,
        help_text="Username of the user who performed the action, or 'system'.",
    )
    action_type = models.CharField(
        max_length=50,
        choices=ACTION_TYPE_CHOICES,
        help_text="The type of state-changing action that was performed.",
    )
    entity_type = models.CharField(
        max_length=50,
        help_text="The model class name of the affected entity (e.g. 'Upload', 'NormalizedRecord').",
    )
    entity_id = models.UUIDField(
        help_text="The primary key of the affected entity.",
    )
    timestamp = models.DateTimeField(
        auto_now_add=True,
        help_text="Server-assigned UTC timestamp when the action occurred.",
    )
    snapshot = models.JSONField(
        default=dict,
        help_text="JSON snapshot of relevant before/after field values for this action.",
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "audit_log"
        ordering = ["-timestamp"]
        verbose_name = "Audit Log Entry"
        verbose_name_plural = "Audit Log Entries"

    def save(self, *args, **kwargs):
        """
        Enforce insert-only semantics at the application layer.
        Raises ValueError if called on an existing instance (i.e. an UPDATE).
        The database-level trigger (added in migration 0002) provides a
        second layer of enforcement.
        """
        if self._state.adding is False:
            raise ValueError(
                "AuditLog entries are immutable and cannot be updated. "
                "Create a new entry instead."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Prevent deletion of audit log entries at the application layer."""
        raise ValueError(
            "AuditLog entries are immutable and cannot be deleted."
        )

    def __str__(self) -> str:
        return (
            f"AuditLog({self.action_type}, {self.entity_type}={self.entity_id}, "
            f"actor={self.actor}, ts={self.timestamp})"
        )
