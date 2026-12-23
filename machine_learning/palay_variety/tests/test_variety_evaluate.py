"""Unit tests for per-class metric mapping.

The fake metrics objects mirror the Ultralytics contract: ``p``/``r``/``ap50``/
``ap`` are ordered by ``ap_class_index``, which is not the same as class id
order whenever a class is missing from the split.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from machine_learning.palay_variety.config import CLASS_NAMES
from machine_learning.palay_variety.evaluate import (
    EvaluationError,
    format_per_class_table,
    metric_value,
    per_class_report,
)


def make_metrics(**box_attributes: Any) -> SimpleNamespace:
    return SimpleNamespace(box=SimpleNamespace(**box_attributes))


def test_per_class_report_aligns_scores_with_their_class_id() -> None:
    metrics = make_metrics(
        ap_class_index=[0, 2],
        p=[0.9, 0.5],
        r=[0.8, 0.4],
        ap50=[0.95, 0.6],
        ap=[0.7, 0.5],
    )

    report = per_class_report(metrics, {0: 100, 2: 40})

    assert list(report) == list(CLASS_NAMES)
    assert report["LONGPIN"]["precision"] == 0.9
    assert report["LONGPIN"]["instances"] == 100
    assert report["RC216"]["map50_95"] == 0.5
    assert report["RC216"]["instances"] == 40
    assert report["RC160"]["precision"] is None
    assert report["RC160"]["instances"] == 0


def test_per_class_report_refuses_misaligned_arrays() -> None:
    metrics = make_metrics(
        ap_class_index=[0, 1], p=[0.9], r=[0.8], ap50=[0.9], ap=[0.7]
    )

    with pytest.raises(EvaluationError, match="may belong to a different variety"):
        per_class_report(metrics, {})


def test_per_class_report_rejects_a_class_outside_the_contract() -> None:
    metrics = make_metrics(
        ap_class_index=[len(CLASS_NAMES)], p=[0.9], r=[0.8], ap50=[0.9], ap=[0.7]
    )

    with pytest.raises(EvaluationError, match="outside the 8-class contract"):
        per_class_report(metrics, {})


def test_per_class_report_requires_box_metrics() -> None:
    with pytest.raises(EvaluationError, match="no 'box' metrics"):
        per_class_report(SimpleNamespace(), {})


def test_metric_value_reads_a_mean_metric() -> None:
    assert metric_value(make_metrics(mp=0.87), "mp") == pytest.approx(0.87)


def test_metric_value_rejects_an_unknown_attribute() -> None:
    with pytest.raises(EvaluationError, match="'mp'"):
        metric_value(make_metrics(map50=0.9), "mp")


def test_format_per_class_table_prints_every_class() -> None:
    result = {
        "split": "test",
        "imgsz": 1024,
        "map50": 0.9,
        "map50_95": 0.6,
        "precision": 0.85,
        "recall": 0.8,
        "per_class": {
            "LONGPIN": {
                "instances": 1068,
                "precision": 0.93,
                "recall": 0.91,
                "map50": 0.95,
                "map50_95": 0.78,
            },
            "RC160": {
                "instances": 245,
                "precision": None,
                "recall": None,
                "map50": None,
                "map50_95": None,
            },
        },
    }

    table = format_per_class_table(result)

    assert "LONGPIN" in table
    assert "RC160" in table
    assert "0.930" in table
    assert "1068" in table
