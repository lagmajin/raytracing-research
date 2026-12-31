"""Check the integer reduction separately from GPU intersection coverage."""
import math
import random

SCALE = 1 << 23
CAP = 150 * SCALE


def accumulate(values):
    depth = 0
    for t in values:
        term = min(CAP, round(-math.log2(t) * SCALE)) if t else CAP
        assert depth + term < 2**32
        depth = min(CAP, depth + term)
    return depth


def main():
    rng = random.Random(42)
    worst = 0
    for count in (0, 1, 2, 5, 25, 150, 1024):
        for upper in (0.909, 0.5):
            values = [rng.uniform(upper * 0.9, upper) for _ in range(count)]
            expected = accumulate(values)
            result = 2 ** (-expected / SCALE)
            worst = max(worst, abs(result - math.prod(values)))
            for _ in range(100):
                rng.shuffle(values)
                assert accumulate(values) == expected
            assert accumulate(values + [0]) == CAP
    assert worst < 1e-6
    print('Scalar model max absolute error:', worst)


if __name__ == '__main__':
    main()
