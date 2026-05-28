"""
TenantScopedViewSet — base ViewSet that enforces tenant isolation on object lookup.

All ViewSets that serve tenant-owned resources should inherit from this class
instead of the standard DRF ViewSet. It overrides get_object() to distinguish
between "not found" (404) and "belongs to a different tenant" (403).

Requirements: 1.3
"""
from rest_framework import viewsets
from rest_framework.exceptions import NotFound, PermissionDenied


class TenantScopedViewSet(viewsets.ModelViewSet):
    """
    A ModelViewSet that raises HTTP 403 when a resource exists but belongs
    to a different tenant, rather than silently returning 404.

    How it works:
    1. get_queryset() is already tenant-scoped via TenantScopedManager.
    2. If get_object() raises Http404, we check the unscoped queryset.
    3. If the object exists in the unscoped queryset, it belongs to another
       tenant → raise 403 PermissionDenied.
    4. If it doesn't exist at all → re-raise the original 404.

    Each model must expose an `unscoped` manager (models.Manager()) alongside
    the default TenantScopedManager for this cross-tenant check to work.
    """

    def get_object(self):
        try:
            return super().get_object()
        except (NotFound, Exception) as exc:
            # Only intercept Http404-equivalent exceptions from DRF
            from django.http import Http404
            if not isinstance(exc, (Http404, NotFound)):
                raise

            # Check if the object exists under a different tenant
            model = self.get_queryset().model
            pk = self.kwargs.get(self.lookup_field)
            if pk and hasattr(model, "unscoped"):
                if model.unscoped.filter(pk=pk).exists():
                    raise PermissionDenied(
                        detail="You do not have permission to access this resource."
                    )
            raise
