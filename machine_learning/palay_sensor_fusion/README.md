# palay_sensor_fusion

Sample-level multimodal fusion for PalaySigla: the existing image models plus a
small numerical sensor vector from the hardware rig.

The image pipelines stay the primary modality. This package adds:

- a sensor-only baseline,
- an image-only baseline,
- a late-fusion variety head,
- a mold-severity head.

It is deliberately a small tabular model. A random forest is the right choice
for roughly 150–250 independent samples; a deep network would overfit.

## Dataset

One CSV row is one independent sample — one bag, tray, or session. Do not create
one row per grain or per repeated sensor reading.

| Column | Type | Required | Notes |
|---|---|---|---|
| `sample_id` | string | yes | Unique |
| `session_id` | string | yes | Split by session |
| `bag_id` | string | yes | Independent sampling unit |
| `variety_label` | enum | yes | LONGPIN, RC160, RC216, RC218, RC222, JACKPOT, MALAGKIT, RC440 |
| `mold_label` | enum | yes | none, low, moderate, high |
| `storage_days` | int | yes | Age since harvest/drying |
| `moisture_reference_pct` | float | yes | Oven-dry reference, 5–35 |
| `image_path` | string | yes | Relative to `dataset_root` |
| `captured_at` | ISO 8601 UTC | yes | Must include `Z` or `+00:00` |
| `split` | enum | yes | train, valid, test |
| `mass_1000g` | float | yes | 5–60 g |
| `bulk_density_g_ml` | float | yes | 0.30–0.90 |
| `moisture_pct` | float | yes | 5–35 |
| `color_l`, `color_a`, `color_b` | float | yes | L\*a\*b\* |
| `gas_index` | float | yes | 0–10, baseline-corrected |
| `temperature_c` | float | yes | -10–60 |
| `rh_pct` | float | yes | 0–100 |
| `length_mm`, `width_mm`, `thickness_mm` | float | optional | Defaults 7.1 / 2.2 / 1.9 |
| `variety_share_longpin` … `variety_share_rc440` | float | yes | 0–1 each; eight variety columns |
| `top_variety_share` | float | yes | 0–1 |
| `variety_entropy` | float | yes | 0–2 |
| `mold_defect_rate` | float | yes | 0–1 |
| `mean_detection_confidence` | float | yes | 0–1 |
| `grain_count` | float | yes | 0–400 |

The image-share columns are produced offline by the existing variety model; the
mold columns by the existing defect detector. The training package consumes
them as numerical features, not raw pixels.

### Splits

- Split by `session_id` / `bag_id`, never by random rows.
- Test must come from unseen sessions.
- The audit blocks session leakage, missing required columns, unknown labels,
  and a train split without two mold labels.
- Warnings cover fewer than 30 train samples per variety and fewer than 5
  validation/test samples per variety.

### Sample plan

| Purpose | Per variety | Total (8 varieties) |
|---|---:|---:|
| Pilot | 5 | 40 |
| Minimum | 30 | 240 |
| Recommended | 50 | 400 |
| Robust | 100 | 800 |

Add 50–100 moldy samples across storage days. Use three repeated sensor
readings per sample and keep the mean and standard deviation.

## Models

| Head | Input | Target |
|---|---|---|
| `sensor_only` | 12 sensor features | variety |
| `image_only` | 13 image aggregate features | variety |
| `fusion` | 25 sensor + image features | variety |
| `mold` | 25 sensor + image features | mold severity |

The model is a `RandomForestClassifier` with balanced class weights. Export is
ONNX with `zipmap=False`; the serving graph exposes probabilities as `[1, C]`.

## Commands

```bash
python -m machine_learning.palay_sensor_fusion.cli audit
python -m machine_learning.palay_sensor_fusion.cli train
python -m machine_learning.palay_sensor_fusion.cli evaluate --split valid
python -m machine_learning.palay_sensor_fusion.cli export
```

Artifacts are written to `output_dir/run_name/`:

- `feature_spec.json` — full ordered feature contract
- `sensor_only.joblib`, `image_only.joblib`, `fusion.joblib`, `mold.joblib`
- `run_summary.json`
- `evaluation.json`
- `*.onnx`, `<model>_feature_spec.json`, and `export.json` after `export`

The per-head `<model>_feature_spec.json` is the file the backend loader pins;
it contains only that head's ordered feature names and classes.

## Acceptance

- Macro F1 for the eight varieties ≥ 0.80 on the held-out split.
- Per-variety recall ≥ 0.70.
- Mold recall ≥ 0.80.
- Fusion improves over the best single modality by at least 5 points.
- ONNX parity max probability delta ≤ 1e-4.
- Test sessions are disjoint from train/valid.

## Tests

```bash
python -m pytest machine_learning/palay_sensor_fusion/tests -q
```

The schema, dataset, and config tests need no ML extras. The training test is
skipped when `scikit-learn` is not installed.

## Data integrity

- Datasets and model artifacts are gitignored.
- `feature_spec.json` is part of the serving contract; changing feature order
  requires a new spec version and a new ONNX export.
- Raw sensor CSVs and images stay in `machine_learning/datasets/sensor_fusion/`.
