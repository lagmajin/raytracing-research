"""Unit luminance square, calibration scaling, blocking and dimming."""
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from light_mix_compose import meter_values

BASE = """size 8 8
camera 0 0 4 0 0 0 0 1 0 45
material lamp light 1 1 1
quad lamp -1 1 -1 2 0 0 0 0 2
"""


def main():
    with TemporaryDirectory() as tmp:
        scene = Path(tmp)/"square.rt"
        scene.write_text(BASE)

        def measure(scale):
            return json.loads(subprocess.check_output(
                [sys.argv[1],scene,"0","0","0",str(scale),"512"]))

        expected = 4*math.atan(1/math.sqrt(2))/math.sqrt(2)
        for scale in (1,100):
            report = measure(scale)
            for level in (0,.5,1):
                direct, bounced = meter_values(report, np.full((1,3),level))
                np.testing.assert_allclose(direct, expected*scale*level, rtol=1e-4)
                np.testing.assert_equal(bounced,[0])
        scene.write_text(BASE+"material black diffuse 0 0 0\nquad black -1 .5 -1 2 0 0 0 0 2\n")
        np.testing.assert_equal(measure(1)["lights"][0]["direct"],[0,0,0])


if __name__=="__main__":
    main()
