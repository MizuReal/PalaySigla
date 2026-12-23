# Variety and Mixture Detection

Pipeline notes for the paddy variety detector: capture, annotation, Roboflow
export, training preprocessing, evaluation, and serving. Companion to
`palay_detection_prototyping/README.md`, which holds the capture and
annotation rules.

Status: the in-house v4 export is audited and merged with external data into
`machine_learning/datasets/Combined_8_Models/` by
`python -m machine_learning.palay_variety.build_combined_dataset`. The recipe,
training lifecycle, scoring, and Kaggle runbook are ready in
`machine_learning/palay_variety/`; `build_report.json` carries the exact build
counts and provenance.

## 1. Goal

Identify the variety of individual paddy grains and quantify mixtures:

- One bounding box per fully visible grain, with the variety as the class.
- Composition is a count: `share_c = n_c / N`.
- Output includes boxes, per-grain class and confidence, composition
  percentages, and a `needs_review` flag.
- Whole-image classification is not used for variety. It cannot produce
  boxes, counts, or "which grains are mixed".

## 2. Current dataset

| Item | Value |
|---|---|
| Source photos | 198, 5952 x 5952, one variety per photo (exported version) |
| Annotation | Per-grain axis-aligned boxes |
| Roboflow version | `Tiled + Preprocessed`, v2 |
| Tiles | 6,263 |
| Tiling | 6 rows x 6 columns (~992 px), Resize 1024 Fit (white) |
| Null filter | At least 90% of images contain annotations |
| Split | 70 / 20 / 10 by source photo (139 / 40 / 19 assigned) |
| Export format | YOLOv11 |
| Classes | `LONGPIN, RC160, RC216, RC218, RC222` in-house; combined dataset adds `JACKPOT, MALAGKIT, RC440` |
| Audited tiles (v2) | 4,394 train / 1,274 valid / 595 test; 394 / 103 / 60 null |
| Audited boxes (v2) | 20,755 / 6,716 / 2,963 retained; median grain 154 px at 1024 |
| Discarded tiles | 36 train tiles mix a full-tile variety polygon into box rows; the combined build skips them and records the count |
| Model | Not trained |

The audit answered both open checks: the export holds 198 source photos (not
200), every class appears in all three splits, and no source photo is shared
between splits.

### 2.1 Eight-class combined dataset

`Combined_8_Models/` holds the frozen eight-class contract:
`LONGPIN, RC160, RC216, RC218, RC222, JACKPOT, MALAGKIT, RC440`.

- **In-house v4** (`Palay_Variety.v4.fixed.yolov11.zip`): all valid tiles copied
  unchanged with classes 0-4; the 36 malformed polygon-label train tiles are
  skipped and logged.
- **Engr Tiocson** (`3_Varities_Exclusion_Needed.zip`, full-res 3264x2448):
  only `jackpot` (class 5) and `malagkit` (class 6) are converted to synthetic
  white 1024 px tiles; the entire `dinorado` class is excluded. Train grains
  are reused under new transforms until each class reaches 4,800+ boxes;
  valid/test grains are single-use.
- **RC440** (`RC440.zip`, full-res 3072x3072): pure `RC440` box images become
  class 7; `seed`-only images and non-box polygon rows are excluded. Near-duplicate
  clusters are kept within one split, and if a cluster crosses the original
  split the 255 clean images are deterministically re-split 70/20/10.
- Every split must contain every class with at least 50 boxes, every label must
  be a valid 5-field box, and no exact duplicate image may cross splits. Exact
  numbers and source hashes live in `build_report.json`.

## 3. Decisions

| Decision | Rationale | Rejected alternative |
|---|---|---|
| Object detection, variety as class | Mixtures need per-grain boxes and counts | Whole-image classification: one label, no boxes, no counts |
| Tile, never resize the full frame | 5952 -> 512 shrinks grains from ~150 px to ~13 px | Resize to 512/640: below the 16 px hard floor |
| 1024 px tiles | ~10-13k tiles instead of ~29k; grains stay ~150 px | 512 px tiles: too many empty tiles |
| 6 x 6 grid + Resize 1024 | 5952 / 6 = 992 px, then Fit (white) to 1024 | Fixed-size tiling unavailable in the workspace |
| White matte background only | Wood teaches background shortcuts and breaks auto-labeling | Wood, fabric, glossy surfaces |
| Spread samples only | Piles hide grains; detection sees only the surface | Detecting piles or heaps |
| Split by source photo | Tiles from one photo are near-duplicates | Random tile split: validation leakage |
| YOLOv11 export | Standard `data.yaml` + TXT layout for Ultralytics | Darknet, COCO, classification export |

## 4. Capture protocol

- Matte white or light-gray background. No wood, no fabric, no glossy paper.
- Single layer, no stacking, roughly 20-25% frame coverage, about one
  grain-width between neighbors.
- Top-down, phone parallel to the surface, 25-30 cm, diffuse daylight, no flash.
- Re-scatter before every shot. Include whole-frame and half-frame distances,
  plus a few shots at +/-10 degrees.
- Five sessions, four photos per variety per session, all varieties in the
  same session. Hold out session 5 for validation and test.
- One variety per photo. Mixed trays are test data only: weigh, photograph,
  compare against the count; never annotate them for training.
- Bulk: take a scoop or probe sample, spread it into one layer, then capture.
  A pile is not an assessable sample.

## 5. Annotation rules

- Tile first, then annotate. Annotate every fully visible grain in the tile.
- One tight box per grain, both tips inside. Never box a group.
- Skip grains that touch a neighbor, are cut by the tile edge, or are only
  partially visible.
- Never partially annotate a tile: unboxed grains become background.
- Class names: lowercase with underscores, stable, assigned before upload.
- If two varieties cannot be separated visually, merge them or return
  `needs_review`; do not force a class.

## 6. Roboflow version recipe

1. Source images: all 200 annotated photos.
2. Train/Test Split: Rebalance to 70% / 20% / 10% by source photo.
3. Preprocessing:
   - Auto-Orient: on.
   - Tile: Grid 6 rows x 6 columns.
   - Resize: 1024 x 1024, Fit (white edges) in.
   - Filter Null: at least 90% annotated.
   - Grayscale, Auto-Adjust Contrast, crops, isolate objects: off.
4. Augmentation: none.
5. Create the version.
6. Export: YOLOv11.

Versions are immutable. The earlier version at 100/1/1 is not usable for
training; generate a new version after rebalancing.

## 7. Export checks

- `data.yaml` exists with `nc` and the exact class `names` order.
- Images are 1024 x 1024, not 640 and not 5952.
- `train/`, `valid/`, and `test/` each contain `images/` and `labels/`.
- Every image has a matching `.txt`; labels are `class cx cy w h` in [0, 1].
- Border tiles have no boxes cut in two. Delete broken boxes before training.

## 8. Training preprocessing contract

- Input: 1024 x 1024, RGB, float32 / 255, NCHW.
- Geometry: letterbox with pad 114 and stride 32, matching Fit (white), or
  stretch. Pick one and use it at training and inference. Never mix. At 1024 the
  tile is already square, so Ultralytics neither resizes nor pads it.
- Do not reuse the defect detector preprocess: it stretch-resizes to 1280.
- Augmentation: flips, +/-15 degrees, scale 0.2 (+/-20%), translate 0.1, shear
  10, mild HSV (`hsv_h 0.015`, `hsv_s 0.15`, `hsv_v 0.20`), mosaic 1.0 with
  `close_mosaic` 20. No mixup, copy-paste, erasing, or grayscale. Photometric
  randaugment is off: in Ultralytics it applies to classification only, and it
  would destroy the husk-colour cue.
- Model: `yolo11s.pt`, `imgsz=1024`, 150 epochs, batch 16 (`8` on a 16 GB card
  that runs out of memory with AMP), patience 30, seed 0, deterministic.
- Session guard: `time=10.5` hours on Kaggle so a 12 h session ends with a valid
  checkpoint instead of being killed mid-epoch. Resume from `last.pt`.
- The recipe lives in `machine_learning/palay_variety/variety.yaml`; it is the
  single source of truth and this section describes it, not the reverse.
- Audit before training: median object size at least 32 px, at least 50
  instances per class, no duplicate images across splits, no empty class.

## 9. Evaluation

- Per-class precision, recall, AP50, AP50-95 and a confusion matrix, not just
  mAP: `python -m machine_learning.palay_variety.cli evaluate --review`.
- Per-photo composition error against the annotations on the same tiles:
  `python -m machine_learning.palay_variety.cli composition`. This checks that
  the detector reproduces the annotated distribution; it is not a purity
  measurement.
- Composition tests on weighed mixtures: 100/0, 90/10, 50/50, 10/90. Target
  within +/-2-3 percentage points.
- The effective sample size is the number of photos, not tiles. Report
  metrics per photo as well as per tile.
- Pile photos must be rejected by the capture gate, not scored as samples.

Acceptance thresholds for a shippable checkpoint are in
`machine_learning/palay_variety/README.md`.

## 10. Serving

- Tile incoming photos at 1024 with 15-20% overlap, same as training.
- Run ONNX, then merge boxes across tiles with NMS (IoU ~0.5-0.7).
- Export ONNX with `dynamic=False`, `opset=17`; input must be
  `[1, 3, 1024, 1024]`; output `[1, 4+nc, N]`.
- Hash the artifact and validate it at boot, like the defect detector.
- Return boxes, per-class counts, composition, and `needs_review`.

### Capture gate

The detector cannot report grains it cannot see, and per-box confidence does
not express missing coverage. Gate before reporting composition:

- Grain coverage of the frame outside 0.08-0.35.
- Boxes per tile far outside the expected range.
- High overlap density or nearest-neighbor centers closer than ~0.6 grain
  lengths.
- High coefficient of variation of box areas (merged or truncated grains).
- Zero or very few detections: report "no assessable sample", never 0%.
- Median confidence only as a secondary signal.

If the gate fails, return "spread the sample and retake" and no percentage.
A small `spread` / `pile` / `invalid` classifier can replace hand thresholds
later; keep the deterministic size/format checks.

## 11. Bulk and piles

Detection sees only the visible surface. Occlusion and size segregation make
pile composition biased, and NMS suppresses overlapping grains. Therefore:

- Never train on pile photos.
- Never report a purity percentage from a pile.
- Require a scoop and a single-layer spread.
- Use pile photos only in the capture-gate dataset.

## 12. Open items

- Train on Kaggle, then read the normalised confusion matrix: Rc222 vs Rc218
  separability is still unproven, and a merged class is the honest outcome if
  the model cannot tell them apart.
- Build the auto-label script referenced by the annotation guide; it is not
  in the repository.
- Class list frozen at eight: `LONGPIN, RC160, RC216, RC218, RC222, JACKPOT,
  MALAGKIT, RC440`. The build records the external exclusions and integrity
  checks in `Combined_8_Models/build_report.json`.
- Increase scatter density in future sessions (current sheets hold roughly
  150 grains, far below the guide's 20-25% coverage target).
- Wire the exported ONNX into the backend: tile at 1024 with overlap, NMS across
  tiles, per-class counts, capture gate.
- Implement the capture gate and, if needed, a small capture-quality model.
- Fix the 36 train tiles whose labels mix a full-tile variety polygon into box
  rows, then re-export. They are excluded from training for now.

## 13. References

- `palay_detection_prototyping/README.md` - capture and annotation rules.
- `machine_learning/README.md` - audit, train, evaluate, export tooling.
- `documentation/backend.md` - model loading and deployment.
- `documentation/api.md` - assessment response contract.
