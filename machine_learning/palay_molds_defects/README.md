# palay_molds_defects

Defect and mold detector: one class, one bounding box per defect, YOLO11-S at
1280 px. This package holds the whole mold pipeline — recipe, audit call,
training lifecycle, scoring, and ONNX export.

The shared audit, `data.yaml` preparation, metric, review, and ONNX export
helpers live in the parent `machine_learning` package.

## Dataset

Roboflow export `Palay_molds_discoloration_v4_boxes_fixed.zip`, audited at
1280 px:

| Split | Images | Labelled | Null | Boxes |
|---|---|---|---|---|
| train | 347 | 206 | 141 | 2,575 |
| valid | 99 | 59 | 40 | 833 |
| test | 49 | 27 | 22 | 331 |

- One class: `Palay-Molds-and-Discoloration`; the backend maps ONNX index 0 to
  its own `mold_discoloration` key.
- 495 images, 3,739 boxes, 203 null images.
- The median defect is 27.1 px at 1280. The audit warns below 32 px but does not
  block; changing the input size would change the backend and ONNX contract too.
- The box-converted export is required. The raw Roboflow export contains polygon
  rows, and the audit only accepts 5-field YOLO boxes.

## Layout

| File | Purpose |
|---|---|
| `molds.yaml` | The recipe: YOLO11-S, 1280 px, camera-simulation augmentation |
| `config.py` | Recipe loading and serving contract (one class, 1280 px) |
| `train.py` | Audit gate, training, resume, `run_summary.json` |
| `evaluate.py` | Held-out scoring, per-class AP, review images |
| `export.py` | ONNX at 1280, SHA-256, parity, `export.json` handoff |
| `cli.py` | `python -m machine_learning.palay_molds_defects.cli audit\|train\|evaluate\|export` |
| `kaggle/` | Import-ready notebook and the platform runbook |

## Setup

```bash
cd /path/to/PalaySigla
python3 -m venv .venv-ml && . .venv-ml/bin/activate
pip install -r machine_learning/requirements.txt
```

Put the unzipped Roboflow export at `backend/datasets/molds/` (or point
`dataset_root` in `molds.yaml` at wherever it lives). The export must contain
`data.yaml` plus `train/`, `valid/`, `test/`, each with `images/` and `labels/`.

## Commands

```bash
# 1. Audit first — this is the step that decides whether training is worth it.
python -m machine_learning.palay_molds_defects.cli audit

# 2. Train (refuses to start if the audit reports blocking problems).
#    Resume after a session timeout with --resume.
python -m machine_learning.palay_molds_defects.cli train
python -m machine_learning.palay_molds_defects.cli train --resume

# 3. Score the locked test split, and render predictions for a visual review.
python -m machine_learning.palay_molds_defects.cli evaluate --review

# 4. Export ONNX at the trained resolution, print the SHA-256, check parity.
python -m machine_learning.palay_molds_defects.cli export
```

The artifact-producing commands write into `output_dir/run_name/`:
`run_summary.json`, `evaluation.json`, and `export.json`.

`--force` on `train` overrides the audit gate. Use it only for a deliberate
diagnostic run, never for a model you intend to ship.

## Kaggle

Import `machine_learning/palay_molds_defects/kaggle/mold.ipynb`; the platform
runbook is in `machine_learning/palay_molds_defects/kaggle/README.md`. Upload
the box-converted fixed export as a private Kaggle Dataset, enable GPU +
Internet, and attach it as Input. The notebook writes a runtime config with
absolute paths and a 10.5 h guard, runs the audit and a smoke epoch, then
trains/evaluates/exports and bundles the artifacts.

`/kaggle/working` is wiped when the session ends: download `best.pt`,
`best.onnx`, and the run summary before closing the tab.

## Handoff to the backend

`export` prints and writes `export.json`:

```
ASSESS_MODEL_PATH=<run>/weights/best.onnx
ASSESS_MODEL_SHA256=<sha256>
ASSESS_IMGSZ=1280
```

The ONNX input must be `[1, 3, 1280, 1280]` and the output must carry 5
channels (`4 box fields + 1 class`); `export` fails loudly if the graph differs.
A multi-class or different-size export fails the serving contract before it can
be deployed.

The checked-in `models/` folder is gitignored; the artifact travels as a deploy
secret. Inference must reproduce the same preprocessing (stretch-resize to 1280,
RGB, `/255`), or the artifact will underperform its validation numbers.

## Acceptance criteria

A checkpoint is shippable only when, on the locked test split:

- mold recall ≥ 0.70 and precision ≥ 0.70
- mAP@50 ≥ 0.75, mAP@50-95 ≥ 0.45
- the review set shows no confident "false positives" that are actually
  unboxed defects, and genuinely healthy images stay clear
- `export` parity holds: the ONNX graph reproduces the checkpoint's detections

## Tests

```bash
python -m pytest machine_learning/palay_molds_defects/tests -q
python -m pytest machine_learning/tests -q   # shared config/dataset tests
```

The tests need neither torch nor ultralytics.

## Licensing

Ultralytics YOLO is AGPL-3.0. Acceptable for coursework; shipping PalaySigla as
a closed-source product requires a commercial Ultralytics licence.
