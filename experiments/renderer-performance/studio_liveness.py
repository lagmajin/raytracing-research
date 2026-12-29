"""Count live DXIL SSA values, not physical registers, in dxc -dumpbin output."""
from collections import defaultdict
import json
import re
import subprocess


def profile(text):
    body = text.split("define void @main() {", 1)[1].split("\n}", 1)[0]
    blocks = {0: []}
    successors = defaultdict(set)
    incoming = defaultdict(set)
    block = 0
    for line in body.splitlines():
        label = re.match(r"; <label>:(\d+)", line)
        if label:
            block = int(label[1])
            blocks[block] = []
            continue
        op = line.split(";", 1)[0].strip()
        if not op:
            continue
        if op.startswith(("switch ", "indirectbr ", "invoke ")):
            raise ValueError("unsupported control flow")
        dest = re.match(r"%(\d+) = ", op)
        if dest:
            op = op[dest.end():]
        if op.startswith("phi "):
            pairs = re.findall(r"\[\s*([^,]+),\s*%(\d+)\s*\]", op)
            assert len(pairs) == op.count("[") and pairs
            for value, pred in pairs:
                if value.startswith("%"):
                    incoming[int(pred), block].add(int(value[1:]))
            uses = set()
        else:
            successors[block].update(map(int, re.findall(r"label %(\d+)", op)))
            uses = set(map(int, re.findall(r"%(\d+)", re.sub(r"label %\d+", "", op))))
        blocks[block].append((int(dest[1]) if dest else None, uses, op.startswith("phi ")))
    assert all(b in successors[a] for a,b in incoming)
    before = {b:set() for b in blocks}
    peaks = []
    while True:
        peaks.clear()
        changed = False
        for b in reversed(blocks):
            live = set()
            for target in successors[b]:
                live.update(before[target], incoming[b,target])
            for dest, uses, is_phi in reversed(blocks[b]):
                # All phis are assigned simultaneously on entry.
                if not is_phi:
                    peaks.append(len(live))
                live.discard(dest)
                live.update(uses)
            if before[b] != live:
                before[b] = live
                changed = True
        if not changed:
            break
    assert not before[0]
    return dict(blocks=len(blocks), instructions=len(peaks), peak=max(peaks),
                total_live=sum(peaks), above64=sum(x>64 for x in peaks))


if __name__ == "__main__":
    prefix = "build-hybrid-preview-dxr/pathtrace.dxil.wave.checker."
    print(json.dumps({k:profile(subprocess.check_output(["dxc","-dumpbin",prefix+k], text=True))
                      for k in ["1","r16","r17"]}))
