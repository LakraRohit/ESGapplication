"""
QualityChecker — runs data quality checks on a batch of NormalizedRecords.

Checks performed:
1. Missing required fields (error)
2. Zero or negative quantity values (warning)
3. Statistical outliers — z-score > 3 (warning, requires ≥ 3 records)
4. Duplicate rows within the same upload (warning)

Returns a list of ReviewIssue dicts (not yet saved to DB).

Requirements: 5.1, 5.2, 5.3, 5.5, 5.6
"""
import statistics
from decimal import Decimal
from typing import Any


class QualityChecker:

    def run(self, normalized_records: list, raw_records_by_id: dict) -> list[dict[str, Any]]:
        """
        Run all quality checks on a list of NormalizedRecord instances.

        Args:
            normalized_records: list of NormalizedRecord model instances
            raw_records_by_id: dict mapping raw_record_id → RawRecord instance
                               (needed for duplicate detection)

        Returns:
            List of ReviewIssue field dicts (not yet saved).
        """
        issues = []
        issues += self._check_missing_fields(normalized_records)
        issues += self._check_suspicious_values(normalized_records)
        issues += self._check_statistical_outliers(normalized_records)
        issues += self._check_duplicate_rows(normalized_records, raw_records_by_id)
        return issues

    # ------------------------------------------------------------------
    # Individual checks
    # ------------------------------------------------------------------

    def _check_missing_fields(self, records: list) -> list[dict]:
        issues = []
        for record in records:
            if record.date is None:
                issues.append(self._make_issue(
                    record=record,
                    issue_type="missing_field",
                    severity="error",
                    field_name="date",
                    raw_value="",
                    description="Required field 'date' is missing or could not be parsed.",
                ))
            if record.quantity is None:
                issues.append(self._make_issue(
                    record=record,
                    issue_type="missing_field",
                    severity="error",
                    field_name="quantity",
                    raw_value="",
                    description="Required field 'quantity' is missing or could not be parsed.",
                ))
            if not record.site_location:
                issues.append(self._make_issue(
                    record=record,
                    issue_type="missing_field",
                    severity="error",
                    field_name="site_location",
                    raw_value="",
                    description="Required field 'site_location' (site/location identifier) is missing.",
                ))
        return issues

    def _check_suspicious_values(self, records: list) -> list[dict]:
        issues = []
        for record in records:
            if record.quantity is not None and record.quantity <= 0:
                issues.append(self._make_issue(
                    record=record,
                    issue_type="suspicious_value",
                    severity="warning",
                    field_name="quantity",
                    raw_value=str(record.quantity),
                    description=f"Quantity value {record.quantity} is zero or negative, which is suspicious.",
                ))
        return issues

    def _check_statistical_outliers(self, records: list) -> list[dict]:
        issues = []
        values = [
            float(r.quantity)
            for r in records
            if r.quantity is not None and r.quantity > 0
        ]
        if len(values) < 3:
            return issues  # Not enough data for meaningful outlier detection

        mean = statistics.mean(values)
        stdev = statistics.stdev(values)
        if stdev == 0:
            return issues  # All values identical — no outliers possible

        for record in records:
            if record.quantity is not None and record.quantity > 0:
                z_score = abs(float(record.quantity) - mean) / stdev
                if z_score > 3:
                    issues.append(self._make_issue(
                        record=record,
                        issue_type="statistical_outlier",
                        severity="warning",
                        field_name="quantity",
                        raw_value=str(record.quantity),
                        description=(
                            f"Quantity {record.quantity} is a statistical outlier "
                            f"(z-score={z_score:.2f}, mean={mean:.2f}, stdev={stdev:.2f})."
                        ),
                    ))
        return issues

    def _check_duplicate_rows(self, records: list, raw_records_by_id: dict) -> list[dict]:
        """
        Detect rows with identical raw_data within the same upload.
        The ReviewIssue is attached to the later-occurring record (higher row_index).
        """
        issues = []
        seen: dict[str, object] = {}  # fingerprint → first NormalizedRecord

        # Sort by row_index so we always flag the later occurrence
        sorted_records = sorted(
            records,
            key=lambda r: raw_records_by_id.get(r.raw_record_id, type("obj", (), {"row_index": 0})()).row_index
        )

        for record in sorted_records:
            raw = raw_records_by_id.get(record.raw_record_id)
            if raw is None:
                continue
            # Create a stable fingerprint from the raw data dict
            fingerprint = str(sorted(raw.raw_data.items()))
            if fingerprint in seen:
                issues.append(self._make_issue(
                    record=record,
                    issue_type="duplicate_row",
                    severity="warning",
                    field_name="row",
                    raw_value=str(raw.row_index),
                    description=(
                        f"Row {raw.row_index} is an exact duplicate of an earlier row in this upload."
                    ),
                ))
            else:
                seen[fingerprint] = record
        return issues

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    @staticmethod
    def _make_issue(
        record,
        issue_type: str,
        severity: str,
        field_name: str,
        raw_value: str,
        description: str,
    ) -> dict:
        return {
            "normalized_record_id": record.pk,
            "tenant_id": record.tenant_id,
            "issue_type": issue_type,
            "severity": severity,
            "field_name": field_name,
            "raw_value": raw_value[:1000] if raw_value else "",
            "description": description[:255],
            "status": "open",
        }
