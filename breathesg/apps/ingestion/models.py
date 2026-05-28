"""
Models for the ingestion app.

Defines Upload and RawRecord — the two immutable entry-point models for
the ESG data ingestion pipeline.

Immutability note for RawRecord:
    No UPDATE or DELETE should ever be issued against the raw_record table.
    The application layer enforces this invariant; the pipeline only ever
    calls RawRecord.objects.bulk_create() and never .save() / .delete() on
    existing instances.
"""
import uuid

from django.db import models

from apps.tenants.managers import TenantScopedManager


class Upload(models.Model):
    """
    Represents a single CSV file upload submitted by an authenticated user.

    Tracks the lifecycle of an ingestion job from 'pending' through
    'processing' to 'completed' or 'failed'.  All downstream records
    (RawRecord, NormalizedRecord) reference this model.

    Requirements: 2.2, 11.1
    """

    SOURCE_TYPE_CHOICES = [
        ("sap", "SAP Fuel"),
        ("utility", "Utility Electricity"),
        ("travel", "Corporate Travel"),
    ]

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="uploads",
        help_text="Tenant that owns this upload.",
    )
    source_type = models.CharField(
        max_length=20,
        choices=SOURCE_TYPE_CHOICES,
        null=False,
        blank=False,
        help_text="Data source category: sap, utility, or travel.",
    )
    filename = models.CharField(
        max_length=500,
        null=False,
        blank=False,
        help_text="Original filename as submitted by the uploader.",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
        null=False,
        blank=False,
        help_text="Current pipeline status of this upload.",
    )
    uploader = models.CharField(
        max_length=255,
        null=False,
        blank=False,
        help_text="Username of the authenticated user who submitted the file.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="Timestamp when the upload was first submitted.",
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        help_text="Timestamp of the most recent status change.",
    )
    row_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Total number of data rows in the CSV (set on completion).",
    )
    normalized_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Number of rows successfully normalised (set on completion).",
    )
    issue_count = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Number of ReviewIssues raised during ingestion (set on completion).",
    )
    error_message = models.TextField(
        null=True,
        blank=True,
        help_text="Human-readable error description; only set when status='failed'.",
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "upload"
        ordering = ["-created_at"]
        verbose_name = "Upload"
        verbose_name_plural = "Uploads"

    def __str__(self) -> str:
        return f"{self.filename} ({self.source_type}) — {self.status}"


class RawRecord(models.Model):
    """
    Immutable verbatim copy of a single CSV row, keyed by column header.

    Written once during ingestion via bulk_create; never updated or deleted.
    The application layer enforces this invariant — no UPDATE or DELETE
    should ever be issued against the raw_record table.

    Each RawRecord is linked to its parent Upload and to the Tenant for
    fast tenant-scoped queries without joining through Upload.

    Requirements: 3.1, 3.3, 3.4
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    upload = models.ForeignKey(
        "ingestion.Upload",
        on_delete=models.CASCADE,
        related_name="raw_records",
        help_text="The Upload job that produced this record.",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="raw_records",
        help_text="Denormalised tenant reference for fast tenant-scoped queries.",
    )
    row_index = models.PositiveIntegerField(
        help_text="1-based row number of this record within the source CSV file.",
    )
    raw_data = models.JSONField(
        help_text="Verbatim column values from the CSV row, keyed by column header.",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        help_text="Timestamp when this record was written during ingestion.",
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "raw_record"
        unique_together = [("upload", "row_index")]
        ordering = ["upload", "row_index"]
        verbose_name = "Raw Record"
        verbose_name_plural = "Raw Records"

    def __str__(self) -> str:
        return f"RawRecord(upload={self.upload_id}, row={self.row_index})"


class NormalizedRecord(models.Model):
    """
    A structured, unit-normalized representation of a RawRecord.

    Produced by the ingestion pipeline from a RawRecord. Carries canonical
    field values (date in ISO 8601, quantity in canonical unit, CO2e in kg)
    plus the original values when unit conversion was applied.

    The approval_status field drives the analyst review workflow:
    pending → approved/rejected → locked (one-way, no unlock).

    Requirements: 4.1, 4.2, 4.3, 4.4, 4.6
    """

    SOURCE_TYPE_CHOICES = Upload.SOURCE_TYPE_CHOICES

    NORMALIZATION_STATUS_CHOICES = [
        ("clean", "Clean"),
        ("normalized_with_warnings", "Normalized with Warnings"),
        ("failed", "Failed"),
    ]

    APPROVAL_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("locked", "Locked"),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    raw_record = models.ForeignKey(
        "ingestion.RawRecord",
        on_delete=models.CASCADE,
        related_name="normalized_records",
        help_text="The source RawRecord this was produced from.",
    )
    upload = models.ForeignKey(
        "ingestion.Upload",
        on_delete=models.CASCADE,
        related_name="normalized_records",
        help_text="Denormalised upload reference for fast filtering.",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="normalized_records",
        help_text="Denormalised tenant reference for fast tenant-scoped queries.",
    )
    source_type = models.CharField(
        max_length=20,
        choices=SOURCE_TYPE_CHOICES,
        help_text="Data source type: sap, utility, or travel.",
    )
    normalization_status = models.CharField(
        max_length=30,
        choices=NORMALIZATION_STATUS_CHOICES,
        help_text="Result of the normalization pipeline for this record.",
    )
    approval_status = models.CharField(
        max_length=20,
        choices=APPROVAL_STATUS_CHOICES,
        default="pending",
        help_text="Current analyst review status.",
    )
    date = models.DateField(
        null=True,
        blank=True,
        help_text="Canonical ISO 8601 date parsed from the source record.",
    )
    quantity = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Quantity in the canonical unit for this source type.",
    )
    quantity_unit = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        help_text="Canonical unit label (e.g. liters, kWh, km).",
    )
    original_quantity = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Pre-conversion quantity value (null if already in canonical unit).",
    )
    original_unit = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        help_text="Pre-conversion unit label (null if already in canonical unit).",
    )
    co2e_kg = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="CO2-equivalent estimate in kilograms.",
    )
    site_location = models.CharField(
        max_length=500,
        null=True,
        blank=True,
        help_text="Site or location identifier for this record.",
    )
    extra_fields = models.JSONField(
        default=dict,
        help_text="Source-specific fields (fuel_type, meter_id, traveler_id, etc.).",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
    )
    updated_at = models.DateTimeField(
        auto_now=True,
    )

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        db_table = "normalized_record"
        ordering = ["-created_at"]
        verbose_name = "Normalized Record"
        verbose_name_plural = "Normalized Records"

    def clean(self):
        """
        Enforce the original_quantity/original_unit pair constraint:
        both must be set together or both must be null.
        """
        from django.core.exceptions import ValidationError
        if (self.original_quantity is None) != (self.original_unit is None):
            raise ValidationError(
                "original_quantity and original_unit must both be set or both be null."
            )

    def __str__(self) -> str:
        return (
            f"NormalizedRecord({self.source_type}, {self.date}, "
            f"{self.quantity} {self.quantity_unit}, {self.approval_status})"
        )
