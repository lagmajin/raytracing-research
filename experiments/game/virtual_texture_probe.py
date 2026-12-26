"""Fixed, intentionally tiny virtual-texture residency counterexample (Issue 63)."""
import json

FINE = {'A': .1, 'B': .9, 'C': .2, 'D': .8}
COARSE = {'A': .5, 'B': .5, 'C': .5, 'D': .5}
# (tile, ray kind); B appears through reflection, A is re-exposed in frame 2.
FRAMES = [[('A','direct'),('B','reflection')], [('C','direct'),('B','reflection')],
          [('A','direct'),('D','reflection')], [('A','direct'),('B','reflection'),('C','direct')]]
CAPACITY=2
TILE_BYTES=4


def simulate(mode):
    resident = list(FINE) if mode == 'all' else []  # oldest first
    pending = []
    transfers = waits = 0
    reports=[]
    for frame, accesses in enumerate(FRAMES):
        for tile in pending:
            if tile not in resident:
                if len(resident) == CAPACITY: resident.pop(0)
                resident.append(tile)
                transfers += 1
        pending=[]
        needed={tile for tile,_ in accesses}
        if mode == 'strict' and len(needed)>CAPACITY:
            reports.append({'frame':frame,'status':'capacity_exceeded','distinct_required':len(needed)})
            continue
        errors=[]
        missed=[]
        requested=[]
        # Strict pins all required pages throughout the evaluation.
        if mode == 'strict':
            for tile in sorted(needed):
                if tile not in resident:
                    while len(resident) >= CAPACITY:
                        candidates=[x for x in resident if x not in needed]
                        if not candidates: raise RuntimeError('no evictable tile')
                        resident.remove(candidates[0])
                    resident.append(tile)
                    transfers += 1
                    waits += 1
        # All accesses in a frame use the same resident state; requests are
        # deduplicated and become available at the next frame boundary.
        for tile,kind in accesses:
            hit=tile in resident
            if not hit:
                missed.append(kind+':'+tile)
                if mode == 'feedback' or (mode == 'prediction' and kind == 'direct'):
                    if tile not in requested: requested.append(tile)
            value=FINE[tile] if hit else COARSE[tile]
            errors.append((value-FINE[tile])**2)
        if mode in ('feedback','prediction'): pending=requested
        for tile,_ in accesses:
            if tile in resident and mode != 'all': resident.remove(tile); resident.append(tile)
        reports.append({'frame':frame,'status':'rendered','missing':missed,
                        'requests':requested,'mse':sum(errors)/len(errors)})
    # coarse storage is counted for all streamed modes; these are toy bytes,
    # not real VRAM or transfer measurements.
    return {'mode':mode,'coarse_bytes':0 if mode=='all' else len(COARSE)*TILE_BYTES,
            'fine_capacity_bytes':len(FINE)*TILE_BYTES if mode=='all' else CAPACITY*TILE_BYTES,
            'transferred_pages':transfers,'strict_waits':waits,'frames':reports}


if __name__ == '__main__':
    results=[simulate(x) for x in ('all','strict','feedback','prediction')]
    assert all(f['mse']==0 for f in results[0]['frames'])
    assert results[1]['frames'][3]['status']=='capacity_exceeded'
    assert 'reflection:B' in results[2]['frames'][0]['missing']
    assert 'direct:A' in results[2]['frames'][2]['missing']
    assert 'reflection:B' in results[3]['frames'][3]['missing']
    print(json.dumps(results,indent=2))
