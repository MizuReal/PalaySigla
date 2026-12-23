# machine_learning

Shared training infrastructure for the PalaySigla detectors. It is separate
from `backend/` on purpose: `torch` and `ultralytics` never enter the API image,
and the backend only ever loads exported ONNX artifacts.

Each model owns its recipe, training lifecycle, scoring, export, tests, and
Kaggle assets in a dedicated package.

## Layout

| Path | Purpose |
|---|---|
| `config.py` | Typed access to a YAML recipe; repo-relative path resolution |
| `dataset.py` | Layout discovery, dataset audit, `data.yaml` preparation |
| `metrics.py` | Final metrics read from Ultralytics `results.csv` |
| `review.py` | Annotated prediction images for a visual false-positive audit |
| `export.py` | ONNX export, input-shape assertion, SHA-256, `.pt` parity |
| `datasets/` | Unzipped training data — `variety/`, `molds/`, `sensor_fusion/` (gitignored) |
| `runs/` | Training output per `output_dir`/`run_name` — checkpoints, metrics, artifact bundles (gitignored) |
| `palay_molds_defects/` | Defect/mold pipeline (one class, 1280 px) — see its README |
| `palay_variety/` | Variety pipeline (eight classes, 1024 px) — see its README |
| `palay_sensor_fusion/` | Sample-level sensor + image fusion — see its README |

## Setup

```bash
cd /path/to/PalaySigla
python3 -m venv .venv-ml && . .venv-ml/bin/activate
pip install -r machine_learning/requirements.txt
```

## Pipelines

```bash
# Defect/mold detector
python -m machine_learning.palay_molds_defects.cli audit
python -m machine_learning.palay_molds_defects.cli train
python -m machine_learning.palay_molds_defects.cli train --resume
python -m machine_learning.palay_molds_defects.cli evaluate --review
python -m machine_learning.palay_molds_defects.cli export

# Variety detector
python -m machine_learning.palay_variety.cli audit
python -m machine_learning.palay_variety.cli train
python -m machine_learning.palay_variety.cli train --resume
python -m machine_learning.palay_variety.cli evaluate --review
python -m machine_learning.palay_variety.cli composition
python -m machine_learning.palay_variety.cli export

# Sensor fusion (image aggregate features + hardware readings)
python -m machine_learning.palay_sensor_fusion.cli audit
python -m machine_learning.palay_sensor_fusion.cli train
python -m machine_learning.palay_sensor_fusion.cli evaluate --split valid
python -m machine_learning.palay_sensor_fusion.cli export
```

## What the audit reports

- per-split image, annotated, null-image, and box counts
- **object size percentiles in pixels at the configured input size** — the
  number that tells you whether the resolution is workable (target ≥ 32 px)
- duplicate images appearing in more than one split (silent mAP inflation)
- class coverage, including classes with zero instances
- missing negative frames (every frame containing a defect teaches the model
  that a defect always exists somewhere)

The audit reads the export read-only; `data.yaml` is rewritten with resolved
absolute paths next to the run output, so the downloaded dataset keeps working
on any host.

## Kaggle

Import the pipeline-specific notebook:

- mold: `machine_learning/palay_molds_defects/kaggle/mold.ipynb`
- variety: `machine_learning/palay_variety/kaggle/variety.ipynb`

The matching `kaggle/README.md` is the platform runbook. `/kaggle/working` is
wiped when the session ends: download `best.pt`, `best.onnx`, and the run
summary before closing the tab.

## Tests

```bash
python -m pytest machine_learning -q
```

The audit and contract tests need neither torch nor ultralytics.

## Licensing

Ultralytics YOLO is AGPL-3.0. Acceptable for coursework; shipping PalaySigla as
a closed-source product requires a commercial Ultralytics licence.
