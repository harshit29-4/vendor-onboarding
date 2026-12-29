import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "samples")]

from functools import cache  # noqa: E402

from app import reader  # noqa: E402

# Drawing the same sample page many times is slow, so each one is drawn once per run.
reader.as_pictures = cache(reader.as_pictures)
