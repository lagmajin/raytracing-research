"""Sanity checks for the separate two-level transport research probe."""
import sys
from pathlib import Path

try:
    import numpy as np
except ImportError:
    raise SystemExit(77)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from transport_multigrid_probe import components, trial


def main():
    unsafe=trial(.95,.08,True,101,True,False)
    protected=trial(.95,.08,True,101,True,True)
    detected=trial(.95,.08,True,101,True,"auto")
    assert unsafe["methods"]["two_level"]["leaks"][0] > .01
    for method in ("fixed","two_level","cached_inverse"):
        assert protected["methods"][method]["leak"] == 0
    assert protected["coarse_bytes"] > unsafe["coarse_bytes"]
    assert detected["coarse_bytes"] == protected["coarse_bytes"]
    assert detected["methods"]["two_level"]["leak"] == 0
    graph=np.zeros((5,5))
    graph[0,1]=1
    graph[2,1]=1
    graph[3,4]=1
    labels=components(graph)
    assert labels[0]==labels[1]==labels[2]
    assert labels[3]==labels[4] and labels[0]!=labels[3]
    for row in (unsafe,protected):
        direct=np.asarray(row["methods"]["two_level"]["errors"])
        cached=np.asarray(row["methods"]["cached_inverse"]["errors"])
        np.testing.assert_allclose(direct,cached,rtol=1e-5,atol=1e-12)


if __name__=="__main__":
    main()
