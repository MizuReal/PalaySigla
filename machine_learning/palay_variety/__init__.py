"""Paddy variety detector: per-grain YOLO11-S training, scoring, and export.

Everything specific to the variety model lives here. The defect and mould
pipeline in the parent package is untouched: this package imports its audit,
``data.yaml`` preparation, and ONNX export helpers instead of copying them.

Entry point: ``python -m machine_learning.palay_variety.cli``.
"""
