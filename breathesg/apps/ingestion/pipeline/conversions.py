"""
Unit conversion factors and emission factors used by the normalization pipeline.

All conversions are exact and deterministic. Both the converted value and the
original value+unit are stored on NormalizedRecord for full traceability.

Sources:
- Unit conversions: NIST / standard SI definitions
- Emission factors: UK DESNZ/BEIS Greenhouse Gas Conversion Factors 2023
  https://www.gov.uk/government/publications/greenhouse-gas-reporting-conversion-factors-2023

Requirements: 4.4
"""
from decimal import Decimal
from typing import Optional, Tuple


# ---------------------------------------------------------------------------
# Unit conversion factors
# ---------------------------------------------------------------------------

# Maps (from_unit_lowercase, to_unit_lowercase) → multiplication factor
UNIT_CONVERSIONS: dict[tuple[str, str], Decimal] = {
    ("gallons", "liters"): Decimal("3.78541"),
    ("gallon", "liters"): Decimal("3.78541"),
    ("gal", "liters"): Decimal("3.78541"),
    ("mwh", "kwh"): Decimal("1000"),
    ("miles", "km"): Decimal("1.60934"),
    ("mile", "km"): Decimal("1.60934"),
    ("mi", "km"): Decimal("1.60934"),
}

# Canonical units per source type
CANONICAL_UNITS: dict[str, str] = {
    "sap": "liters",
    "utility": "kwh",
    "travel": "km",
}


def convert_unit(
    value: Decimal,
    from_unit: str,
    to_unit: str,
) -> Tuple[Decimal, bool]:
    """
    Convert a value from one unit to another.

    Returns:
        (converted_value, was_converted)
        was_converted is False if from_unit already equals to_unit (no conversion needed).

    Raises:
        ValueError: if no conversion is defined for the (from_unit, to_unit) pair.
    """
    from_lower = from_unit.strip().lower()
    to_lower = to_unit.strip().lower()

    if from_lower == to_lower:
        return value, False

    key = (from_lower, to_lower)
    factor = UNIT_CONVERSIONS.get(key)
    if factor is None:
        raise ValueError(
            f"No unit conversion defined from '{from_unit}' to '{to_unit}'. "
            f"Supported conversions: {list(UNIT_CONVERSIONS.keys())}"
        )
    return value * factor, True


# ---------------------------------------------------------------------------
# Emission factors (kg CO2e per canonical unit)
# ---------------------------------------------------------------------------

# Maps (source_type, subtype_lowercase) → kg CO2e per canonical unit
EMISSION_FACTORS: dict[tuple[str, str], Decimal] = {
    # SAP fuel types — kg CO2e per liter
    ("sap", "diesel"): Decimal("2.68"),
    ("sap", "petrol"): Decimal("2.31"),
    ("sap", "gasoline"): Decimal("2.31"),  # alias for petrol
    ("sap", "gas"): Decimal("2.31"),       # alias for petrol/gasoline
    # Utility electricity — kg CO2e per kWh (UK grid average 2023)
    ("utility", "grid_uk"): Decimal("0.233"),
    ("utility", "electricity"): Decimal("0.233"),
    ("utility", "grid"): Decimal("0.233"),
    # Corporate travel — kg CO2e per km
    ("travel", "air"): Decimal("0.255"),
    ("travel", "flight"): Decimal("0.255"),
    ("travel", "plane"): Decimal("0.255"),
    ("travel", "rail"): Decimal("0.041"),
    ("travel", "train"): Decimal("0.041"),
    ("travel", "car"): Decimal("0.171"),
    ("travel", "road"): Decimal("0.171"),
    ("travel", "bus"): Decimal("0.089"),
}


def calculate_co2e(
    source_type: str,
    subtype: str,
    quantity: Decimal,
) -> Optional[Decimal]:
    """
    Calculate CO2-equivalent emissions in kilograms.

    Args:
        source_type: 'sap', 'utility', or 'travel'
        subtype:     fuel type (sap), supplier type (utility), or transport mode (travel)
        quantity:    quantity in the canonical unit for this source type

    Returns:
        CO2e in kg as a Decimal, or None if the subtype is unrecognised.
    """
    key = (source_type.lower(), subtype.strip().lower())
    factor = EMISSION_FACTORS.get(key)
    if factor is None:
        return None
    return quantity * factor
