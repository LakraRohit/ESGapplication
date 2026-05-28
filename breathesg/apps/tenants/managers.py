"""
TenantScopedManager — automatically filters all querysets by the current tenant.

The current tenant is stored in a thread-local variable set by TenantMiddleware
on every incoming request. All models that carry a tenant_id FK use this manager
as their default manager so that tenant isolation is enforced at the ORM layer.

Requirements: 1.2, 1.4
"""
import threading

from django.db import models

# ---------------------------------------------------------------------------
# Thread-local tenant storage
# ---------------------------------------------------------------------------

_thread_local = threading.local()


def set_current_tenant(tenant):
    """Set the current tenant for the active request thread."""
    _thread_local.tenant = tenant


def get_current_tenant():
    """Return the current tenant, or None if not set (e.g. management commands)."""
    return getattr(_thread_local, "tenant", None)


# ---------------------------------------------------------------------------
# Tenant-scoped manager
# ---------------------------------------------------------------------------

class TenantScopedManager(models.Manager):
    """
    Default manager for all tenant-owned models.

    When a tenant is set in the thread-local (i.e. during a request),
    every queryset is automatically filtered to that tenant's data.

    When no tenant is set (e.g. in management commands, migrations, or
    the ingestion pipeline running as 'system'), the full unfiltered
    queryset is returned — callers are responsible for scoping manually.
    """

    def get_queryset(self):
        qs = super().get_queryset()
        tenant = get_current_tenant()
        if tenant is not None:
            return qs.filter(tenant=tenant)
        return qs
