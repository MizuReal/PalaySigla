"""Pydantic schemas for the numerical multimodal assessment.

Sensor readings are validated before they reach the fusion model. Optional
dimensions may be omitted; the model uses the training defaults for those three
fields.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ml.sensor.constants import (
    CLASS_LABELS,
    CLASS_NAMES,
    NUM_CLASSES,
    SENSOR_DEFAULTS,
    SENSOR_RANGES,
)


class SensorReadings(BaseModel):
    """One sample's hardware readings, with explicit physical ranges."""

    model_config = ConfigDict(extra="forbid")

    mass_1000g: float = Field(description="Mass of 1,000 filled paddy grains in grams.")
    bulk_density_g_ml: float = Field(description="Bulk density in g/mL.")
    moisture_pct: float = Field(description="Grain moisture in % wet basis.")
    color_l: float = Field(description="Husk CIE L* lightness.")
    color_a: float = Field(description="Husk CIE a* red-green axis.")
    color_b: float = Field(description="Husk CIE b* yellow-blue axis.")
    gas_index: float = Field(description="Baseline-corrected VOC/CO2 index.")
    temperature_c: float = Field(description="Sample temperature in degrees Celsius.")
    rh_pct: float = Field(description="Relative humidity in percent.")
    length_mm: float | None = Field(
        default=None, description="Mean paddy grain length."
    )
    width_mm: float | None = Field(default=None, description="Mean paddy grain width.")
    thickness_mm: float | None = Field(
        default=None, description="Mean paddy grain thickness."
    )

    @model_validator(mode="after")
    def check_ranges(self) -> SensorReadings:
        for field_name, (minimum, maximum) in SENSOR_RANGES.items():
            value = getattr(self, field_name)
            if value is None:
                continue
            if not minimum <= value <= maximum:
                raise ValueError(
                    f"{field_name} must be between {minimum} and {maximum}, got {value}."
                )
        return self

    def to_mapping(self) -> dict[str, float]:
        """Return field names and values; omitted dimensions stay omitted."""
        return {
            field_name: float(getattr(self, field_name))
            for field_name in SENSOR_RANGES
            if getattr(self, field_name) is not None
        }

    def with_defaults(self) -> dict[str, float]:
        """Return a complete feature mapping, filling optional dimensions."""
        mapping = self.to_mapping()
        for field_name, default in SENSOR_DEFAULTS.items():
            mapping.setdefault(field_name, float(default))
        return mapping


class SensorPredictionPayload(BaseModel):
    """The served result of one sensor-fusion head."""

    model_version: str = Field(min_length=1, max_length=80)
    top_class: str
    top_label: str
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[str, float]
    needs_review: bool
    review_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_contract(self) -> SensorPredictionPayload:
        if self.top_class not in CLASS_NAMES:
            raise ValueError(f"Unknown top_class {self.top_class!r}.")
        if self.top_label != CLASS_LABELS[self.top_class]:
            raise ValueError("top_label does not match the class contract.")
        if set(self.probabilities) != set(CLASS_NAMES):
            raise ValueError(
                "probabilities must contain exactly the eight variety keys."
            )
        if len(self.probabilities) != NUM_CLASSES:
            raise ValueError(
                "probabilities must contain exactly the eight variety keys."
            )
        if any(not 0.0 <= value <= 1.0 for value in self.probabilities.values()):
            raise ValueError("probabilities must be in [0, 1].")
        if abs(sum(self.probabilities.values()) - 1.0) > 0.05:
            raise ValueError("probabilities must sum to approximately 1.")
        return self

    @classmethod
    def from_prediction(cls, prediction: Any) -> SensorPredictionPayload:
        return cls(
            model_version=prediction.model_version,
            top_class=prediction.top_class,
            top_label=prediction.top_label,
            confidence=prediction.confidence,
            probabilities=prediction.probabilities,
            needs_review=prediction.needs_review,
            review_reasons=(
                ["sensor_confidence_low"] if prediction.needs_review else []
            ),
        )
