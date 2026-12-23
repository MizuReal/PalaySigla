# palay_variety

Per-grain paddy variety detector: eight varieties, one bounding box per grain,
variety as the class. One package holds the whole variety pipeline — external
dataset build, recipe, audit call, training lifecycle, scoring, composition
metric, and ONNX export.

The defect/mold pipeline lives in `machine_learning/palay_molds_defects/`.
Both packages import the shared audit, `data.yaml` preparation, metric, review,
and ONNX export helpers instead of copying them.

## Dataset

The training root is `machine_learning/datasets/Combined_8_Models/`, built by
`python -m machine_learning.palay_variety.build_combined_dataset` from three
read-only archives. Frozen class order:

`0 LONGPIN, 1 RC160, 2 RC216, 3 RC218, 4 RC222, 5 JACKPOT, 6 MALAGKIT, 7 RC440`

| Source | License | Role |
|---|---|---|
| `Palay_Variety.v4.fixed.yolov11.zip` | CC BY 4.0 (`mlaaw/palay_variety` v4) | In-house 1024 px tiles, classes 0-4 copied unchanged; the 36 malformed polygon-label train tiles are skipped and logged |
| `3_Varities_Exclusion_Needed.zip` | CC BY 4.0 (`engr-tiocson/palay-hfrge` v2) | Full-res 3264×2448 single-grain classification photos. Only `jackpot` (class 5) and `malagkit` (class 6) are converted to synthetic white 1024 px tiles; all 1,999 `dinorado` images are excluded (Dinorado is the market name of NSIC Rc 218, already class 3) |
| `RC440.zip` | CC BY 4.0 (`roboflowdata-e8iba/rice-seed-dhab9`) | Full-res 3072×3072 paddy box images. Only pure `RC440` images become class 7 (255 images, 3,508 boxes); 105 `seed`-only images and 8 non-box polygon-label train images are excluded. A near-duplicate cluster crossed the original Roboflow split, so the 255 clean images are deterministically re-split 70/20/10 by thumbnail-similarity clusters |

- **Engr Tiocson conversion:** the grain is segmented by hue difference from
  its coloured paper backdrop, cropped with feathered alpha, rotated/scaled to
  the in-house grain size (~138–176 px), and composited onto white 1024×1024
  tiles (3–7 grains per tile, one class per tile, non-overlapping). Train grains
  are reused under new transforms until each class reaches 4,800+ boxes
  (JACKPOT 4,801, MALAGKIT 4,802); valid/test grains are used once (JACKPOT
  395/190, MALAGKIT 404/214 boxes after 10 rejected edge-touching source
  grains). Cutout rejections are listed in `build_report.json`.
- **Integrity gates:** frozen 8-name `data.yaml`; every image has a label file;
  every row is a valid 5-field YOLO box with class id 0–7; every class has at
  least 50 boxes in every split; v4 null tiles are preserved; exact cross-split
  duplicate scan is clean; no RC440 near-duplicate cluster crosses splits.
  Exact counts, input SHA-256 hashes, exclusions, seed, and rejections live in
  `Combined_8_Models/build_report.json`.
- **Combined_8_Models audit (1024 px, clean):**

| Split | Images | Labelled | Null | Boxes | p50 grain |
|---|---|---|---|---|---|
| train | 7,828 | 7,328 | 500 | 37,225 | 131.2 px |
| valid | 1,867 | 1,730 | 137 | 9,239 | 148.6 px |
| test | 951 | 867 | 84 | 4,781 | 144.8 px |

RC440 contributes 178/51/26 images (2,453/709/346 boxes); JACKPOT contributes
4,801/395/190 boxes and MALAGKIT 4,802/404/214 across the three splits.
- **In-house v4 source audit (classes 0-4):**

| Split | Tiles | Photos | Labelled | Null | Skipped | Boxes | median grain |
|---|---|---|---|---|---|---|---|
| train | 5,766 | 176 | 5,230 | 500 | 36 | 25,169 | 156 px |
| valid | 1,658 | 50 | 1,521 | 137 | 0 | 7,731 | 160 px |
| test | 841 | 26 | 757 | 84 | 0 | 4,031 | 155 px |

Tiles are 1024×1024 cut 6×6 from phone photos; splits are per source photo.
The effective sample size is the number of source photos, not tiles — the
combined dataset adds synthetic tiles for two classes and single-session
external photos for RC440, so read per-class AP, the confusion matrix, and
`composition.json` rather than the headline mAP alone.

## Layout

| File | Purpose |
|---|---|
| `variety.yaml` | The recipe: YOLO11-S, 1024 px, camera-simulation augmentation |
| `config.py` | Recipe loading, serving contract (class order + input size), split resolution |
| `build_combined_dataset.py` | Builds `Combined_8_Models` from the three archives with exclusions and integrity gates |
| `grain_sprites.py` | Grain cutout extraction and synthetic 1024 px tile composition |
| `train.py` | Audit gate, training, resume, `run_summary.json` + `variety_manifest.json` |
| `evaluate.py` | One validation pass, per-class precision/recall/AP, review images |
| `composition.py` | Per-photo variety shares and error against the annotations |
| `export.py` | ONNX at 1024, SHA-256, checkpoint/graph parity, backend handoff |
| `cli.py` | `python -m machine_learning.palay_variety.cli audit\|train\|evaluate\|composition\|export` |
| `kaggle/` | Import-ready notebook and the platform runbook |

## Commands

```bash
# 0. Build the eight-class dataset (requires the three source zips in machine_learning/datasets/).
python -m machine_learning.palay_variety.build_combined_dataset --workers 6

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

Every artifact-producing command writes its record into `output_dir/run_name/`:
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
hyperparameter finding second. Test numbers are noisy: tune nothing against them.

## Handoff

`export` prints:

```
VARIETY_MODEL_PATH=<run>/weights/best.onnx
VARIETY_MODEL_SHA256=<sha256>
VARIETY_IMGSZ=1024
VARIETY_CLASSES=LONGPIN,RC160,RC216,RC218,RC222,JACKPOT,MALAGKIT,RC440
```

The backend tiles at 1024 with 15–20 % overlap, merges boxes across tiles with
NMS, and reports per-class counts. Serving code is not part of this package.

## Tests

```bash
pip install -r machine_learning/requirements-dev.txt
python -m pytest machine_learning/palay_variety/tests -q
```

No torch and no ultralytics: the suite runs on Pillow/OpenCV/NumPy with
synthetic labels and fake metric objects.

## Licensing

Ultralytics YOLO is AGPL-3.0. Acceptable for coursework; a closed-source
product needs a commercial Ultralytics licence.
