"""Paddy defect/mold detector: YOLO11-S training, scoring, and ONNX export.

Everything specific to the mold and discoloration model lives here. The shared
audit, ``data.yaml`` preparation, metric, review, and ONNX export helpers live
in the parent package.

Entry point: ``python -m machine_learning.palay_molds_defects.cli``.
"""
