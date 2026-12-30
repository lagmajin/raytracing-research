"""Ray Studio shared policy. One route owns the history layout per draw."""
from functools import lru_cache
import subprocess

PROFILES = ('production','interactive','preview','balanced','reference','custom')
# Each key is an exclusive path, never arbitrary environment input.
STUDIO = {
    'bounded-vndf': ('BVNDF','1'), 'lens-strata': ('STRATA','1'),
    'weight-window': ('WINDOW','1'), 'surface-cache': ('SURFACE','1'),
    'irradiance-gradient': ('SURFACE','gradient'), 'area': ('AREA','guard'),
    'ears': ('EARS','compact'), 'fiber-shadow': ('STOCHASTIC','first'),
}
LOCAL = ('split','gi','both','reservoir','hybrid','reuse','thin','tiles','residual','autogi')
ROUTES = ('base','segment','cost',*STUDIO,*LOCAL)


@lru_cache(maxsize=1)
def adapter():
    try:
        names = subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],
                                        text=True,stderr=subprocess.DEVNULL,timeout=2).splitlines()
        return names[0].strip() if len(names)==1 else ''
    except (OSError,subprocess.SubprocessError):
        return ''


def needs_offline(opts,source):
    """Never let a resident preview silently discard an explicit study."""
    profile=opts.get('profile','production')
    if profile not in ('interactive','preview','custom','balanced'):
        return False
    studio=source.suffix.lower()=='.rt' and source.with_suffix('.wfl').is_file()
    if not studio:
        return profile!='balanced'
    return profile=='custom' and opts.get('route','base') not in LIVE


LIVE = ('base','segment','cost','bounded-vndf','lens-strata')


def select(a, studio, inline=False):
    profile = getattr(a,'profile','production')
    if profile not in PROFILES:
        raise ValueError('Invalid render profile')
    if a.backend=='cpu' or a.guides or getattr(a,'capture',False):
        return 'base'
    if profile=='custom':
        route=getattr(a,'route','base')
        if route not in ROUTES:
            raise ValueError('Invalid transport route')
        if route in STUDIO and not studio:
            raise ValueError('This technique needs Studio lights (.wfl)')
        if route in LOCAL and studio:
            raise ValueError('This technique requires standard geometry without Studio textures')
    elif profile=='balanced':
        route=automatic(a,studio)
    else:
        route={'interactive':'segment','preview':'cost'}.get(profile,'base')
    if inline and (not studio or route not in LIVE):
        return 'base'
    if route!='base' and (a.spp>64 or a.depth>16):
        if profile=='custom':
            raise ValueError('Experimental routes require <=64 spp and depth <=16')
        return 'base'
    return route


def automatic(a,studio):
    # Conservative eligibility, never match file names or change scene parameters.
    if not studio or a.backend!='dxr' or a.spp!=4 or a.depth!=4:
        return 'base'
    if adapter()!='NVIDIA GeForce RTX 4070 Ti, 621.47':
        return 'base'
    with a.scene.open(encoding='utf-8-sig') as scene:
        for _ in range(64):
            fields=scene.readline().partition('#')[0].split()
            if fields[:1]==['size']:
                return 'segment' if fields[1:]==['1920','1080'] else 'base'
    return 'base'


def local_study(cmd,env,route):
    cmd.remove('--path-global')
    cmd.append('--path-adaptive')
    env['RT_PATH_STUDY']=route


def configure(a,studio,inline,cmd,env):
    route=select(a,studio,inline)
    if getattr(a,'profile','production')=='reference' and studio and not getattr(a,'capture',False):
        env.pop('RT_STUDIO_INDIRECT',None)
    if route=='base':
        return
    if route in ('segment','cost'):
        env['RT_STUDIO_BUDGET']=route
    elif studio:
        key,value=STUDIO[route]
        env['RT_STUDIO_'+key]=value
    else:
        local_study(cmd,env,route)
