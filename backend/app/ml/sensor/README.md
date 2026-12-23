# backend sensor fusion

Serving contract for the numerical multimodal fusion head. The image pipelines
remain the primary modality; this module loads the small ONNX head that combines
the image aggregate features with the hardware sensor vector.

## Artifact contract

- `fusion.onnx` — fixed input `[1, N]`, `float32`.
- `fusion_feature_spec.json` — ordered feature names, eight class names, version.
- The loader validates the SHA-256, the input width, and the probability output
  shape before serving.
- The mold head uses a separate spec and a future mold service; this loader is
  for the eight-variety fusion head.

Environment:

```text
SENSOR_FUSION_MODEL_PATH=
SENSOR_FUSION_MODEL_SHA256=
SENSOR_FUSION_FEATURE_SPEC_PATH=
```

## Loading

Instantiate once in the FastAPI lifespan:

```python
from app.ml.sensor.model import OnnxSensorFusion

sensor_model = OnnxSensorFusion(
    settings.sensor_fusion_model_path,
    settings.sensor_fusion_model_sha256,
    settings.sensor_fusion_feature_spec_path,
)
app.state.sensor_fusion_model = sensor_model
```

A missing file, bad hash, wrong feature count, or wrong probability shape fails
the boot. Do not load a model inside a route handler.

## Request schema

`POST /api/multimodal-assessments` is the planned endpoint. The request carries
the existing image plus a `SensorReadings` object:

```json
{
  "mass_1000g": 27.4,
  "bulk_density_g_ml": 0.58,
  "moisture_pct": 13.8,
  "color_l": 62.1,
  "color_a": 3.4,
  "color_b": 18.2,
  "gas_index": 0.42,
  "temperature_c": 29.5,
  "rh_pct": 65.0,
  "length_mm": 7.2,
  "width_mm": 2.1,
  "thickness_mm": 1.9
}
```

Optional dimensions are filled from the training defaults when omitted.

## Response shape

```json
{
  "data": {
    "variety": {
      "top_class": "RC222",
      "top_label": "RC 222",
      "confidence": 0.75,
      "probabilities": {
        "LONGPIN": 0.01,
        "RC160": 0.03,
        "RC216": 0.05,
        "RC218": 0.04,
        "RC222": 0.75,
        "JACKPOT": 0.04,
        "MALAGKIT": 0.04,
        "RC440": 0.04
      },
      "needs_review": false
    },
    "needs_review": false,
    "review_reasons": []
  },
  "error": null
}
```

## Fallback behaviour

- Image available, sensors missing: use the existing image result.
- Sensors available, image missing: use the sensor-only head.
- Both available: use the fusion head.
- Low confidence: set `needs_review` and a review reason.
- The endpoint returns 503 when the fusion artifact is not configured.

## Database

`schemas/013_multimodal_assessments.sql` adds the append-only
`multimodal_assessments` table. The image stays in the private storage bucket;
the table stores its path, the sensor JSON, the image/sensor/fusion results, the
model version, and the review flag.

## Tests

- Pydantic range and unknown-field tests.
- Feature-spec class contract.
- ONNX loader shape, hash, and probability-sum tests.
- Fallback tests at the service layer once the endpoint is added.
