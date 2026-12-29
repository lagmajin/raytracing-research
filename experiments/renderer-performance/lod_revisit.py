"""Delayed paired audits for unchanged GPU/scene fingerprints."""
import math
import time
from statistics import mean

from resident_lod import MODES

DAY = 86400


def survives(default, candidate):
    return (len(default)==len(candidate)==2 and
            all(0 < x < y for x,y in zip(candidate,default)) and
            mean(candidate)<=.95*mean(default))


def eligible(data, now):
    """Never extend beyond a week from the last complete sweep."""
    try:
        return (data["winner"] in MODES and data["opponent"] in MODES and
                data["winner"]!=data["opponent"] and
                "default" in (data["winner"],data["opponent"]) and
                0<=now-data["swept"]<7*DAY and 0<=now-data["when"]<7*DAY)
    except (TypeError,KeyError):
        return False


def passive_visit(data, now):
    """Middle visits can use a single ordinary render without a resident warmup."""
    if not eligible(data,now):
        return False
    audit = data.get("audit")
    try:
        return (isinstance(audit,dict) and audit["visit"] in (1,2) and
                0<=now-audit["start"]<DAY and len(audit["rows"])==1)
    except (TypeError,KeyError):
        return False


def revisit(session, data, now=None):
    """Return None to require immediate retuning. The requested beauty counts
    as one side of each audit. Never promote an unverified challenger."""
    now = time.time() if now is None else now
    if not eligible(data,now):
        return None
    mode,other = data["winner"],data["opponent"]
    audit = data.get("audit",{})
    if (not isinstance(audit,dict) or not isinstance(audit.get("visit",0),int)
            or not isinstance(audit.get("rows",[]),list)
            or not isinstance(audit.get("start",0),(float,int))):
        return None
    if not 0 <= now-audit.get("start",0) < DAY:
        audit = {}
    visit = audit.get("visit",0)+1
    rows = audit.get("rows",[])
    if visit not in range(1,5) or len(rows)!=int(visit>1):
        return None
    # Delay the reverse pair to the deadline. Middle visits need no extra draw.
    if visit==4:
        opponent = session.measure(other)
    ms = session.measure(mode,True)
    if visit==1:
        opponent = session.measure(other)
    if visit in (1,4):
        rows = rows + [{mode:ms,other:opponent}]
    if visit<4:
        data["audit"] = dict(start=audit.get("start",now),visit=visit,rows=rows)
    else:
        challenger = other if mode=="default" else mode
        try:
            base = [r["default"] for r in rows]
            trial = [r[challenger] for r in rows]
            if not all(math.isfinite(t) and t>0 for t in base+trial):
                return None
            if survives(base,trial)!=(mode!="default"):
                return None
        except (TypeError,KeyError):
            return None
        data.pop("audit",None)
        data.update(when=now,last_audit=rows)
    return dict(mode=mode,ms=ms,visit=visit,extra_draws=int(visit in (1,4)))
