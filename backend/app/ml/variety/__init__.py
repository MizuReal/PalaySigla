"""Variety detection: tiled inference, per-grain boxes, and composition shares.

The mould detector reads one stretched frame; this model reads 1024 px tiles
because it was trained on tiles and needs grains at their working size. Tiling
and merging live here so a grain on a seam is counted once.
"""

from __future__ import annotations
