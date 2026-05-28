"""
Tenant model — the root organizational unit for all data in the system.

Every other model (Upload, RawRecord, NormalizedRecord, etc.) carries a
tenant_id foreign key so that data is fully isolated between tenants at
the database query layer (see TenantScopedManager in managers.py).
"""
import uuid

from django.contrib.auth.models import User
from django.db import models


class Tenant(models.Model):
    """
    Represents an organizational unit (e.g. a company or business division).

    All data entities in the system are associated with exactly one Tenant,
    satisfying Requirement 1.1 (multi-tenant data isolation).
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    name = models.CharField(
        max_length=255,
        null=False,
        blank=False,
        help_text="Human-readable display name for the tenant organisation.",
    )
    slug = models.SlugField(
        max_length=100,
        unique=True,
        null=False,
        blank=False,
        help_text="URL-safe identifier used in API paths and tenant resolution.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="Timestamp when the tenant was first created.",
    )

    class Meta:
        db_table = "tenant"
        ordering = ["name"]
        verbose_name = "Tenant"
        verbose_name_plural = "Tenants"

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class UserProfile(models.Model):
    """
    Extends the built-in Django User with a Tenant association.

    TenantMiddleware reads request.user.profile.tenant to resolve the
    current tenant for each request.
    """

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="users",
        help_text="The tenant this user belongs to.",
    )

    class Meta:
        db_table = "user_profile"
        verbose_name = "User Profile"
        verbose_name_plural = "User Profiles"

    def __str__(self) -> str:
        return f"{self.user.username} @ {self.tenant.slug}"
