"""Configuration commune des tests : le dossier des tests est importable (`outils_*`)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
