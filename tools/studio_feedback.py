"""Feedback between offline renders. Only compare the qualified route and its control."""
import json
import math
import re
import tempfile
import time
from pathlib import Path
from statistics import median


def start(path, record, api):
    preferred = record['selected']
    rows = record['rows']
    # A slow but still faster-than-control dispatch is not a reason to switch.
    target = max(median(r['ms'] for r in rows[preferred]),
                 median(r['ms'] for r in rows['original']) / 1.3)
    if not math.isfinite(target) or target <= 0:
        raise ValueError('Invalid calibration')
    state_path = path.with_suffix('.load.json')
    stamp = path.stat().st_mtime_ns
    state = {}
    try:
        data = json.loads(state_path.read_text())
        if (isinstance(data, dict) and data.get('stamp') == stamp
                and 0 <= time.time()-data['time'] < 300):
            state = data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(path=state_path, calibration=path, stamp=stamp, api=api, target=target,
                state=state)


def advance(state, target, ms, wall):
    """Two slow jobs trigger two control jobs. Recheck preferred after cooldown."""
    if state.get('hold', 0) > 0:
        return dict(control=state['control'], hold=state['hold']-1) if state['hold'] > 1 else {}
    if state.get('control'):
        if 'probe' not in state:
            return dict(state, probe=[ms, wall])
        gpu, elapsed = state['probe']
        # Require a material improvement in both recent GPU and end-to-end cost.
        keep = (gpu+ms < .9*state['slow_ms'] and elapsed+wall < .97*state['slow_wall'])
        return dict(control=keep, hold=4)
    if ms <= target*1.3:
        return {}
    if 'slow_ms' in state:
        return dict(control=True, slow_ms=state['slow_ms']+ms, slow_wall=state['slow_wall']+wall)
    return dict(slow_ms=ms, slow_wall=wall)


def finish(run, log, wall):
    marker = b'gpu_dispatch_ms' if run['api']=='dxr' else b'workload_ms'
    match = re.search(marker+rb'=([0-9.eE+-]+)', log)
    if not match:
        return
    tmp = None
    try:
        ms = float(match[1])
        if not 0 < ms < math.inf or run['calibration'].stat().st_mtime_ns != run['stamp']:
            return
        state = advance(run['state'], run['target'], ms, wall)
        path = run['path']
        if not state and not run['state']:
            return
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w') as stream:
            tmp = Path(stream.name)
            json.dump(dict(state, stamp=run['stamp'], time=time.time()), stream, allow_nan=False)
        tmp.replace(path)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        # A stale or unwritable timing cache must not invalidate a completed frame.
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
