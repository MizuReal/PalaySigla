"""Schema tests for the sensor-fusion serving contract."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.ml.sensor.constants import CLASS_LABELS, CLASS_NAMES
from app.models.sensor import SensorPredictionPayload, SensorReadings

VALID_READINGS = {
    "mass_1000g": 27.0,
    "bulk_density_g_ml": 0.58,
    "moisture_pct": 13.8,
    "color_l": 62.0,
    "color_a": 3.0,
    "color_b": 18.0,
    "gas_index": 0.5,
    "temperature_c": 29.0,
    "rh_pct": 65.0,
}


def test_sensor_readings_accept_optional_dimensions_omitted() -> None:
    readings = SensorReadings(**VALID_READINGS)

    assert readings.length_mm is None
    assert readings.with_defaults()["length_mm"] == 7.1
    assert readings.with_defaults()["width_mm"] == 2.2
    assert readings.with_defaults()["thickness_mm"] == 1.9


def test_sensor_readings_reject_out_of_range_value() -> None:
    with pytest.raises(ValidationError, match="moisture_pct"):
        SensorReadings(**{**VALID_READINGS, "moisture_pct": 100.0})


def test_sensor_readings_reject_unknown_field() -> None:
    with pytest.raises(ValidationError):
        SensorReadings(**{**VALID_READINGS, "unknown": 1.0})


def test_prediction_payload_accepts_the_eight_variety_contract() -> None:
    others = 0.2 / (len(CLASS_NAMES) - 1)
    payload = SensorPredictionPayload(
        model_version="sensor-fusion-v2",
        top_class="RC222",
        top_label=CLASS_LABELS["RC222"],
        confidence=0.8,
        probabilities={
            name: (0.8 if name == "RC222" else others) for name in CLASS_NAMES
        },
        needs_review=False,
    )

    assert payload.top_class == "RC222"
    assert payload.needs_review is False


def test_prediction_payload_rejects_wrong_probability_keys() -> None:
    with pytest.raises(ValidationError, match="eight variety keys"):
        SensorPredictionPayload(
            model_version="sensor-fusion-v2",
            top_class="RC222",
            top_label=CLASS_LABELS["RC222"],
            confidence=0.8,
            probabilities={"RC222": 1.0},
            needs_review=False,
        )
