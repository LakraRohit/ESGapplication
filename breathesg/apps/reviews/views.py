"""
API views for the reviews app.

Endpoints:
  GET /api/issues
"""
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ReviewIssue
from .serializers import ReviewIssueSerializer


class IssueListView(APIView):
    """
    GET /api/issues — paginated list of open ReviewIssues for the current tenant.

    Ordered by severity descending (errors first), then created_at ascending.
    """

    def get(self, request):
        qs = ReviewIssue.objects.filter(status="open")

        # Filters
        severity = request.query_params.get("severity")
        if severity:
            qs = qs.filter(severity=severity)
        issue_type = request.query_params.get("issue_type")
        if issue_type:
            qs = qs.filter(issue_type=issue_type)
        upload_id = request.query_params.get("upload_id")
        if upload_id:
            qs = qs.filter(normalized_record__upload_id=upload_id)

        # Order: errors first, then by created_at ascending
        # severity: 'error' > 'warning' — use a CASE ordering
        from django.db.models import Case, IntegerField, Value, When
        qs = qs.annotate(
            severity_order=Case(
                When(severity="error", then=Value(0)),
                When(severity="warning", then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        ).order_by("severity_order", "created_at")

        # Pagination
        page_size = min(int(request.query_params.get("page_size", 50)), 200)
        page = max(int(request.query_params.get("page", 1)), 1)
        start = (page - 1) * page_size
        end = start + page_size
        total = qs.count()
        results = qs[start:end]

        serializer = ReviewIssueSerializer(results, many=True)
        return Response({
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": serializer.data,
        })
