"""Independent, manually reviewed evaluation records and comparison tools."""

from pathlib import Path


EVALUATION_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVALUATION_DIR.parent
DATA_DIR = EVALUATION_DIR / "data"
CASES_DIR = DATA_DIR / "cases"
GOLD_DIR = DATA_DIR / "gold"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
MANUAL_REVIEW_DIR = DATA_DIR / "manual_review"
