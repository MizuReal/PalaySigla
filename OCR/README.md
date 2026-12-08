# OCR

The printed scan-card contract and the tooling that produces it. Both are
development assets: nothing here is imported by the running API.

## What lives here

| Path | Purpose |
|---|---|
| `ocr_templates/scan-sheet-v1.json` | The card layout, committed. Single source of truth for the printable PDF (website) and the recognizer geometry (backend). |
| `ocr_test/ocr_filled.jpg` | A filled card photo used to verify `/api/scan/ocr` end to end. |
| `scripts/build_scan_spec.py` | Regenerates the JSON spec after a layout change. |
| `scripts/train_digit_model.py` | Trains the handwritten-digit CNN and exports `scan_digit.onnx`. |

The serving side stays in `backend/` because the app imports it:
`app/api/scan.py`, `app/services/scan.py`, `app/models/scan.py`, and
`app/ml/scan/` (`spec.py` geometry, `warp.py` registration, `digits.py`
classification). `backend/app/core/config.py` points at this folder via
`DEFAULT_OCR_TEMPLATES_SUBDIR`; `OCR_TEMPLATES_DIR` overrides it.

## Setup

The scripts import `app.ml.scan.spec` for the preprocessing constants, so they
need the backend package on the path. The script handles that itself.

```bash
backend/.venv/bin/pip install -r OCR/requirements-dev.txt
```

## Regenerate the card spec

Run from the repository root after changing the layout:

```bash
backend/.venv/bin/python OCR/scripts/build_scan_spec.py
```

The output is committed. `website/scripts/generateScanSheet.mjs` reads the same
file during `predev`/`prebuild` to render the printable PDF.

## Retrain the digit model

```bash
backend/.venv/bin/python OCR/scripts/train_digit_model.py \
  --output backend/models/scan_digit.onnx
```

The script prints the artifact's SHA-256; record it as
`SCAN_DIGIT_MODEL_SHA256` so a swapped or stale artifact fails at boot instead
of degrading recognition. The output is one self-contained file — the dynamo
exporter is called with `external_data=False`, because a sibling `.data` file
would sit outside that hash check.

Training uses stock MNIST, so there is no `datasets/` folder here and no entry
in `machine_learning/`: the other three pipelines are built around Roboflow
exports, which this model is not.

## Verify

```bash
cd backend && .venv/bin/python -m pytest -q
```
