import csv
import sys
from collections import defaultdict
from statistics import median

groups = defaultdict(lambda: defaultdict(list))
with open(sys.argv[1] if len(sys.argv)>1 else "docs/measurements/edit.csv") as source:
    for row in csv.DictReader(source):
        assert float(row["max_delta"]) == int(row["wrong"]) == 0
        groups[row["radius"], row["independent"], row["tau"]][row["seed"]].append(row)
for key, seeds in groups.items():
    assert len(seeds) == 9
    ratios, hits = [], []
    for rows in seeds.values():
        assert [int(r["frame"]) for r in rows] == [1, 2, 3, 4]
        def total(field, start=0):
            return sum(float(r[field]) for r in rows[start:])
        hits.append(total("reused", 1) / total("rays", 1))
        ratios.append(total("cache_ms") / total("base_ms"))
    print(key, "reuse, time ratio, wins", round(median(hits), 3),
          round(median(ratios), 3), sum(x < 1 for x in ratios))
