"""CPU model of packed subgroup reservations. No assumption about atomic order."""
import random


def check(masks, width, bins, rng):
    starts = list(range(0, len(masks), width))
    rng.shuffle(starts)
    counter = 0
    seen = [dict() for _ in range(bins)]
    for start in starts:
        lanes = masks[start:start+width]
        votes = [sum(((value >> b) & 1) << i for i, value in enumerate(lanes))
                 for b in range(bins)]
        total = sum(v.bit_count() << (8*b) for b, v in enumerate(votes))
        prior = counter
        counter += total
        assert counter < 2**32
        for i, value in enumerate(lanes):
            prefix = sum((v & ((1 << i)-1)).bit_count() << (8*b)
                         for b, v in enumerate(votes))
            for b in range(bins):
                if value & (1 << b):
                    slot = ((prior+prefix) >> (8*b)) & 255
                    assert slot not in seen[b]
                    seen[b][slot] = start+i
    for b, slots in enumerate(seen):
        expected = {i for i, value in enumerate(masks) if value & (1 << b)}
        assert set(slots.values()) == expected
        assert set(slots) == set(range(len(expected)))
        assert ((counter >> (8*b)) & 255) == len(expected)


if __name__ == "__main__":
    rng = random.Random(38)
    cases = 0
    for width in (4, 8, 16, 32, 64, 128):
        for n in range(1, 65):
            for bins, choices in [(2, [0, 1, 2, 3]), (4, [0, 1, 2, 4, 8])]:
                for value in choices:
                    check([value]*n, width, bins, rng)
                    cases += 1
                for _ in range(16):
                    check(rng.choices(choices, k=n), width, bins, rng)
                    cases += 1
    print(cases, "cases passed")
