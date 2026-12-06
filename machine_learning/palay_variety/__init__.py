"""Paddy variety detector: per-grain YOLO11-S training, scoring, and export.

Everything specific to the variety model lives here. Shared audit, ``data.yaml``
preparation, metric, review, and ONNX export helpers live in the parent package.

Entry point: ``python -m machine_learning.palay_variety.cli``.
"""
