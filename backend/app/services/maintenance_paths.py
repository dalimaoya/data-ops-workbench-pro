"""Filesystem paths used by data maintenance workflows."""

from __future__ import annotations

import os

from app.database import DATA_DIR

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
EXPORT_DIR = os.path.join(DATA_DIR, "exports")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(EXPORT_DIR, exist_ok=True)
