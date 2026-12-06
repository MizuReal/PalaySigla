"""Shared training infrastructure for PalaySigla detectors.

The model-specific pipelines live in ``palay_molds_defects`` and
``palay_variety``. Training dependencies (torch, ultralytics) live here on
purpose: the FastAPI backend only ever loads exported ONNX artifacts, so its
deployment image stays small enough for the Render free tier.
"""
