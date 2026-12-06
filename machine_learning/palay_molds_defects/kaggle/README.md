# Kaggle runbook — mold detector

Platform facts as of December 2026: the free GPU is **T4 x2** (the P100 was
retired on 15 September 2026), a session lasts **12 hours**, the weekly quota is
**about 30 GPU hours**, `/kaggle/working` holds **20 GB** and survives only if
the version is saved, and the machine has **4 vCPU / 29 GB RAM**.

A 150-epoch run on this dataset is expected to finish well inside one session;
the smoke cell measures the actual epoch time. The recipe uses card 0, so the
second T4 stays idle.

## 1. Upload the dataset

Use the box-converted export, not the raw Roboflow zip and not the
archive-only `.fixed.zip`:

```
machine_learning/datasets/Palay_molds_discoloration_v4_boxes_fixed.zip
```

1. <https://www.kaggle.com/datasets> → **New Dataset**.
2. Upload the zip. Kaggle extracts archives on its side.
3. Title `palay-mold-v4`, visibility **Private**, **Create**.

The export must contain `data.yaml` plus `train/`, `valid/`, `test/`, each with
`images/` and `labels/`. A single wrapper folder is fine; the notebook's
dataset finder searches `/kaggle/input` for a one-class `data.yaml`.

The expected audit is one class, 495 images, 3,739 boxes, and 203 null images
(141 train / 40 valid / 22 test). The median defect is 27.1 px at 1280, which
raises a small-object warning but is not a blocking problem.

## 2. Import the notebook

1. <https://www.kaggle.com/code> → **New Notebook**.
2. **File → Import Notebook** → upload
   `machine_learning/palay_molds_defects/kaggle/mold.ipynb`.

## 3. Configure the session

| Setting | Value | Why |
|---|---|---|
| Accelerator | **GPU T4 x2** | the only free GPU; the recipe uses card 0 |
| Internet | **On** | `pip install ultralytics`, `git clone`, `yolo11s.pt` download |
| Persistence | **Files** | keeps `/kaggle/working` between interactive sessions, so a dead session can resume |
| Input | `palay-mold-v4` | **Add Input → Datasets** |

## 4. Run

| Cell | What it does | Time |
|---|---|---|
| 1 | setup notes, dataset upload, and notebook settings | — |
| 2 | install `ultralytics`/`onnx`/`onnxruntime`, print GPU and versions | ~2 min |
| 3 | clone the repo (or `git pull` an existing clone), print the commit | seconds |
| 4 | find the one-class dataset, print split image counts | seconds |
| 5 | shared helper (`run_cli`) | seconds |
| 6 | write `/kaggle/working/mold.kaggle.yaml` (absolute paths, `device 0`) | seconds |
| 7 | audit — blocks on duplicates, empty classes, malformed labels, and objects under 16 px | ~1 min |
| 8 | smoke run: 1 epoch on 25 % of train, separate output dir | ~5 min |
| 9 | **full training run** (resumes if interrupted) | up to 150 epochs; smoke cell measures it |
| 10 | evaluate on `test`, overall + per-class scores, review images | ~5 min |
| 11 | export ONNX at 1280, write `export.json`, SHA-256, checkpoint/graph parity | ~3 min |
| 12 | print the backend handoff from `export.json` | seconds |
| 13 | bundle `/kaggle/working/artifacts` into `mold-artifacts.zip` | seconds |

The smoke run is the epoch-time probe: use it to confirm that 150 epochs fit
inside the 12 h session. If they do not, lower `epochs` in the config cell or
resume across sessions. Do not set `train.time`: Ultralytics treats it as a
wall-clock budget, overrides `epochs`, and recalculates the LR schedule after
every epoch.

## 5. Survive a dead session

The training cell checks the run directory:

- `best.pt` present → it stops and says so (delete the run dir to retrain).
- `last.pt` but no `best.pt` → it resumes with `--resume` from the checkpoint.
- neither → fresh run.

With **Persistence: Files** the checkpoint is still in `/kaggle/working` after
an interactive session ends. If the machine was recycled, download `last.pt`
first, re-upload it as a dataset, copy it into
`/kaggle/working/runs/<run_name>/weights/last.pt`, re-run the config cell, then
run the training cell with `--resume`.

## 6. Take the artifacts home

Download `mold-artifacts.zip` from the notebook **Output** tab before closing
the tab. `/kaggle/working` is not kept otherwise.

The zip contains:

| File | Purpose |
|---|---|
| `best.onnx` | the artifact the backend loads |
| `best.pt` | checkpoint, for a later resume or re-export |
| `export.json` | `ASSESS_MODEL_PATH`, `ASSESS_MODEL_SHA256`, `ASSESS_IMGSZ` |
| `run_summary.json` | dataset, recipe, split counts, weight hash, final metrics |
| `evaluation.json` | precision, recall, mAP50, mAP50-95, per-class AP |
| `results.csv`, plots | training curve and confusion matrix |

Set the deployment values:

```
ASSESS_MODEL_PATH=<best.onnx on the server>
ASSESS_MODEL_SHA256=<hash from export.json>
ASSESS_IMGSZ=1280
```

`ASSESS_IMGSZ` must stay 1280. The backend validates the ONNX input shape and
the 5-channel output (`4 + 1 class`).

## Acceptance criteria

A checkpoint is shippable only when, on the locked test split:

- mold recall ≥ 0.70 and precision ≥ 0.70
- mAP@50 ≥ 0.75, mAP@50-95 ≥ 0.45
- the review set shows no confident "false positives" that are actually
  unboxed defects, and genuinely healthy images stay clear
- `export` parity holds: the ONNX graph reproduces the checkpoint's detections

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `torch.cuda.OutOfMemoryError` | batch 8 does not fit | config cell: `recipe["train"]["batch"] = 4`, re-run the config and training cells with a fresh `run_name` |
| `No one-class mold dataset under /kaggle/input` | dataset not attached, or the wrong zip was uploaded | attach `palay-mold-v4`; use the box-converted zip |
| `FileNotFoundError: yolo11s.pt` | Internet off | Settings → Internet **On**, restart the session |
| pip resolves slowly / version clash | Kaggle image already ships torch | the install line only adds `ultralytics`, `onnx`, `onnxruntime`; do not install `torch` |
| Audit reports duplicate images across splits | the export was re-split | regenerate the Roboflow version; splitting by source photo is what prevents it |
| Audit rejects label rows with 11–43 fields | the raw export has polygon annotations | use `Palay_molds_discoloration_v4_boxes_fixed.zip`; the mold audit only accepts 5-field boxes |
| `Cannot resume: .../last.pt does not exist` | no interrupted checkpoint in this run directory | start a normal run, or copy the uploaded checkpoint into `runs/<run_name>/weights/last.pt` |
| `unrecognized arguments: --resume` | the Kaggle checkout predates resume support | re-run the clone/`git pull` cell |
| `runs/<name>2` appears | old run directory exists | use a new `run_name` or delete the old run directory |
| ONNX parity fails | export/detection drift | do not ship; re-export or investigate preprocessing |

## What not to do

- Do not train on the valid or test split "for a few epochs" to compare recipes; use the smoke run.
- Do not tune hyperparameters against the test split. Use `valid`, then score `test` once.
- Do not edit `palay_molds_defects/molds.yaml` inside the Kaggle clone to change paths; the config cell overrides them, and edits are lost on the next clone.
- Do not upload the raw v4 zip or the archive-only `.fixed.zip` for training; both contain polygon labels the detector cannot decode.
- Do not ship a checkpoint whose `export` parity check failed.
- Do not commit `best.pt`, `best.onnx`, or `mold-artifacts.zip`.
