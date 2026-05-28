"""
TenantMiddleware — resolves the current tenant from the authenticated user
and stores it in a thread-local for the duration of the request.

The tenant is cleared after the response is returned to prevent leakage
between requests in a multi-threaded server environment.

Requirements: 1.2
"""
from .managers import set_current_tenant


class TenantMiddleware:
    """
    Sets the thread-local tenant on every authenticated request.

    Expects the authenticated user to have a `profile` with a `tenant`
    attribute (i.e. a UserProfile model with a FK to Tenant).

    If the user is not authenticated, or has no tenant association,
    the thread-local is set to None — views that require a tenant will
    return 403 via TenantScopedViewSet.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = self._resolve_tenant(request)
        set_current_tenant(tenant)
        try:
            response = self.get_response(request)
        finally:
            # Always clear the tenant after the request, even on exceptions.
            set_current_tenant(None)
        return response

    @staticmethod
    def _resolve_tenant(request):
        """
        Attempt to resolve the tenant from the authenticated user's profile.
        Returns None if the user is anonymous or has no tenant.
        """
        if not hasattr(request, "user") or not request.user.is_authenticated:
            return None
        try:
            return request.user.profile.tenant
        except AttributeError:
            return None
