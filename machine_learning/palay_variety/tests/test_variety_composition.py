"""Unit tests for per-photo composition accounting.

The functions under test are pure: counters in, counters out. The Ultralytics
call that produces the counters is the only untested part and is a thin loop.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from machine_learning.dataset import DatasetError
from machine_learning.palay_variety.composition import (
    CompositionError,
    argmax_share,
    compare_counts,
    compare_photo,
    comparison_payload,
    label_counts,
    labeled_instances,
    photo_key,
    shares,
    summarize,
)
from machine_learning.palay_variety.config import load_variety_config

MakeDataset = Callable[..., Path]
MakeRecipe = Callable[..., Path]


def test_photo_key_maps_a_tile_back_to_its_frame() -> None:
    tile = (
        "IMG_20261123_092913_418-78483785_jpg.rf.6810e4671ae2d6fb45aea507216a712d.jpg"
    )

    assert photo_key(tile) == "IMG_20261123_092913_418-78483785"


def test_photo_key_keeps_a_name_without_the_roboflow_marker() -> None:
    assert photo_key("dataset/session/plain_frame.jpg") == "plain_frame"


def test_shares_normalize_counts_and_zero_an_empty_sample() -> None:
    assert shares(Counter({0: 4, 1: 1}))[0] == pytest.approx(0.8)
    assert shares(Counter({0: 4, 1: 1}))[1] == pytest.approx(0.2)
    assert shares(Counter())[0] == 0.0


def test_argmax_prefers_the_lowest_class_on_a_tie() -> None:
    assert argmax_share({0: 0.5, 1: 0.5}) == 0
    assert argmax_share({1: 0.5, 2: 0.5}) == 1
    assert argmax_share({0: 0.0}) is None


def test_compare_counts_reports_error_and_top1() -> None:
    comparisons = compare_counts({"a": Counter({0: 4, 1: 1})}, {"a": Counter({0: 5})})

    contact_sheet = comparisons[0]
    assert contact_sheet.actual_shares[0] == pytest.approx(0.8)
    assert contact_sheet.predicted_shares[1] == 0.0
    assert contact_sheet.max_error_points == pytest.approx(20.0)
    assert (contact_sheet.top1_actual, contact_sheet.top1_predicted) == (0, 0)


def test_compare_counts_includes_a_photo_the_model_missed_entirely() -> None:
    comparisons = compare_counts({"b": Counter({2: 2})}, {})

    assert comparisons[0].max_error_points == pytest.approx(100.0)
    assert comparisons[0].top1_predicted is None


def test_compare_counts_skips_a_photo_without_annotations() -> None:
    assert compare_counts({"c": Counter()}, {"c": Counter({0: 3})}) == []


def test_summarize_reports_tolerance_and_accuracy() -> None:
    comparisons = compare_counts(
        {"a": Counter({0: 4, 1: 1}), "b": Counter({1: 3})},
        {"a": Counter({0: 5}), "b": Counter({0: 1, 1: 2})},
    )

    summary = summarize(comparisons)

    assert summary["photos"] == 2
    assert summary["class_mean_absolute_error_points"]["LONGPIN"] == pytest.approx(
        26.67, abs=0.01
    )
    assert summary["class_mean_absolute_error_points"]["RC216"] == 0.0
    assert summary["mean_absolute_error_points"] == pytest.approx(6.67, abs=0.01)
    assert summary["share_within_tolerance_points"] == {"3": 0.0, "5": 0.0}
    assert summary["top1_accuracy"] == 1.0
    assert summary["photos_outside_tolerance"] == ["b", "a"]


def test_summarize_rejects_an_empty_sample() -> None:
    with pytest.raises(CompositionError, match="cannot be measured"):
        summarize([])


def test_payload_reports_percentages_by_variety_name() -> None:
    payload = comparison_payload(
        compare_photo("a", Counter({0: 3, 2: 1}), Counter({0: 4}))
    )

    assert payload["annotated_grains"] == 4
    assert payload["detected_grains"] == 4
    assert payload["actual_percent"]["LONGPIN"] == 75.0
    assert payload["actual_percent"]["RC216"] == 25.0
    assert payload["predicted_percent"]["LONGPIN"] == 100.0


def test_labeled_instances_reads_the_split_labels(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    config = load_variety_config(
        make_recipe(make_dataset(split_sizes={"train": 3, "valid": 1}))
    )

    assert labeled_instances(config, "train") == {0: 3}


def test_label_counts_refuses_a_file_the_trainer_would_discard(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    root = make_dataset(split_sizes={"train": 2, "valid": 1})
    config = load_variety_config(make_recipe(root))
    (root / "train" / "labels" / "train_0.txt").write_text(
        "0 0.5 0.5 0.05\n", encoding="utf-8"
    )

    with pytest.raises(DatasetError, match="expected 5"):
        label_counts(config, "train")
