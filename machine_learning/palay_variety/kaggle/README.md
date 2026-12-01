# Kaggle runbook — variety detector

Platform facts as of December 2026: the free GPU is **T4 ×2** (the P100 was
retired on 15 September 2026), a session lasts **12 hours**, the weekly quota is
**about 30 GPU hours**, `/kaggle/working` holds **20 GB** and survives only if
the version is saved, and the machine has **4 vCPU / 29 GB RAM**.

A full 10.5 h run costs one 10.5 h slice of the weekly quota.

## 1. Upload the dataset

1. <https://www.kaggle.com/datasets> → **New Dataset**.
2. Upload `machine_learning/datasets/Palay_Variety.v2i.yolov11.zip`.
3. Title `palay-variety-v2`, visibility **Private**, **Create**.

Kaggle extracts archives on its side, so the notebook finds `train/`, `valid/`,
`test/`, and `data.yaml` directly under `/kaggle/input/palay-variety-v2/`. If it
does not, the notebook's dataset cell raises with the paths it checked.

## 2. Import the notebook

1. <https://www.kaggle.com/code> → **New Notebook**.
2. **File → Import Notebook** → upload `machine_learning/palay_variety/kaggle/variety.ipynb`.

## 3. Configure the session

| Setting | Value | Why |
|---|---|---|
| Accelerator | **GPU T4 ×2** | the only free GPU; the code uses card 0 |
| Internet | **On** | `pip install ultralytics`, `git clone`, `yolo11s.pt` download |
| Persistence | **Files** | keeps `/kaggle/working` between interactive sessions, so a dead session can resume |
| Input | `palay-variety-v2` | **Add Input → Datasets** |

## 4. Run

| Cell | What it does | Time |
|---|---|---|
| 1–2 | install `ultralytics`/`onnx`/`onnxruntime`, print GPU and versions | ~2 min |
| 3 | clone the repo (or `git pull` an existing clone), print the commit | seconds |
| 4 | find the dataset, assert the 5-class contract, count tiles per split | seconds |
| 5 | shared helpers (`run_cli`, `read_json`) | seconds |
| 6 | write `/kaggle/working/variety.kaggle.yaml` (absolute paths, `device 0`, `time 10.5`) | seconds |
| 7 | audit — blocks on duplicates, empty classes, grains under 16 px | ~1 min |
| 8 | smoke run: 1 epoch on 25 % of train, separate output dir | ~5 min |
| 9 | **full training run** (resumes if interrupted) | up to 10.5 h |
| 10 | evaluate on `test`, per-class table + confusion matrix + review images | ~5 min |
| 11 | composition error per source photo | ~5 min |
| 12 | export ONNX, hash, parity | ~3 min |
| 13 | bundle `/kaggle/working/artifacts` into `variety-artifacts.zip` | seconds |

The smoke run is the epoch-time probe: if cell 8 reports an epoch time that
would not fit the 10.5 h budget, lower `epochs` in the config cell before
running cell 9.

## 5. Survive a dead session

The training cell checks the run directory:

- `best.pt` present → it stops and says so (delete the run dir to retrain).
- `last.pt` but no `best.pt` → it resumes with `--resume` from the checkpoint.
- neither → fresh run.

With **Persistence: Files** the checkpoint is still in `/kaggle/working` after
an interactive session ends. If the machine was recycled, download `last.pt`
first, re-upload it as a dataset, and point `--weights` at it.

## 6. Take the artifacts home

Download `variety-artifacts.zip` from the **Output** tab before closing the tab.
`/kaggle/working` is not kept otherwise.

The zip contains `best.onnx` (the deployable graph), `best.pt`,
`variety_manifest.json`, `evaluation.json`, `composition.json`, `export.json`,
`results.csv`, and the confusion matrix / F1 plots.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `torch.cuda.OutOfMemoryError` | batch 16 does not fit | config cell: `recipe["train"]["batch"] = 8`, re-run cells 6–9 with a fresh `run_name` |
| `No variety dataset under /kaggle/input` | dataset not attached, or a re-export changed class names | attach the dataset; check `data.yaml` names match the five-variety contract |
| `FileNotFoundError: yolo11s.pt` | Internet off | Settings → Internet **On**, restart the session |
| pip resolves slowly / version clash | Kaggle image already ships torch | the install line only adds `ultralytics`, `onnx`, `onnxruntime`; do not install `torch` |
| Audit reports duplicate images across splits | the export was re-split | regenerate the Roboflow version; splitting by source photo is what prevents it |
| Resume complains about `data` | the runtime YAML was deleted | re-run the config cell (cell 6) before resuming |

## What not to do

- Do not train on the valid or test split "for a few epochs" to compare recipes; use the smoke run.
- Do not tune hyperparameters against the 595-image test split. Use `valid`, then score `test` once.
- Do not edit `variety.yaml` inside the Kaggle clone to change paths; the config cell already overrides them, and edits are lost on the next clone.
- Do not ship a checkpoint whose `export.json` parity check failed.
