"""
File validation functions for the ingestion pipeline.

All validation runs before any database writes. Failures return structured
error dicts that the upload view converts to HTTP 400/422 responses.

Requirements: 2.3, 2.4, 2.5
"""
import csv
import io
from typing import Any

# Required columns per source type
REQUIRED_COLUMNS: dict[str, list[str]] = {
    "sap": ["date", "fuel_type", "quantity", "quantity_unit", "site_id", "cost_center"],
    "utility": ["date", "meter_id", "quantity", "quantity_unit", "location", "supplier"],
    "travel": ["date", "traveler_id", "origin", "destination", "transport_mode", "distance", "distance_unit"],
}

MAX_FILE_SIZE_BYTES = 52_428_800  # 50 MB


class ValidationError(Exception):
    """Raised when file validation fails. Carries an error code and message."""

    def __init__(self, code: str, message: str, status: int = 400):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


def validate_size(file) -> None:
    """Reject files larger than 50 MB."""
    file.seek(0, 2)  # seek to end
    size = file.tell()
    file.seek(0)
    if size > MAX_FILE_SIZE_BYTES:
        raise ValidationError(
            code="file_too_large",
            message=f"File size {size:,} bytes exceeds the 50 MB limit ({MAX_FILE_SIZE_BYTES:,} bytes).",
        )


def validate_encoding(file) -> str:
    """
    Decode the entire file as UTF-8. Returns the decoded text content.
    Raises ValidationError on UnicodeDecodeError.
    """
    raw = file.read()
    file.seek(0)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            code="invalid_encoding",
            message=f"The uploaded file is not valid UTF-8 encoded text. {exc}",
        )


def validate_csv_parse(text_content: str) -> list[dict[str, Any]]:
    """
    Parse the CSV text content. Returns a list of row dicts.
    Raises ValidationError if the content cannot be parsed as CSV.
    """
    try:
        reader = csv.DictReader(io.StringIO(text_content))
        rows = list(reader)
        return rows
    except csv.Error as exc:
        raise ValidationError(
            code="invalid_csv",
            message=f"The file could not be parsed as a CSV: {exc}",
            status=422,
        )


def validate_row_count(rows: list[dict]) -> None:
    """Reject files with zero data rows (empty or header-only)."""
    if not rows:
        raise ValidationError(
            code="empty_file",
            message="The uploaded file contains no data rows.",
        )


def validate_schema(rows: list[dict], source_type: str) -> None:
    """
    Check that the CSV contains all required columns for the declared source type.
    Column matching is case-insensitive and strips whitespace.
    """
    required = REQUIRED_COLUMNS.get(source_type, [])
    if not required:
        raise ValidationError(
            code="unknown_source_type",
            message=f"Unknown source type '{source_type}'. Expected: sap, utility, travel.",
        )

    if not rows:
        return

    actual_columns = {col.strip().lower() for col in rows[0].keys()}
    missing = [col for col in required if col.lower() not in actual_columns]

    if missing:
        raise ValidationError(
            code="missing_columns",
            message=f"Required columns missing for '{source_type}' source: {', '.join(missing)}",
        )


def run_all_validations(file, source_type: str) -> list[dict[str, Any]]:
    """
    Run all file validations in order. Returns parsed rows on success.
    Raises ValidationError on the first failure encountered.
    """
    validate_size(file)
    text_content = validate_encoding(file)
    rows = validate_csv_parse(text_content)
    validate_row_count(rows)
    validate_schema(rows, source_type)
    return rows
