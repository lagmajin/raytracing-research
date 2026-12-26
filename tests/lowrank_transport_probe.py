"""Regression checks for the small low-rank transport experiments."""
import sys
from pathlib import Path

try:
    import numpy as np
except ImportError:
    raise SystemExit(77)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from lowrank_residual_bound import run
from lowrank_transport_probe import case


def main():
    sample=case(101,64,.95,.08,[4,8,16],wall=True)
    assert sample["spectral_radius"] < 1
    assert sample["methods"][0]["relative_error"] > sample["methods"][2]["relative_error"]
    assert all(v["correction_errors"][-1] < v["relative_error"] for v in sample["methods"])
    assert all(v["leak"] < 1e-10 for v in sample["methods"])
    for method in ("plain","lowrank"):
        result=run(.08,.95,101,method)
        assert result["true_error"] <= .001
        assert result["residual_evaluations"] == result["iterations"]+1


if __name__=="__main__":
    main()
