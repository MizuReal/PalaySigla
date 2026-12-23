"""Unit tests for the Combined_8_Models dataset builder."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import yaml
from machine_learning.palay_variety import build_combined_dataset as builder
from machine_learning.palay_variety.build_combined_dataset import (
    CLASS_NAMES,
    EXISTING_CLASS_NAMES,
    SPLITS,
    build_dataset,
)
from machine_learning.palay_variety.tests.test_grain_sprites import make_grain_photo
from PIL import Image


def _jpeg_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def _write_v4_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "data.yaml",
            yaml.safe_dump({"nc": len(EXISTING_CLASS_NAMES), "names": list(EXISTING_CLASS_NAMES)}),
        )
        archive.writestr("README.dataset.txt", "v4 fixture")
        for split_index, split in enumerate(SPLITS):
            image = Image.new("RGB", (64, 64), (30 + split_index * 40, 100, 150))
            archive.writestr(f"{split}/images/photo_{split}.jpg", _jpeg_bytes(image))
            rows = [f"{class_id} 0.5 0.5 0.1 0.1" for class_id in range(len(EXISTING_CLASS_NAMES))]
            archive.writestr(f"{split}/labels/photo_{split}.txt", "\n".join(rows) + "\n")
        # One malformed train label mirrors the 36 polygon-label tiles excluded by the trainer.
        archive.writestr("train/images/broken.jpg", _jpeg_bytes(Image.new("RGB", (64, 64))))
        archive.writestr("train/labels/broken.txt", "0 0.1 0.2 0.3 0.4 0.5 0.6\n")


def _write_external_zip(path: Path) -> None:
    photo = make_grain_photo()
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("README.roboflow.txt", "external fixture")
        for split in SPLITS:
            for class_name in ("jackpot", "malagkit"):
                for index in range(2):
                    archive.writestr(
                        f"{split}/{class_name}/grain_{split}_{class_name}_{index}.jpg", photo
                    )
            archive.writestr(f"{split}/dinorado/dinorado_{split}.jpg", photo)


def _write_rc440_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "data.yaml",
            yaml.safe_dump({"nc": 2, "names": ["RC440", "seed"]}),
        )
        # Ten pure RC440 images across the original splits; distinct textures keep
        # thumbnails apart, while one near-duplicate pair crosses train/valid and
        # must trigger the grouped 70/20/10 re-split.
        images: list[bytes] = []
        for index in range(10):
            noise = np.random.default_rng(index).integers(0, 256, size=(64, 64, 3), dtype=np.uint8)
            images.append(_jpeg_bytes(Image.fromarray(noise, mode="RGB")))
        for index, payload in enumerate(images):
            split = "train" if index < 5 else ("valid" if index < 8 else "test")
            stem = f"rc440_{index}"
            archive.writestr(f"{split}/images/{stem}.jpg", payload)
            archive.writestr(
                f"{split}/labels/{stem}.txt",
                "0 0.5 0.5 0.2 0.2\n0 0.3 0.4 0.1 0.1\n",
            )
        archive.writestr("train/images/rc440_near_a.jpg", images[0])
        archive.writestr("valid/images/rc440_near_b.jpg", images[0])
        for split, stem in (("train", "rc440_near_a"), ("valid", "rc440_near_b")):
            archive.writestr(f"{split}/labels/{stem}.txt", "0 0.5 0.5 0.2 0.2\n")
        # Seed-only image: class 1, must be excluded entirely.
        seed_image = Image.new("RGB", (128, 128), (200, 200, 200))
        archive.writestr("train/images/seed_only.jpg", _jpeg_bytes(seed_image))
        archive.writestr(
            "train/labels/seed_only.txt",
            "1 0.5 0.5 0.2 0.2\n1 0.4 0.4 0.1 0.1\n",
        )


@pytest.fixture
def small_thresholds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(builder, "MIN_INSTANCES_PER_CLASS", 1)
    monkeypatch.setattr(builder, "SYNTHETIC_TRAIN_MIN_BOXES", 3)
    monkeypatch.setattr(builder, "SYNTHETIC_TRAIN_MAX_BOXES", 20)
    monkeypatch.setattr(builder, "SYNTHETIC_GRAINS_PER_TILE_MIN", 2)
    monkeypatch.setattr(builder, "SYNTHETIC_GRAINS_PER_TILE_MAX", 3)


def test_build_combines_maps_excludes_and_resplits(tmp_path: Path, small_thresholds: None) -> None:
    v4_zip = tmp_path / "v4.zip"
    external_zip = tmp_path / "external.zip"
    rc440_zip = tmp_path / "rc440.zip"
    output = tmp_path / "Combined_8_Models"
    _write_v4_zip(v4_zip)
    _write_external_zip(external_zip)
    _write_rc440_zip(rc440_zip)

    report = build_dataset(
        v4_zip=v4_zip,
        external_zip=external_zip,
        rc440_zip=rc440_zip,
        output=output,
        seed=11,
        workers=1,
        replace=True,
    )

    data = yaml.safe_load((output / "data.yaml").read_text(encoding="utf-8"))
    assert data["names"] == list(CLASS_NAMES)
    assert data["nc"] == len(CLASS_NAMES)
    for split in SPLITS:
        assert (output / split / "images").is_dir()
        assert (output / split / "labels").is_dir()
    assert not list(output.rglob("*dinorado*"))
    assert not list(output.rglob("seed_only*"))

    # The malformed v4 train tile is skipped; nothing else from v4 is dropped.
    assert report["sources"]["inhouse_v4"]["skipped_invalid_labels"] == 1
    assert report["sources"]["inhouse_v4"]["split_counts"]["train"]["images"] == 1
    assert report["sources"]["inhouse_v4"]["split_counts"]["valid"]["images"] == 1

    # Engr Tiocson dinorado is excluded per split and jackpot/malagkit become 5/6.
    assert report["exclusions"]["engr_tiocson"]["images"] == {
        "train/dinorado": 1,
        "valid/dinorado": 1,
        "test/dinorado": 1,
    }
    class_ids_seen: set[int] = set()
    for label_path in output.rglob("*.txt"):
        if label_path.parent.name != "labels":
            continue
        for line in label_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                class_ids_seen.add(int(line.split()[0]))
    assert class_ids_seen == set(range(len(CLASS_NAMES)))

    # RC440 seed-only excluded, pure RC440 retained as class 7, and cross-split
    # near-duplicates triggered the deterministic re-split.
    rc440 = report["sources"]["rc440"]
    assert rc440["kept_class"] == "RC440"
    assert rc440["excluded_class"] == "seed"
    assert rc440["excluded_seed_only_images"] == 1
    assert rc440["excluded_seed_only_label_rows"] == 2
    assert rc440["original_split_clean"] is False
    assert rc440["resplit_applied"] is True
    assert rc440["near_duplicate_cross_split_clusters"] == 1
    final_rc440 = rc440["final_split_counts"]
    assert sum(item["images"] for item in final_rc440.values()) == 12
    assert all(item["images"] >= 1 for item in final_rc440.values())

    saved_report = json.loads((output / "build_report.json").read_text(encoding="utf-8"))
    assert saved_report["class_names"] == {
        str(index): name for index, name in enumerate(CLASS_NAMES)
    }
    assert saved_report["integrity"]["cross_split_exact_duplicates"] == []


def test_build_refuses_to_overwrite_non_empty_output_without_replace(
    tmp_path: Path, small_thresholds: None
) -> None:
    v4_zip = tmp_path / "v4.zip"
    external_zip = tmp_path / "external.zip"
    rc440_zip = tmp_path / "rc440.zip"
    output = tmp_path / "Combined_8_Models"
    _write_v4_zip(v4_zip)
    _write_external_zip(external_zip)
    _write_rc440_zip(rc440_zip)
    output.mkdir()
    (output / "marker.txt").write_text("existing", encoding="utf-8")

    with pytest.raises(builder.BuildError, match="--replace"):
        build_dataset(
            v4_zip=v4_zip,
            external_zip=external_zip,
            rc440_zip=rc440_zip,
            output=output,
            seed=11,
            workers=1,
            replace=False,
        )
    assert (output / "marker.txt").read_text(encoding="utf-8") == "existing"
