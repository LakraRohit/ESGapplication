"""
IngestionPipeline — orchestrates the full CSV ingestion flow.

Steps:
  1. File validation (encoding, size, schema)
  2. Create Upload record (status=pending), log upload_created
  3. Set status=processing, bulk-create RawRecords
  4. Normalize each RawRecord → NormalizedRecord
  5. Run quality checks → ReviewIssues
  6. Bulk-create NormalizedRecords and ReviewIssues
  7. Set status=completed with summary counts, log normalization_completed

On any unhandled exception: set status=failed, store error_message.

Requirements: 2.2, 3.1, 3.3, 4.6, 4.7, 11.2, 11.3, 11.4
"""
import logging
import traceback

from apps.audit.service import AuditService
from apps.ingestion.models import NormalizedRecord, RawRecord, Upload
from apps.reviews.models import ReviewIssue

from .normalizers.base import NormalizerFactory
from .quality import QualityChecker
from .validators import ValidationError, run_all_validations

logger = logging.getLogger(__name__)


class IngestionPipeline:

    def run(self, file, source_type: str, tenant, uploader: str) -> Upload:
        """
        Run the full ingestion pipeline for an uploaded CSV file.

        Args:
            file:        The uploaded file object (Django InMemoryUploadedFile or similar).
            source_type: 'sap', 'utility', or 'travel'.
            tenant:      The Tenant instance for the uploading user.
            uploader:    Username of the authenticated user.

        Returns:
            The Upload instance (status='completed' or 'failed').

        Raises:
            ValidationError: if file validation fails (before Upload is created).
        """
        # ------------------------------------------------------------------
        # Step 1: File validation (raises ValidationError on failure)
        # ------------------------------------------------------------------
        rows = run_all_validations(file, source_type)

        # ------------------------------------------------------------------
        # Step 2: Create Upload record
        # ------------------------------------------------------------------
        upload = Upload.objects.create(
            tenant=tenant,
            source_type=source_type,
            filename=getattr(file, "name", "upload.csv"),
            status="pending",
            uploader=uploader,
        )
        AuditService.log(
            actor="system",
            action_type="upload_created",
            entity=upload,
            snapshot={
                "filename": upload.filename,
                "source_type": upload.source_type,
                "uploader": upload.uploader,
            },
            tenant=tenant,
        )

        # ------------------------------------------------------------------
        # Steps 3–7: Pipeline (wrapped in try/except for failure handling)
        # ------------------------------------------------------------------
        try:
            self._run_pipeline(upload, rows, source_type, tenant)
        except Exception as exc:
            logger.error(
                "Ingestion pipeline failed for upload %s: %s\n%s",
                upload.pk,
                exc,
                traceback.format_exc(),
            )
            upload.status = "failed"
            upload.error_message = str(exc)
            upload.save(update_fields=["status", "error_message", "updated_at"])

        return upload

    def _run_pipeline(self, upload: Upload, rows: list, source_type: str, tenant) -> None:
        # ------------------------------------------------------------------
        # Step 3: Set processing, bulk-create RawRecords
        # ------------------------------------------------------------------
        upload.status = "processing"
        upload.save(update_fields=["status", "updated_at"])

        raw_records = [
            RawRecord(
                upload=upload,
                tenant=tenant,
                row_index=i + 1,  # 1-based
                raw_data=dict(row),
            )
            for i, row in enumerate(rows)
        ]
        RawRecord.objects.bulk_create(raw_records)

        # Reload with PKs assigned
        raw_records = list(
            RawRecord.objects.filter(upload=upload).order_by("row_index")
        )
        raw_records_by_id = {r.pk: r for r in raw_records}

        # ------------------------------------------------------------------
        # Step 4: Normalize each RawRecord
        # ------------------------------------------------------------------
        normalizer = NormalizerFactory.get(source_type)
        normalized_data = []  # list of (raw_record, normalized_fields_dict)

        for raw_record in raw_records:
            try:
                fields = normalizer.normalize(raw_record)
            except Exception as exc:
                logger.warning(
                    "Normalization failed for raw_record %s (row %s): %s",
                    raw_record.pk,
                    raw_record.row_index,
                    exc,
                )
                fields = {
                    "source_type": source_type,
                    "normalization_status": "failed",
                    "date": None,
                    "quantity": None,
                    "quantity_unit": None,
                    "original_quantity": None,
                    "original_unit": None,
                    "co2e_kg": None,
                    "site_location": None,
                    "extra_fields": {},
                    "_issues": [{
                        "issue_type": "normalization_failure",
                        "severity": "error",
                        "field_name": None,
                        "raw_value": str(raw_record.raw_data)[:500],
                        "description": f"Normalization error: {exc}",
                    }],
                }
            normalized_data.append((raw_record, fields))

        # ------------------------------------------------------------------
        # Step 5: Bulk-create NormalizedRecords
        # ------------------------------------------------------------------
        normalized_instances = []
        inline_issues = []  # issues from normalizer (per-field)

        for raw_record, fields in normalized_data:
            per_record_issues = fields.pop("_issues", [])
            nr = NormalizedRecord(
                raw_record=raw_record,
                upload=upload,
                tenant=tenant,
                **fields,
            )
            normalized_instances.append(nr)
            inline_issues.append((raw_record, per_record_issues))

        NormalizedRecord.objects.bulk_create(normalized_instances)

        # Reload with PKs
        normalized_instances = list(
            NormalizedRecord.objects.filter(upload=upload).order_by("raw_record__row_index")
        )
        nr_by_raw_id = {nr.raw_record_id: nr for nr in normalized_instances}

        # ------------------------------------------------------------------
        # Step 6: Quality checks + collect all issues
        # ------------------------------------------------------------------
        checker = QualityChecker()
        quality_issues = checker.run(normalized_instances, raw_records_by_id)

        # Combine inline issues (from normalizer) with quality issues
        all_issue_dicts = []

        # Inline issues from normalizer — map via raw_record → normalized_record
        for raw_record, per_record_issues in inline_issues:
            nr = nr_by_raw_id.get(raw_record.pk)
            if nr is None:
                continue
            for issue in per_record_issues:
                all_issue_dicts.append({
                    "normalized_record_id": nr.pk,
                    "tenant_id": tenant.pk,
                    "issue_type": issue["issue_type"],
                    "severity": issue["severity"],
                    "field_name": issue.get("field_name"),
                    "raw_value": issue.get("raw_value", ""),
                    "description": issue.get("description", ""),
                    "status": "open",
                })

        # Quality checker issues (already have normalized_record_id)
        for issue in quality_issues:
            all_issue_dicts.append(issue)

        # Deduplicate: same (normalized_record_id, issue_type, field_name)
        seen_keys = set()
        deduped_issues = []
        for issue in all_issue_dicts:
            key = (issue["normalized_record_id"], issue["issue_type"], issue.get("field_name"))
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_issues.append(issue)

        review_issues = [
            ReviewIssue(**issue_dict)
            for issue_dict in deduped_issues
        ]
        ReviewIssue.objects.bulk_create(review_issues)

        # ------------------------------------------------------------------
        # Step 7: Mark upload completed with summary counts
        # ------------------------------------------------------------------
        normalized_count = sum(
            1 for nr in normalized_instances
            if nr.normalization_status != "failed"
        )
        issue_count = len(deduped_issues)

        upload.status = "completed"
        upload.row_count = len(raw_records)
        upload.normalized_count = normalized_count
        upload.issue_count = issue_count
        upload.save(update_fields=[
            "status", "row_count", "normalized_count", "issue_count", "updated_at"
        ])

        AuditService.log(
            actor="system",
            action_type="normalization_completed",
            entity=upload,
            snapshot={
                "row_count": upload.row_count,
                "normalized_count": upload.normalized_count,
                "issue_count": upload.issue_count,
            },
            tenant=tenant,
        )
