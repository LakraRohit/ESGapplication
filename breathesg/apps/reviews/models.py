"""
ReviewIssue model — quality issues raised during the ingestion pipeline.

Each ReviewIssue is linked to a NormalizedRecord and describes a specific
data quality problem detected during normalization or quality checks.

Satisfies Requirements 5.6 (issue tracking) and 5.7 (issue severity classification).
"""
import uuid

from django.db import models

from apps.tenants.managers import TenantScopedManager


class ReviewIssue(models.Model):
    """
    Represents a data quality issue flagged against a NormalizedRecord.

    Issues are created automatically by the ingestion pipeline's quality
    checks and can be in one of two states: open (unresolved) or resolved.

    Severity levels:
    - warning: non-blocking issue; record can still be approved
    - error: blocking issue; record cannot be approved until resolved

    Satisfies Requirements 5.6 and 5.7.
    """

    ISSUE_TYPE_CHOICES = [
        ("missing_field", "Missing Field"),
        ("suspicious_value", "Suspicious Value"),
        ("statistical_outlier", "Statistical Outlier"),
        ("malformed_date", "Malformed Date"),
        ("duplicate_row", "Duplicate Row"),
        ("normalization_failure", "Normalization Failure"),
    ]

    SEVERITY_CHOICES = [
        ("warning", "Warning"),
        ("error", "Error"),
    ]

    STATUS_CHOICES = [
        ("open", "Open"),
        ("resolved", "Resolved"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    normalized_record = models.ForeignKey(
        "ingestion.NormalizedRecord",
        on_delete=models.CASCADE,
        related_name="issues",
        help_text="The normalized record this issue is associated with.",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="review_issues",
        help_text="The tenant that owns this issue (denormalised for fast tenant scoping).",
    )
    issue_type = models.CharField(
        max_length=30,
        choices=ISSUE_TYPE_CHOICES,
        help_text="Category of the data quality issue.",
    )
    severity = models.CharField(
        max_length=10,
        choices=SEVERITY_CHOICES,
        help_text="Severity level: warning (non-blocking) or error (blocking).",
    )
    field_name = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        help_text="Name of the specific field that triggered the issue (null for row-level issues).",
    )
    raw_value = models.TextField(
        null=True,
        blank=True,
        help_text="The raw value from the source CSV that triggered the issue.",
    )
    description = models.TextField(
        help_text="Human-readable explanation of the issue.",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="open",
        help_text="Current resolution status of the issue.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="Timestamp when the issue was created by the pipeline.",
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "review_issue"
        ordering = ["-created_at"]
        verbose_name = "Review Issue"
        verbose_name_plural = "Review Issues"

    def __str__(self) -> str:
        field_info = f" on '{self.field_name}'" if self.field_name else ""
        return f"[{self.severity.upper()}] {self.get_issue_type_display()}{field_info}"


class Approval(models.Model):
    """
    Records an analyst's decision to approve or reject a NormalizedRecord.

    An Approval is created each time a record is approved or rejected.
    For rejections, a reason of at least 10 characters is required.

    Requirements: 8.3, 8.4
    """

    DECISION_CHOICES = [
        ("approved", "Approved"),
        ("rejected", "Rejected"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    normalized_record = models.ForeignKey(
        "ingestion.NormalizedRecord",
        on_delete=models.CASCADE,
        related_name="approvals",
        help_text="The normalized record this decision applies to.",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="approvals",
        help_text="Denormalised tenant reference.",
    )
    analyst = models.CharField(
        max_length=255,
        help_text="Username of the analyst who made this decision.",
    )
    decision = models.CharField(
        max_length=20,
        choices=DECISION_CHOICES,
        help_text="The analyst's decision: approved or rejected.",
    )
    reason = models.TextField(
        null=True,
        blank=True,
        help_text="Required for rejections (minimum 10 characters). Optional for approvals.",
    )
    notes = models.TextField(
        null=True,
        blank=True,
        help_text="Optional free-text notes from the analyst.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="Timestamp when the decision was recorded.",
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "approval"
        ordering = ["-created_at"]
        verbose_name = "Approval"
        verbose_name_plural = "Approvals"

    def clean(self):
        """Enforce that rejections must include a reason of at least 10 characters."""
        from django.core.exceptions import ValidationError
        if self.decision == "rejected":
            if not self.reason or len(self.reason.strip()) < 10:
                raise ValidationError(
                    {"reason": "A rejection reason of at least 10 characters is required."}
                )

    def __str__(self) -> str:
        return f"Approval({self.decision}, record={self.normalized_record_id}, analyst={self.analyst})"
