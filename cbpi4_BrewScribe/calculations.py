"""Explicit-unit brewing math; none of these functions operate equipment."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Optional

from .clocks import elapsed_seconds

LITERS_PER_US_GALLON = 3.785411784


def refractometer_estimate(
    raw_brix, wort_correction_factor=None, temperature=None, temperature_unit=None,
    calibration_temperature=None, temperature_compensation="unknown", atc_range_confirmed=False,
):
    """Unfermented wort only; never invent an instrument temperature curve."""
    brix = _number(raw_brix, "Brix")
    if brix > 40:
        raise ValueError("This SG estimate supports 0 to 40 Brix; keep higher readings as raw data")
    if temperature_compensation not in {"unknown", "yes", "no"} or not isinstance(atc_range_confirmed, bool):
        raise ValueError("Confirm the refractometer temperature-compensation setting")
    factor = None if wort_correction_factor is None else _positive(wort_correction_factor, "Wort correction factor")
    corrected = brix / factor if factor is not None else brix
    if not math.isfinite(corrected) or not 0 <= corrected <= 40:
        raise ValueError("Wort-corrected Brix must be between 0 and 40")

    def celsius(value):
        if temperature_unit not in {"c", "f"}:
            raise ValueError("Sample and calibration temperatures need Celsius or Fahrenheit")
        value = _number(value, "Temperature", -273.15 if temperature_unit == "c" else -459.67)
        return value if temperature_unit == "c" else (value - 32) * 5 / 9

    sample = None if temperature is None else celsius(temperature)
    calibration = None if calibration_temperature is None else celsius(calibration_temperature)
    warnings = []
    if factor is None:
        warnings.append("No measured wort correction factor supplied: this is an uncorrected sugar-solution SG estimate.")
    if temperature_compensation == "yes" and atc_range_confirmed:
        status = "atc_confirmed"
    elif sample is not None and calibration is not None and abs(sample - calibration) <= 0.1:
        status = "at_calibration_temperature"
    elif sample is not None and calibration is not None:
        status = "needs_instrument_correction"
        warnings.append("Sample/prism temperature differs from calibration temperature. Cool to calibration temperature or use the meter's correction guidance; no generic adjustment was applied.")
    else:
        status = "needs_temperature"
        warnings.append("Confirm automatic temperature compensation and its rated conditions, or enter equalized sample/prism and calibration temperatures.")
    return {
        "method": "unfermented_brix_to_sg_v1",
        "estimated_sg": 1 + corrected / (258.6 - (corrected / 258.2) * 227.1),
        "corrected_brix": corrected, "wort_correction_factor": factor,
        "temperature_status": status,
        "suitable_for_advice": factor is not None and status in {"atc_confirmed", "at_calibration_temperature"},
        "warnings": warnings,
        "assumptions": "Unfermented wort, a calibrated meter, and an equalized sample/prism. Wort factor means displayed Brix divided by reference Brix. No alcohol or generic temperature correction.",
    }


def refractometer_from_entry(data):
    return refractometer_estimate(
        data["value"], **{key: data[key] for key in (
            "wort_correction_factor", "temperature", "temperature_unit", "calibration_temperature",
            "temperature_compensation", "atc_range_confirmed",
        ) if key in data}
    )


def _number(value: float, name: str, minimum: float = 0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    try:
        value = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} is outside the supported numeric range") from error
    if not math.isfinite(value) or value < minimum:
        raise ValueError(f"{name} must be finite and at least {minimum}")
    return value


def _positive(value: float, name: str) -> float:
    value = _number(value, name)
    if value == 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _sg(value: float) -> float:
    value = _number(value, "Specific gravity", 1)
    if value > 1.5:
        raise ValueError("Enter specific gravity as a decimal, for example 1.050")
    return value


def _unit(unit: str) -> str:
    if unit not in {"us_gal", "l"}:
        raise ValueError("Volume unit must be us_gal or l")
    return unit


def _gallons(volume: float, unit: str) -> float:
    _unit(unit)
    volume = _number(volume, "Volume")
    return volume if unit == "us_gal" else volume / LITERS_PER_US_GALLON


@dataclass(frozen=True)
class FlowEstimate:
    volume_unit: str
    rate_per_minute: float
    minutes_to_target: Optional[float]


def flow_estimate(
    previous_volume: float,
    current_volume: float,
    elapsed_minutes: float,
    unit: str,
    target_volume: Optional[float] = None,
) -> FlowEstimate:
    """Both readings must use the same vessel, unit, and temperature basis."""
    _unit(unit)
    previous = _number(previous_volume, "Previous volume")
    current = _number(current_volume, "Current volume")
    elapsed = _positive(elapsed_minutes, "Elapsed minutes")
    rate = _number((current - previous) / elapsed, "Calculated flow rate", -math.inf)
    remaining = None
    if target_volume is not None:
        delta = _number(target_volume, "Target volume") - current
        if delta == 0:
            remaining = 0.0
        elif rate != 0 and delta / rate > 0:
            remaining = _number(delta / rate, "Calculated time to target")
    return FlowEstimate(unit, rate, remaining)


def flow_from_timed_readings(
    previous_volume: float,
    current_volume: float,
    previous_clock: dict,
    current_clock: dict,
    unit: str,
    target_volume: Optional[float] = None,
) -> FlowEstimate:
    return flow_estimate(
        previous_volume, current_volume,
        elapsed_seconds(previous_clock, current_clock) / 60,
        unit, target_volume,
    )


def gravity_points(volume: float, sg: float, unit: str) -> float:
    """Extract points in US gallon-points, using corrected SG and volume."""
    return _number(
        _gallons(volume, unit) * (_sg(sg) - 1) * 1000, "Calculated extract points"
    )


def grain_potential(grain_bill: Iterable[tuple[float, float]]) -> float:
    """Total potential from (weight_lb, yield_points_per_lb_per_gallon) pairs."""
    total = 0.0
    for weight_lb, yield_ppg in grain_bill:
        total += _positive(weight_lb, "Grain weight in pounds") * _positive(
            yield_ppg, "Grain potential in points per pound per gallon"
        )
    return _positive(total, "Total grain potential")


def efficiency_percent(collected_points: float, potential_points: float) -> float:
    """Values above 100 are left visible so callers can flag suspect inputs."""
    return _number(
        _number(collected_points, "Collected extract points")
        / _positive(potential_points, "Potential extract points") * 100,
        "Calculated efficiency",
    )


def dilution_water(volume: float, sg: float, target_sg: float, unit: str) -> float:
    """Water to add, in the supplied volume unit; assumes no extract loss."""
    _unit(unit)
    volume = _positive(volume, "Volume")
    sg, target_sg = _sg(sg), _sg(target_sg)
    if target_sg <= 1 or target_sg > sg:
        raise ValueError("A dilution target must be above 1.000 and no higher than the reading")
    return _number(
        volume * (sg - target_sg) / (target_sg - 1), "Calculated water addition"
    )


def boil_off_required(volume: float, sg: float, target_sg: float, unit: str) -> float:
    """Volume to boil off, in the supplied unit; assumes no extract loss."""
    _unit(unit)
    volume = _positive(volume, "Volume")
    sg, target_sg = _sg(sg), _sg(target_sg)
    if sg <= 1 or target_sg < sg:
        raise ValueError("A boil-off target must be at least the reading, which must exceed 1.000")
    return _number(
        volume * (target_sg - sg) / (target_sg - 1), "Calculated boil-off volume"
    )


def dry_extract_pounds(
    final_volume: float, sg: float, target_sg: float, yield_ppg: float, unit: str
) -> float:
    """DME pounds at a fixed final volume, with the product's yield supplied."""
    gallons = _positive(_gallons(final_volume, unit), "Final volume")
    sg, target_sg = _sg(sg), _sg(target_sg)
    if target_sg < sg:
        raise ValueError("Adding extract cannot reduce specific gravity")
    return _number(
        gallons * (target_sg - sg) / _positive(yield_ppg, "DME yield") * 1000,
        "Calculated DME mass",
    )
