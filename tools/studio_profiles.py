"""Ray Studio shared policy. One route owns the history layout per draw."""
from functools import lru_cache
import subprocess
import hashlib
import json
import re
from pathlib import Path

PROFILES = ('production','interactive','preview','balanced','reference','custom')
# Each key is an exclusive path, never arbitrary environment input.
STUDIO = {
    'bounded-vndf': ('BVNDF','1'), 'lens-strata': ('STRATA','1'),
    'weight-window': ('WINDOW','1'), 'surface-cache': ('SURFACE','1'),
    'irradiance-gradient': ('SURFACE','gradient'), 'area': ('AREA','guard'),
    'ears': ('EARS','compact'), 'fiber-shadow': ('STOCHASTIC','first'),
}
LOCAL = ('split','gi','both','reservoir','hybrid','reuse','thin','tiles','residual','autogi')
PILOTS = {'pilot-base':None,'pilot-nrc':'NRC','pilot-pt':'PT'}
LAYOUTS = ('packed','sorted','packed-sorted')
BIN_LAYOUTS = {'hot-bin':'hot', 'vector-bin':'vector'}
CALIBRATION = (*LAYOUTS,*BIN_LAYOUTS)
ROUTES = (*BIN_LAYOUTS,*PILOTS,*LAYOUTS,'base','segment','cost',*STUDIO,*LOCAL)


@lru_cache(maxsize=1)
def adapter():
    try:
        names = subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],
                                        text=True,stderr=subprocess.DEVNULL,timeout=2).splitlines()
        if len(names)==1:
            return names[0].strip()
    except (OSError,subprocess.SubprocessError):
        pass
    # Driver identity is a cache namespace, never a performance prediction.
    try:
        ids=subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',
            'Get-CimInstance Win32_VideoController | ForEach-Object { $_.PNPDeviceID + ":" + $_.DriverVersion }'],
            text=True,stderr=subprocess.DEVNULL,timeout=4).splitlines()
        return ids[0].strip() if len(ids)==1 else ''
    except (OSError,subprocess.SubprocessError):
        return ''


def needs_offline(opts,source):
    """Never let a resident preview silently discard an explicit study."""
    if (opts.get('fiber_shadow','default') not in ('auto','default') and opts.get('profile','production')=='production'
            and source.with_suffix('.wfl').is_file() and not opts.get('mix')):
        return True
    if opts.get('gpu_memory') in ('pack','release','all','lean','hot','metadata','ray-hot','virtual'):
        return True
    profile=opts.get('profile','production')
    if profile not in ('interactive','preview','custom','balanced'):
        return False
    studio=source.suffix.lower()=='.rt' and source.with_suffix('.wfl').is_file()
    if not studio:
        return profile!='balanced'
    return profile=='custom' and opts.get('route','base') not in LIVE


LIVE = ('base','segment','cost','bounded-vndf','lens-strata')


def select(a, studio, inline=False, *, history=None):
    profile = getattr(a,'profile','production')
    if profile not in PROFILES:
        raise ValueError('Invalid render profile')
    if a.backend=='cpu' or a.guides or getattr(a,'capture',False):
        return 'base'
    if profile=='custom':
        route=getattr(a,'route','base')
        if route not in ROUTES:
            raise ValueError('Invalid transport route')
        if (route in STUDIO or route in PILOTS) and not studio:
            raise ValueError('This technique needs Studio lights (.wfl)')
        if (route in LOCAL or route in LAYOUTS) and studio:
            raise ValueError('This technique requires standard geometry without Studio textures')
    elif profile=='balanced':
        route='base'
        if not inline and hasattr(a,'scene') and hasattr(a,'seed'):
            route=history_route(a,route,history=history)
    else:
        route={'interactive':'segment','preview':'cost'}.get(profile,'base')
    if inline and (not studio or route not in LIVE):
        return 'base'
    if route!='base' and (a.spp>64 or a.depth>16):
        if profile=='custom':
            raise ValueError('Experimental routes require <=64 spp and depth <=16')
        return 'base'
    return route


def local_study(cmd,env,route):
    cmd.remove('--path-global')
    cmd.append('--path-adaptive')
    env['RT_PATH_STUDY']=route


def configure(a,studio,inline,cmd,env,*,route=None):
    if route is None:
        route=select(a,studio,inline)
    if getattr(a,'profile','production')=='reference' and studio and not getattr(a,'capture',False):
        env.pop('RT_STUDIO_INDIRECT',None)
    if route=='base':
        return
    if route in PILOTS:
        # The research shader has its own history layout and no quality atlas.
        for key in ('NTC','GLASS','LUT','INDIRECT','NORMAL'):
            env.pop('RT_STUDIO_'+key,None)
        if PILOTS[route]:
            env['RT_STUDIO_'+PILOTS[route]]='1'
    elif route in BIN_LAYOUTS:
        env['RT_BIN_LAYOUT']=BIN_LAYOUTS[route]
    elif route in LAYOUTS:
        if 'packed' in route:
            cmd.append('--path-half')
        if 'sorted' in route:
            cmd.append('--path-wave-sort')
    elif route in ('segment','cost'):
        env['RT_STUDIO_BUDGET']=route
    elif studio:
        key,value=STUDIO[route]
        env['RT_STUDIO_'+key]=value
    else:
        local_study(cmd,env,route)


def history_file(a):
    device=adapter()
    if not device or getattr(a,'build',None):
        return None
    root=Path(__file__).resolve().parents[1]
    build=root/('build-hybrid-preview-'+a.backend)
    files=[build/'Release'/('rt_dxr.exe' if a.backend=='dxr' else 'rt_nri_vk_gbuffer_probe.exe')]
    if a.backend=='dxr':
        files.extend(sorted(build.glob('pathtrace.dxil.wave.*[012]')))
    else:
        files.extend(sorted((build/'nri-shaders').glob('nri_hybrid_direct_shadow.comp.spv.wave*')))
    key=hashlib.sha256(repr((device,a.backend,a.depth,a.spp,a.seed)).encode())
    lights=a.scene.with_suffix('.wfl')
    if lights.exists():
        key.update(lights.read_bytes())
        files.append(lights)
    for f in files:
        key.update(repr((f.name,f.stat().st_mtime_ns,f.stat().st_size)).encode())
    # Track local geometry and image metadata even if the root .rt is unchanged.
    assets=set()
    with a.scene.open('rb') as fp:
        for line in fp:
            line=line.partition(b'#')[0].strip()
            if not line:
                continue
            key.update(line+b'\n')
            if re.match(rb'(obj|[a-z-]+-map|envmap|include)\s',line):
                fields=line.split()
                idx=1 if fields[0] in (b'envmap',b'include') else 2
                if len(fields)<=idx or fields[0]==b'include':
                    return None
                asset=Path(fields[idx].decode())
                if asset.anchor or '..' in asset.parts:
                    return None
                assets.add(asset)
    for asset in sorted(assets):
        stat=(a.scene.parent/asset).stat()
        key.update(repr((asset,stat.st_mtime_ns,stat.st_size)).encode())
    return root/'out/studio-history'/(key.hexdigest()+'.json')


def lookup(a, history):
    # One scene scan per command, never reuse a key across commands.
    if history is None:
        return history_file(a)
    if 'key' not in history:
        history['key']=history_file(a)
    return history['key']


def history_route(a, fallback='base', *, history=None):
    try:
        path=lookup(a,history)
        if path:
            record=json.loads(path.read_text())
            allowed=tuple(BIN_LAYOUTS) if a.scene.with_suffix('.wfl').exists() else CALIBRATION
            if isinstance(record,dict) and record.get('route') in ('base',*allowed):
                return record['route']
    except (OSError,ValueError,TypeError,AttributeError):
        pass
    return fallback


def preparation_file(a,history):
    path=lookup(a,history)
    return path.with_suffix('.prep.json') if path else None


def preparation_route(a,studio,history,feedback=None):
    if (getattr(a,'profile','production')!='balanced' or a.backend not in ('dxr','vulkan')
            or any(getattr(a,k,'auto')!='auto' for k in ('scene_memory','device_start','preparation'))
            or a.scene.with_suffix('.wfl').is_file()!=studio):
        return 'original'
    try:
        path=preparation_file(a,history)
        if path:
            record=json.loads(path.read_text())
            allowed=('local',)
            if a.backend=='vulkan':
                allowed=('wide','compact') if studio else ('wide','compact','host-packed')
                if not studio:
                    allowed+=('gpu-hot','gpu-ray-hot')
            allowed+=('gpu-local','gpu-pool','gpu-pack','gpu-release','gpu-all','gpu-lean')
            if (isinstance(record,dict) and record.get('version')==1 and record.get('key')==path.name
                    and record.get('selected') in allowed):
                if feedback is not None and record.get('rows'):
                    import studio_feedback
                    feedback.update(studio_feedback.start(path,record,a.backend))
                    if feedback['state'].get('control'):
                        return 'original'
                return record['selected']
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        pass
    return 'original'
