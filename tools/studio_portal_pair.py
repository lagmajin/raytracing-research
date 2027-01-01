"""Compare two exported Studio scenes at fixed sample count, with resident GPU sessions."""
import argparse
import statistics
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"apps/ray_studio")]
from resident import Resident


def compare(api, scenes):
    sessions = [Resident(), Resident()]
    times = [[], []]
    try:
        for session, scene in zip(sessions, scenes):
            session.begin(scene.resolve(), dict(backend=api, depth=5), api, 16)
        # Counterbalance order and keep clock/load excursions in the results.
        for index in (0, 1, 1, 0, 0, 1):
            session = sessions[index]
            image = session.draw([0]*5, 32, lambda *_: None)
            times[index].append(session.gpu_ms)
            print(api, index, session.gpu_ms, image.mean(), flush=True)
        for i, values in enumerate(times):
            print(api, i, "GPU ms min/median/max", min(values), statistics.median(values), max(values))
    finally:
        for session in sessions:
            session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("masked", type=Path)
    args = parser.parse_args()
    for backend in ("dxr", "vulkan"):
        compare(backend, [args.baseline, args.masked])
