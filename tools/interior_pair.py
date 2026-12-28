"""Prepare the two BVH benchmark interiors. Retain each extracted LICENSE.txt."""
import argparse
from pathlib import Path
from urllib.request import urlretrieve
from bitterli_benchmark import prepare

# https://benedikt-bitterli.me/resources/ Mitsuba 3 releases
ROOMS = {
    "bathroom": "59cf1c96e916d6873c0a421cd54b2be55b4da68f5f25720525f75d9afdbea562",
    "kitchen": "a5bf67b75ec4da835b3de4ff36a3dd25b11575fab715b6242116bfb98c80f637",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("out"))
    parser.add_argument("--dest", type=Path, default=Path("out/interiors"))
    parser.add_argument("--width", type=int, default=1920)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    for room, digest in ROOMS.items():
        archive = args.cache / (room+".zip")
        if not archive.exists():
            urlretrieve(f"https://benedikt-bitterli.me/resources/mitsuba/{room}.zip", archive)
        print(prepare(archive, args.dest, args.width, True, room, digest))


if __name__ == "__main__":
    main()
