# palay_variety

Per-grain paddy variety detector: five varieties, one bounding box per grain,
variety as the class. One package holds the whole variety pipeline — recipe,
audit call, training lifecycle, scoring, composition metric, and ONNX export.

The defect/mold pipeline lives in `machine_learning/palay_molds_defects/`.
Both packages import the shared audit, `data.yaml` preparation, metric, review,
and ONNX export helpers instead of copying them.

## Dataset

Roboflow export `Palay_Variety.v4.fixed.yolov11.zip` (version 4 of
`palay_variety`, CC BY 4.0, workspace `mlaaw`), audited at 1024 px. The `.fixed`
step only drops the duplicate `data.yaml` entries Roboflow writes one per split;
Kaggle refuses an archive that contains them.

| Split | Tiles | Photos | Labelled | Null | Skipped | Boxes | median grain |
|---|---|---|---|---|---|---|---|
| train | 5,766 | 176 | 5,230 | 500 | 36 | 25,169 | 156 px |
| valid | 1,658 | 50 | 1,521 | 137 | 0 | 7,731 | 160 px |
| test | 841 | 26 | 757 | 84 | 0 | 4,031 | 155 px |

- Classes, in ONNX channel order: `LONGPIN, RC160, RC216, RC218, RC222`.
- Tiles are 1024×1024, cut 6×6 from the phone photos, so training at 1024 resamples nothing.
- Splits are made per source photo: 176 / 50 / 26 photos (70 / 20 / 10), zero overlap.
  **The effective sample size is 252 photos, not 8,265 tiles** — read per-photo
  metrics before believing a tile mAP.
- All 36 skipped train tiles come from one photo, `IMG_20261123_105405_644`,
  annotated with a single full-tile variety polygon instead of per-grain boxes.
  The trainer discards such files, the audit lists them, and they are excluded
  from every count above (`skipped` column), so that photo contributes no
  training tiles. Those tiles hold 155 RC218 boxes, so the train RC218 count is
  5,216, not the 5,371 raw label rows.
- Train was rebalanced across classes (4,795–5,397 boxes each); `valid` and `test`
  were not, so test's RC160 support is 367 boxes against LONGPIN's 1,331. Read
  per-class AP and `composition.json`, never the headline mAP alone.

## Layout

| File | Purpose |
|---|---|
| `variety.yaml` | The recipe: YOLO11-S, 1024 px, camera-simulation augmentation |
| `config.py` | Recipe loading, serving contract (class order + input size), split resolution |
| `train.py` | Audit gate, training, resume, `run_summary.json` + `variety_manifest.json` |
| `evaluate.py` | One validation pass, per-class precision/recall/AP, review images |
| `composition.py` | Per-photo variety shares and error against the annotations |
| `export.py` | ONNX at 1024, SHA-256, checkpoint/graph parity, backend handoff |
| `cli.py` | `python -m machine_learning.palay_variety.cli audit\|train\|evaluate\|composition\|export` |
| `kaggle/` | Import-ready notebook and the platform runbook |

## Commands

```bash
# 1. Audit first; training refuses to start while it reports problems.
python -m machine_learning.palay_variety.cli audit

# 2. Train (resume after a session timeout with --resume).
python -m machine_learning.palay_variety.cli train
python -m machine_learning.palay_variety.cli train --resume

# 3. Per-class scores on the locked test split, plus an annotated review set.
python -m machine_learning.palay_variety.cli evaluate --review

# 4. Product metric: per-photo mixture error.
python -m machine_learning.palay_variety.cli composition

# 5. Export ONNX, print the hash and the backend environment block.
python -m machine_learning.palay_variety.cli export
```

Every command writes its record into `output_dir/run_name/`:
`run_summary.json`, `variety_manifest.json`, `evaluation.json`,
`composition.json`, `export.json`.

## Recipe

| Setting | Value | Why |
|---|---|---|
| model | `yolo11s.pt` | same architecture and ONNX contract as the shipped mould detector |
| imgsz | 1024 | native tile size; 640 throws away 60 % of each grain |
| epochs / patience | 150 / 30 | fits one Kaggle session |
| batch | 16 | T4 16 GB with AMP; 8 if the card runs out |
| mosaic / close_mosaic | 1.0 / 20 | grains from several tiles per step, disabled for the last 20 epochs |
| degrees, translate, scale, shear | 15, 0.10, 0.20, 10 | camera variation, not image filters |
| flips | 0.5 / 0.5 | scattered grains have no canonical orientation |
| hsv | 0.015 / 0.15 / 0.20 | lighting and phone white balance |
| mixup / copy_paste | 0 | blending two grains invents a variety that does not exist |

`auto_augment` is deliberately absent: in Ultralytics it only affects
classification, and photometric randaugment would destroy the husk-colour cue
variety identification depends on.

## Metrics

`evaluate` reports per class: precision, recall, AP@50, AP@50-95, and the number
of annotated grains behind each figure. `composition` regroups tiles by source
photo and compares predicted shares with the annotated shares.

Composition is a proxy, and the distinction matters: an annotated tile is not a
weighed tray. It answers "does the detector reproduce the annotated variety
distribution per photo", not "is the purity percentage correct". The weighed
sample test in `palay_detection_prototyping/VARIETY.md` is the real purity check.

## Shippable when, on the locked test split

- mAP@50 ≥ 0.80, mAP@50-95 ≥ 0.55
- every class AP@50 ≥ 0.70, and no variety pair confused above 15 % in the
  normalised confusion matrix
- ONNX parity: at least 95 % of checkpoint detections matched at IoU 0.5, mean
  confidence delta ≤ 0.02
- composition: mean absolute error ≤ 3 percentage points, 90 % of photos within
  ±5 points

A missed threshold is an annotation or separability finding first, a
hyperparameter finding second. With 19 test photos, test numbers are noisy:
tune nothing against them.

## Handoff

`export` prints:

```
ASSESS_VARIETY_MODEL_PATH=<run>/weights/best.onnx
ASSESS_VARIETY_MODEL_SHA256=<sha256>
ASSESS_VARIETY_IMGSZ=1024
ASSESS_VARIETY_CLASSES=LONGPIN,RC160,RC216,RC218,RC222
```

The backend tiles at 1024 with 15–20 % overlap, merges boxes across tiles with
NMS, and reports per-class counts. Serving code is not part of this package.

## Tests

```bash
pip install -r machine_learning/requirements-dev.txt
python -m pytest machine_learning/palay_variety/tests -q
```

No torch and no ultralytics: the suite runs on a bare interpreter with synthetic
labels and fake metric objects.

## Licensing

Ultralytics YOLO is AGPL-3.0. Acceptable for coursework; a closed-source
product needs a commercial Ultralytics licence.
