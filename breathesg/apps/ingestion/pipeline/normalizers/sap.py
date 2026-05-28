"""
SAPNormalizer — normalizes SAP fuel export CSV rows.

Expected columns: date, fuel_type, quantity, quantity_unit, site_id, cost_center

Canonical output:
- date: ISO 8601 date
- quantity: liters
- quantity_unit: "liters"
- co2e_kg: kg CO2e (using fuel type emission factor)
- site_location: from site_id column
- extra_fields: {fuel_type, cost_center, original_date (if converted)}

Requirements: 4.1, 4.4, 4.5, 4.6, 4.7
"""
from decimal import Decimal
from typing import Optional

from ..conversions import CANONICAL_UNITS, calculate_co2e, convert_unit
from .base import BaseNormalizer, parse_date, parse_decimal


class SAPNormalizer(BaseNormalizer):
    source_type = "sap"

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

        # --- Quantity & unit ---
        raw_quantity = row.get("quantity", "").strip()
        raw_unit = row.get("quantity_unit", "").strip()
        quantity = parse_decimal(raw_quantity)
        original_quantity: Optional[Decimal] = None
        original_unit: Optional[str] = None

        if quantity is None:
            failed = True
            issues.append({
                "issue_type": "missing_field",
                "severity": "error",
                "field_name": "quantity",
                "raw_value": raw_quantity,
                "description": "Required field 'quantity' is missing or not a valid number.",
            })
        else:
            canonical_unit = CANONICAL_UNITS["sap"]  # "liters"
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
                    "field_name": "quantity_unit",
                    "raw_value": raw_unit,
                    "description": f"Unrecognised unit '{raw_unit}' for SAP fuel source. Expected: liters, gallons.",
                })
                quantity = None

        # --- CO2e ---
        fuel_type = row.get("fuel_type", "").strip().lower()
        co2e_kg = None
        if quantity is not None and fuel_type:
            co2e_kg = calculate_co2e("sap", fuel_type, quantity)
            if co2e_kg is None:
                warnings.append("unknown_fuel_type")
                issues.append({
                    "issue_type": "suspicious_value",
                    "severity": "warning",
                    "field_name": "fuel_type",
                    "raw_value": fuel_type,
                    "description": f"Unrecognised fuel type '{fuel_type}'. CO2e could not be calculated.",
                })

        # --- Site location ---
        site_location = row.get("site_id", "").strip() or None
        if not site_location:
            issues.append({
                "issue_type": "missing_field",
                "severity": "error",
                "field_name": "site_location",
                "raw_value": "",
                "description": "Required field 'site_id' is missing or empty.",
            })

        # --- Extra fields ---
        extra_fields["fuel_type"] = row.get("fuel_type", "").strip()
        extra_fields["cost_center"] = row.get("cost_center", "").strip()

        # --- Normalization status ---
        if failed:
            normalization_status = "failed"
        elif warnings:
            normalization_status = "normalized_with_warnings"
        else:
            normalization_status = "clean"

        return {
            "source_type": "sap",
            "normalization_status": normalization_status,
            "date": parsed_date,
            "quantity": quantity,
            "quantity_unit": "liters" if quantity is not None else None,
            "original_quantity": original_quantity,
            "original_unit": original_unit,
            "co2e_kg": co2e_kg,
            "site_location": site_location,
            "extra_fields": extra_fields,
            "_issues": issues,
        }
