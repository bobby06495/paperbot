"""pytest from a clean checkout (no `pip install -e .`): this checkout's src/ and tests/
go first on sys.path, and src/ (absolute) into PYTHONPATH, so tests that start a
python subprocess from another working directory import this code too."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, TESTS = str(ROOT / "src"), str(ROOT / "tests")

for path in (TESTS, SRC):
    if path not in sys.path:
        sys.path.insert(0, path)

_existing = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != SRC]
os.environ["PYTHONPATH"] = os.pathsep.join([SRC, *_existing])
