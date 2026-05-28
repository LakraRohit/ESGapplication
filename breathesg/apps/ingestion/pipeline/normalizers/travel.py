"""
TravelNormalizer — normalizes corporate travel export CSV rows.

Expected columns: date, traveler_id, origin, destination, transport_mode, distance, distance_unit

Canonical output:
- date: ISO 8601 date
- quantity: km (distance)
- quantity_unit: "km"
- co2e_kg: kg CO2e (using transport mode emission factor)
- site_location: "origin → destination"
- extra_fields: {traveler_id, transport_mode, origin, destination, original_date (if converted)}

Requirements: 4.3, 4.4, 4.5, 4.6
"""
from decimal import Decimal
from typing import Optional

from ..conversions import CANONICAL_UNITS, calculate_co2e, convert_unit
from .base import BaseNormalizer, parse_date, parse_decimal

RECOGNISED_TRANSPORT_MODES = {
    "air", "flight", "plane",
    "rail", "train",
    "car", "road",
    "bus",
}


class TravelNormalizer(BaseNormalizer):
    source_type = "travel"

    def normalize(self, raw_record) -> dict:
        row: dict = raw_record.raw_data
        issues = []
        warnings = []
        failed = False
        extra_fields = {}

        # --- Date ---
        raw_date = row.get("date", "").strip()
        parsed_date, original_date_str, date_converted = parse_date(raw_date)
        if parsed_date is None:
            failed = True
            issues.append({
                "issue_type": "malformed_date",
                "severity": "error",
                "field_name": "date",
                "raw_value": raw_date,
                "description": f"Date '{raw_date}' could not be parsed into any recognised format.",
            })
        elif date_converted:
            extra_fields["original_date"] = original_date_str
            warnings.append("date_converted")

        # --- Distance & unit ---
        raw_distance = row.get("distance", "").strip()
        raw_unit = row.get("distance_unit", "").strip()
        quantity = parse_decimal(raw_distance)
        original_quantity: Optional[Decimal] = None
        original_unit: Optional[str] = None

        if quantity is None:
            failed = True
            issues.append({
                "issue_type": "missing_field",
                "severity": "error",
                "field_name": "quantity",
                "raw_value": raw_distance,
                "description": "Required field 'distance' is missing or not a valid number.",
            })
        else:
            canonical_unit = CANONICAL_UNITS["travel"]  # "km"
            try:
                converted_qty, was_converted = convert_unit(quantity, raw_unit, canonical_unit)
                if was_converted:
                    original_quantity = quantity
                    original_unit = raw_unit
                    quantity = converted_qty
                    warnings.append("unit_converted")
            except ValueError:
                failed = True
                issues.append({
                    "issue_type": "normalization_failure",
                    "severity": "error",
                    "field_name": "distance_unit",
                    "raw_value": raw_unit,
                    "description": f"Unrecognised unit '{raw_unit}' for travel source. Expected: km, miles.",
                })
                quantity = None

        # --- Transport mode ---
        transport_mode = row.get("transport_mode", "").strip().lower()
        if transport_mode not in RECOGNISED_TRANSPORT_MODES:
            issues.append({
                "issue_type": "suspicious_value",
                "severity": "warning",
                "field_name": "transport_mode",
                "raw_value": transport_mode,
                "description": f"Unrecognised transport mode '{transport_mode}'. CO2e may be inaccurate.",
            })
            warnings.append("unknown_transport_mode")

        # --- CO2e ---
        co2e_kg = None
        if quantity is not None and transport_mode:
            co2e_kg = calculate_co2e("travel", transport_mode, quantity)

        # --- Origin / Destination ---
        origin = row.get("origin", "").strip()
        destination = row.get("destination", "").strip()
        if not destination:
            issues.append({
                "issue_type": "missing_field",
                "severity": "error",
                "field_name": "destination",
                "raw_value": "",
                "description": "Required field 'destination' is missing or empty.",
            })
        site_location = f"{origin} → {destination}".strip(" →") or None

        # --- Traveler ID (anonymised — store as-is) ---
        traveler_id = row.get("traveler_id", "").strip()

        # --- Extra fields ---
        extra_fields["traveler_id"] = traveler_id
        extra_fields["transport_mode"] = row.get("transport_mode", "").strip()
        extra_fields["origin"] = origin
        extra_fields["destination"] = destination

        # --- Normalization status ---
        if failed:
            normalization_status = "failed"
        elif warnings:
            normalization_status = "normalized_with_warnings"
        else:
            normalization_status = "clean"

        return {
            "source_type": "travel",
            "normalization_status": normalization_status,
            "date": parsed_date,
            "quantity": quantity,
            "quantity_unit": "km" if quantity is not None else None,
            "original_quantity": original_quantity,
            "original_unit": original_unit,
            "co2e_kg": co2e_kg,
            "site_location": site_location,
            "extra_fields": extra_fields,
            "_issues": issues,
        }
