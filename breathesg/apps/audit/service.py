"""
AuditService — the single point of entry for creating AuditLog entries.

All state-changing actions in the system must go through AuditService.log()
to ensure consistent, complete audit trail coverage.

AuditService only ever calls AuditLog.objects.create() — never update() or
delete(). The AuditLog model and the database trigger both enforce immutability
as additional layers of protection.

Requirements: 10.1, 10.2
"""
from .models import AuditLog


class AuditService:
    """
    Provides a single static method for creating immutable audit log entries.

    Usage:
        AuditService.log(
            actor="analyst@example.com",
            action_type="record_approved",
            entity=normalized_record,
            snapshot={"decision": "approved", "notes": "Verified against invoice."},
        )

    For pipeline actions (no authenticated user), pass actor="system":
        AuditService.log(
            actor="system",
            action_type="upload_created",
            entity=upload,
            snapshot={"filename": upload.filename, "source_type": upload.source_type},
        )
    """

    @staticmethod
    def log(
        actor: str,
        action_type: str,
        entity,
        snapshot: dict,
        tenant=None,
    ) -> AuditLog:
        """
        Create and persist an immutable AuditLog entry.

        Args:
            actor:       Username of the acting user, or 'system' for pipeline actions.
            action_type: One of the AuditLog.ACTION_TYPE_CHOICES values.
            entity:      The Django model instance being acted upon.
            snapshot:    Dict of relevant before/after field values for this action.
            tenant:      The Tenant instance. If None, resolved from the thread-local
                         (set by TenantMiddleware). Pass explicitly for pipeline actions
                         that run outside the request/response cycle.

        Returns:
            The newly created AuditLog instance.
        """
        if tenant is None:
            from apps.tenants.managers import get_current_tenant
            tenant = get_current_tenant()

        if tenant is None:
            # Attempt to get tenant from the entity itself
            tenant = getattr(entity, "tenant", None)

        return AuditLog.objects.create(
            tenant=tenant,
            actor=actor,
            action_type=action_type,
            entity_type=entity.__class__.__name__,
            entity_id=entity.pk,
            snapshot=snapshot,
        )
