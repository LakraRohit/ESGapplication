"""
BaseNormalizer and NormalizerFactory.

Each source-type normalizer inherits from BaseNormalizer and implements
the normalize() method. NormalizerFactory dispatches to the correct
normalizer based on source_type.

Requirements: 4.1, 4.2, 4.3, 4.5
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

DATE_FORMATS = [
    "%Y-%m-%d",    # ISO 8601 — canonical, no conversion needed
    "%m/%d/%Y",    # US format: 01/15/2024
    "%d/%m/%Y",    # European format: 15/01/2024
    "%d-%b-%Y",    # DD-Mon-YYYY: 15-Jan-2024
    "%d-%B-%Y",    # DD-Month-YYYY: 15-January-2024
    "%Y/%m/%d",    # ISO variant: 2024/01/15
    "%d.%m.%Y",    # European dot: 15.01.2024
    "%m-%d-%Y",    # US dash: 01-15-2024
]


def parse_date(raw: str) -> tuple[Optional[date], Optional[str], bool]:
    """
    Attempt to parse a date string using known formats.

    Returns:
        (parsed_date, original_string_if_converted, was_converted)
        - parsed_date: date object or None if unparseable
        - original_string_if_converted: the raw string if conversion occurred, else None
        - was_converted: True if the date was not already ISO 8601
    """
    if not raw or not raw.strip():
        return None, None, False

    raw = raw.strip()

    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(raw, fmt).date()
            was_converted = fmt != "%Y-%m-%d"
            original = raw if was_converted else None
            return parsed, original, was_converted
        except ValueError:
            continue

    return None, raw, False


def parse_decimal(raw: str) -> Optional[Decimal]:
    """Parse a string to Decimal, returning None on failure."""
    if not raw or not raw.strip():
        return None
    try:
        # Remove common formatting characters
        cleaned = re.sub(r"[,\s]", "", raw.strip())
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


class BaseNormalizer:
    """
    Abstract base class for source-type normalizers.

    Subclasses must implement normalize() and declare source_type.
    """

    source_type: str = ""

    def normalize(self, raw_record) -> dict:
        """
        Normalize a RawRecord into a dict of NormalizedRecord field values.

        Returns a dict with all NormalizedRecord fields populated.
        Does NOT save to the database — the pipeline runner handles that.
        """
        raise NotImplementedError


class NormalizerFactory:
    """Dispatches to the correct normalizer based on source_type."""

    @staticmethod
    def get(source_type: str) -> BaseNormalizer:
        from .sap import SAPNormalizer
        from .travel import TravelNormalizer
        from .utility import UtilityNormalizer

        mapping = {
            "sap": SAPNormalizer,
            "utility": UtilityNormalizer,
            "travel": TravelNormalizer,
        }
        cls = mapping.get(source_type)
        if cls is None:
            raise ValueError(f"No normalizer for source_type '{source_type}'")
        return cls()
