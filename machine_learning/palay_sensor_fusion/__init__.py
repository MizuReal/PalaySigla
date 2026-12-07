"""Sample-level sensor fusion for PalaySigla.

The package consumes the aggregate outputs of the existing variety and mold
image models plus a small hardware sensor vector. The image pipelines remain the
primary modality; this package adds a numerical fallback and a late-fusion head.
"""

from __future__ import annotations
