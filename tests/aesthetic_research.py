"""Run the small opt-in aesthetic experiments' numerical unit tests."""
import sys
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401
    import PIL  # noqa: F401
except ImportError:
    raise SystemExit(77)

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
names=["experiments.aesthetic."+p.stem for p in sorted((root/"experiments"/"aesthetic").glob("test_*.py"))]
suite=unittest.defaultTestLoader.loadTestsFromNames(names)
result=unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
