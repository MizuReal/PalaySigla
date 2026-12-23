"""Unit tests for the variety serving contract and split resolution."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from machine_learning.dataset import DatasetError
from machine_learning.palay_variety.config import (
    CLASS_NAMES,
    EXPECTED_IMGSZ,
    VarietyConfigError,
    dataset_class_names,
    load_variety_config,
    resolve_split,
)

MakeDataset = Callable[..., Path]
MakeRecipe = Callable[..., Path]


def test_load_variety_config_accepts_a_matching_export(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    config = load_variety_config(make_recipe(make_dataset()))

    assert config.imgsz == EXPECTED_IMGSZ
    assert config.run_name == "unit"
    assert dataset_class_names(config) == dict(enumerate(CLASS_NAMES))


def test_reordered_classes_break_the_serving_contract(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    swapped = (
        "RC160",
        "LONGPIN",
        "RC216",
        "RC218",
        "RC222",
        "JACKPOT",
        "MALAGKIT",
        "RC440",
    )

    with pytest.raises(VarietyConfigError, match="serving contract"):
        load_variety_config(make_recipe(make_dataset(names=swapped)))


def test_imgsz_must_match_the_exported_input(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    recipe = make_recipe(make_dataset(), imgsz=1280)

    with pytest.raises(VarietyConfigError, match=str(EXPECTED_IMGSZ)):
        load_variety_config(recipe)


def test_resolve_split_falls_back_to_validation(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    config = load_variety_config(
        make_recipe(make_dataset(split_sizes={"train": 2, "valid": 1}))
    )

    assert resolve_split(config) == "val"
    assert resolve_split(config, "train") == "train"


def test_resolve_split_rejects_an_unknown_split(
    make_dataset: MakeDataset, make_recipe: MakeRecipe
) -> None:
    config = load_variety_config(make_recipe(make_dataset()))

    with pytest.raises(DatasetError, match="not present"):
        resolve_split(config, "holdout")
