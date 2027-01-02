"""Single-frame front end for scenes and models. All paths are relative to the caller."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np

from pfm import read_pfm
import studio_profiles

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/renderer-performance'))
from studio_parallel_png import write_png


def executable(api,build):
    name={'cpu':'rt_render','dxr':'rt_dxr','vulkan':'rt_nri_vk_gbuffer_probe'}[api]
    if os.name=='nt':
        name+='.exe'
    for folder in (build/'Release',build):
        if (folder/name).is_file():
            return folder/name
    raise FileNotFoundError(f'{name} missing in {build}. Specify --build.')


def command(a,film,studio,*,inline=False,feedback=None):
    build=a.build
    if build is None:
        build=ROOT/('build-hybrid-preview-'+('vulkan' if a.backend=='vulkan' else 'dxr'))
        if a.backend=='cpu' and not (build/'Release').exists():
            build=ROOT/'build'
    exe=executable(a.backend,build)
    env={k:v for k,v in os.environ.items() if not k.startswith('RT_')}
    if a.backend=='vulkan':
        spv=build/'nri-shaders'
        cmd=[exe,a.scene,spv/'nri_gbuffer.vert.spv',spv/'nri_gbuffer.frag.spv',
             '--position-mode','ray-plane','--direct-shadow',spv/'nri_hybrid_direct_shadow.comp.spv',
             film,'--no-visibility','--allow-ambiguous-edges','--indirect-bounces',str(a.depth-1),
             '--indirect-samples',str(a.spp),'--area-samples','1']
        if not studio and not inline:
            cmd+=['--path-global']
    else:
        cmd=[exe,a.scene,film,str(a.spp),str(a.seed),str(a.depth)]
        if a.backend=='dxr':
            cmd+=['--no-stats']
            if not studio and not inline:
                cmd+=['--path-global']
    if a.guides:
        cmd+=['--denoise-aov',a.guides]
    study=getattr(a,'path_study',None)
    aux=getattr(a,'shadow_aux',None)
    # Keep explicit study controls serial unless a parallel variant is selected.
    serial=getattr(a,'serial_bvh',False)
    if serial and (a.backend!='cpu' or aux in ('parallel','parallel_scan')):
        raise ValueError('--serial-bvh requires a compatible CPU mode')
    if a.backend=='cpu' and not (serial or aux or studio or inline or study):
        env['RT_MAIN_PARALLEL']='1'
    if aux:
        if (inline or studio or study or a.guides or getattr(a,'capture',False)
                or getattr(a,'profile','production')!='production'
                or getattr(a,'scene_memory','auto')!='auto'
                or getattr(a,'preparation','auto')!='auto'):
            raise ValueError('Auxiliary shadow BVH requires a standard offline Production beauty render')
        if a.backend=='cpu':
            if aux=='deeper':raise ValueError('deeper requires a GPU backend')
            if aux in ('parallel','parallel_scan'):env['RT_MAIN_PARALLEL']='1'
            if aux in ('bits','prefetch','parallel_scan'):
                env['RT_SHADOW_SCAN']='1' if aux=='bits' else '2'
                aux='fixed'
            if aux=='parallel':aux='native'
            if aux!='native':
                env['RT_CPU_SHADOW8']=aux
        else:
            if aux in ('parallel','parallel_scan','bits','prefetch'):raise ValueError('CPU-only shadow study')
            if a.spp*a.depth>128 or a.depth<2:
                raise ValueError('Shadow experiments need depth >=2 and spp * depth <=128')
            variant='native' if aux=='native' else 'oriented' if aux in ('dobb','both') else 'fixed'
            if aux=='deeper':
                variant='deeper'
                aux='fixed'
            prefix=ROOT/'out/aux-frames'/variant
            suffixes=[''] if a.backend=='vulkan' else [c+str(i) for c in ('.','.checker.') for i in range(3)]
            if not all(Path(str(prefix)+'.wave'+s).is_file() for s in suffixes):
                raise FileNotFoundError('Run python experiments/renderer-performance/build_aux_frames.py first')
            env.update(RT_GRID_WAVE=str(prefix),RT_FAST_LOAD='1')
            if aux!='native':
                env['RT_SHADOW8']=aux
    tuned='original'
    memory=getattr(a,'gpu_memory','original')
    if memory=='auto':
        # Keep interactive, guide, study and custom routes independent of offline placement.
        automatic=(a.backend in ('dxr','vulkan') and not (inline or aux or study or a.guides)
                   and getattr(a,'profile','production')=='production'
                   and not getattr(a,'capture',False) and not getattr(a,'cuda_oidn',False)
                   and all(getattr(a,k,'auto')=='auto' for k in ('scene_memory','preparation','device_start')))
        memory='original'
        if automatic:
            if studio:
                memory='pack' if a.backend=='dxr' else 'ray-hot'
                # Only the independent shadow dispatch changes shape. Primary
                # and continuation queues retain their original 8x8 layout.
                env['RT_STUDIO_LOCAL']='32' if a.backend=='dxr' else '128'
            else:
                memory='all' if a.backend=='dxr' else 'lean'
    if not study:
        history={}
        route=studio_profiles.select(a,studio,inline,history=history)
        if memory=='original' and not inline and route=='base' and not a.guides and not getattr(a,'capture',False):
            tuned=studio_profiles.preparation_route(a,studio,history,feedback)
            if tuned.startswith('gpu-'):
                memory=tuned[4:]
                tuned='original'
    if studio:
        if os.environ.get('RAY_STUDIO_MESH_NEE') == '1':
            env['RT_STUDIO_MESH_NEE'] = '1'
        env.update(RT_STUDIO_NATIVE='1',RT_STUDIO_INDIRECT='1',RT_STUDIO_LUT='1',
                   RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
        if a.backend=='dxr':
            cmd+=['--compact-mesh']
            # Preserve the shading route. Only schedule cold offline device creation.
            schedule=getattr(a,'device_start','auto')
            if not inline and (schedule in ('after-load','tail') or
                    tuned=='local'):
                env['RT_LATE_DEVICE']='1' if schedule=='after-load' else 'tail'
        cmd+=['--local-scene','--pipeline-setup','--path-wave','--path-adaptive','--path-studio']
    if not study:
        studio_profiles.configure(a,studio,inline,cmd,env,route=route)
    if study:
        if a.backend=='cpu' or inline or a.guides:
            raise ValueError('Path studies require offline GPU beauty output')
        if not studio:
            studio_profiles.local_study(cmd,env,study)
        else:
            for key in ('RT_STUDIO_NTC','RT_STUDIO_GLASS','RT_STUDIO_INDIRECT','RT_STUDIO_LUT'):
                env.pop(key,None)
            env['RT_PATH_STUDY']=study
    placement=getattr(a,'scene_memory','auto')
    if placement=='auto':
        placement=tuned
    if placement in ('local','wide','compact'):
        if a.backend=='cpu' or inline:
            raise ValueError('Local scene placement requires offline GPU rendering')
        if '--local-scene' not in cmd:
            cmd.append('--local-scene')
    host_packed=placement=='host-packed'
    if host_packed:
        if studio:
            raise ValueError('Host-packed requires a standard scene')
        placement='compact'
    if placement in ('wide','compact'):
        if (a.backend!='vulkan' or study or a.guides or getattr(a,'capture',False)
                or (placement=='compact' and any(k in env for k in ('RT_BIN_LAYOUT','RT_PATH_STUDY','RT_STUDIO_BUDGET')))
                or getattr(a,'profile','production') not in ('production','balanced')):
            raise ValueError('Ray-only scene placement requires a compatible Vulkan Wavefront beauty shader')
        cmd+=['--direct-mode','full-ray','--ray-only']
        if placement=='compact':
            cmd.append('--packed-vertices')
    preparation=getattr(a,'preparation','auto')
    if preparation=='auto':
        preparation='lean' if tuned!='original' else 'original'
    if preparation!='original':
        if inline or study or a.guides or getattr(a,'capture',False) or ('--local-scene' not in cmd and not (host_packed and preparation=='lean')):
            raise ValueError('Lean preparation requires offline GPU beauty with local scene buffers')
        if '--pipeline-setup' not in cmd:
            cmd.append('--pipeline-setup')
        env.update(RT_FAST_LOAD='1',RT_RETIRE_SCRATCH='1')
        if a.backend=='vulkan':
            env['RT_EARLY_GEOMETRY' if preparation=='stream' else 'RT_PREPARE_VERTICES']='1'
        elif preparation=='stream':
            raise ValueError('Early vertex transfer requires Vulkan')
    # Both offline renders and the resident viewport use this launcher.
    policy=getattr(a,'obj_memory','auto')
    if policy=='auto':
        policy='original' if aux or study else ('batch' if a.backend=='vulkan' else 'arena')
    if policy in ('batch','arena'):
        env['RT_FAST_LOAD']='1'
    if policy=='arena':
        env.update(RT_OBJ_BALANCE='1',RT_OBJ_ARENA='1')
    if memory in ('hot','metadata','ray-hot','virtual'):
        if a.backend!='vulkan' or (studio and memory in ('hot','metadata')) or inline or study or aux or route!='base' or a.guides:
            raise ValueError('Selective residency requires standard offline Vulkan beauty')
        if memory=='virtual':
            import hashlib
            # Feedback contains no texels. A changed camera or sample budget
            # starts a new working set. Stale assets can only change hit rate.
            key=hashlib.sha256(a.scene.read_bytes())
            if studio:key.update(a.scene.with_suffix(".wfl").read_bytes())
            # The editor writes a new sibling .rt for each render.
            key.update(repr((str(a.scene.resolve().parent),a.spp,a.depth,a.seed,1024)).encode())
            folder=ROOT/'out'/'studio-vt'
            folder.mkdir(parents=True,exist_ok=True)
            env['RT_VT_FILE']=str(folder/(key.hexdigest()+'.mask'))
        if memory in ('ray-hot','virtual'):
            cmd+=['--direct-mode','full-ray','--ray-only','--packed-vertices']
        else:
            env['RT_HOT_STREAM']=memory
        memory='all'
    if memory!='original':
        if (inline and memory not in ('local','pool')) or a.backend=='cpu' or aux or study or host_packed:
            raise ValueError('GPU memory modes require offline GPU rendering with local scene data')
        if not inline and memory!='lean' and '--local-scene' not in cmd:cmd.append('--local-scene')
        if memory in ('pool','all'):env['RT_SCENE_POOL']='1'
        if memory in ('pack','all','lean'):env['RT_AS_PACK']='1'
        if memory in ('release','all','lean'):
            env.update(RT_STAGE_RELEASE='1',RT_RETIRE_SCRATCH='1')
            if '--pipeline-setup' not in cmd:cmd.append('--pipeline-setup')
    fiber=getattr(a,'fiber_shadow','default')
    if fiber=='auto':
        fiber='stable' if a.backend=='dxr' else 'default'
    forest=getattr(a,'fiber_blas','single')
    if getattr(a,'serialize_gpu',False):
        if a.backend!='vulkan' or not studio or inline or a.guides or getattr(a,'profile','production')!='production' or getattr(a,'cuda_oidn',False):
            raise ValueError('Shared GPU gate requires offline Vulkan Production WFL beauty')
        # Existing native gate covers queue submission through fence completion,
        # shared only by cooperating local processes. No CPU-side scene lock.
        env['RT_STUDIO_SLICE']='64'
    leaf=getattr(a,'fiber_leaf',4096)
    if forest=='auto' and studio and a.backend in ('dxr','vulkan'):
        import studio_fiber
        leaf=studio_fiber.lookup(a)
        forest='spatial' if leaf else 'single'
        if leaf in studio_fiber.FRAMES:
            forest,leaf=leaf,4096
    if forest=='guided':
        import studio_fiber
        plan=getattr(a,'fiber_plan',None) or studio_fiber.read_plan(a)
        if studio_fiber.valid_plan(plan) and leaf==4096:
            env['RT_FIBER_PLAN']=plan
        else:
            forest='oriented32'
    queue=getattr(a,'wave_queue','original')
    if getattr(a,'diffuse_rr',False):
        if queue!='original' or fiber!=('stable' if a.backend=='dxr' else 'default'):
            raise ValueError('Diffuse roulette requires the original queue and automatic hair shadows')
        fiber='diffuse-rr'
    if queue!='original':
        if fiber not in ('default','stable') or (fiber=='stable' and a.backend!='dxr'):
            raise ValueError('Queue layouts require the standard API-specific hair policy')
        fiber=queue+'-queue'
    if fiber!='default' or forest!='single':
        if (not studio or inline or study or aux or a.guides or a.backend not in ('dxr','vulkan')
                or getattr(a,'profile','production')!='production' or getattr(a,'cuda_oidn',False)
                or getattr(a,'capture',False) or route!='base'):
            raise ValueError('Fiber shadows require offline Production WFL GPU beauty')
        if forest!='single':
            env['RT_FIBER_FOREST']=forest
            env['RT_FIBER_LEAF']=str(leaf)
        if fiber!='default':env['RT_STUDIO_LOCAL']=fiber
    material=getattr(a,'material_kernel','original')
    if material!='original':
        if (a.backend!='vulkan' or not studio or inline or a.guides or
                env.get('RT_STUDIO_LOCAL')!='128' or getattr(a,'cuda_oidn',False)):
            raise ValueError('Material variants require Vulkan Production WFL with original queue and default shadows')
        if 'wrap' in material:env['RT_STUDIO_WRAP_ONCE']='1'
        if 'link' in material:env['RT_STUDIO_LINKS']='1'
        if 'depth' in material:env['RT_STUDIO_BOUNCE']='1'
    if getattr(a,'studio_timings',False) and studio:
        env.update(RT_STUDIO_TIMING='1', RT_STUDIO_STAGES='1')
    return cmd,env


def prepare_fiber_plan(a,film,studio):
    # Explicit guided mode only. Auto never starts a pilot unprompted.
    import copy
    import studio_fiber
    if getattr(a,'fiber_leaf',4096)!=4096:
        raise ValueError('Guided mode requires 4096-strand leaves')
    plan=studio_fiber.read_plan(a)
    if not plan:
        pilot=copy.copy(a)
        pilot.wave_queue='original'
        pilot.diffuse_rr=False
        pilot.material_kernel='original'
        pilot.fiber_blas='oriented32'
        pilot.fiber_shadow='traffic-stable' if a.backend=='dxr' else 'traffic'
        path=film.with_suffix('.traffic.pfm')
        cmd,env=command(pilot,path,studio)
        env.update(RT_STUDIO_FRAMES='1',RT_STUDIO_TIMING='1')
        result=subprocess.run(cmd,env=env,cwd=ROOT,capture_output=True,check=True)
        log=(result.stdout+result.stderr).decode(errors='replace')
        try:
            data=studio_fiber.decode_traffic(read_pfm(path,dtype=np.float32),log)
        except ValueError as error:
            print('Fiber pilot fallback to 32:',error,file=sys.stderr)
            a.fiber_blas='oriented32'
            return
        plan=data['plan']
        dest=studio_fiber.profile(a)
        if dest:
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w',dir=dest.parent,delete=False) as f:
                json.dump(data,f)
            Path(f.name).replace(dest.with_suffix('.visits'))
    a.fiber_plan=plan


def render(a,film,studio):
    if getattr(a,'fiber_blas',None)=='guided':
        prepare_fiber_plan(a,film,studio)
    feedback={}
    cmd,env=command(a,film,studio,feedback=feedback)
    if getattr(a,'dxr_flow',False):
        if not studio or a.backend!='dxr':
            raise ValueError('--dxr-flow requires DXR Studio')
        env.update(RT_STUDIO_PACE='1')
    if getattr(a,'gpu_quiet',False) and a.backend in ('dxr','vulkan'):
        from studio_auto import schedule
        waited,busy=schedule(3.,limit=45,consecutive=2)
        print(f'GPU admission wait_s={waited:.3f} last_busy_pct={busy}',file=sys.stderr)
    if not feedback:
        subprocess.run(cmd,env=env,check=True,cwd=ROOT)
        return
    import studio_feedback
    env['RT_STUDIO_TIMING']='1'
    start=time.perf_counter()
    result=subprocess.run(cmd,env=env,cwd=ROOT,capture_output=True)
    wall=time.perf_counter()-start
    sys.stdout.buffer.write(result.stdout)
    sys.stderr.buffer.write(result.stderr)
    result.check_returncode()
    studio_feedback.finish(feedback,result.stdout+b'\n'+result.stderr,wall)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path)
    p.add_argument('output',type=Path,help='linear .pfm or display .png')
    p.add_argument('--backend',choices=['cpu','dxr','vulkan'],default='cpu')
    p.add_argument('--profile',choices=studio_profiles.PROFILES,default='production')
    p.add_argument('--serialize-gpu',action='store_true',help='Queue concurrent offline Vulkan WFL jobs on the shared submission gate')
    p.add_argument('--studio-timings',action='store_true',help='Collect GPU timestamps per Studio bounce for path cost profiling')
    p.add_argument('--diffuse-rr',action='store_true',help='Experimental diffuse continuation roulette, changes variance. Use --fiber-shadow auto')
    p.add_argument('--material-kernel',choices=['original','wrap','link','depth','wrap-link','wrap-depth'],
                   default='original',help='Experimental Vulkan WFL texture and light tree variants')
    p.add_argument('--wave-queue',choices=['original','packed','direct','shadow'],default='original',
                   help='Production WFL local dispatch. Uses stable DXR or standard Vulkan shadows.')
    p.add_argument('--fiber-leaf',type=int,choices=[512,1024,2048,4096,8192,16384,32768],default=4096)
    p.add_argument('--fiber-blas',choices=['single','spatial','contiguous','density','directions','rotate','oriented','oriented2','oriented8','oriented16','oriented32','oriented64','guided','adaptive','auto'],default='single',
                   help='Production WFL hair layout. Guided collects one pilot on cache miss')
    p.add_argument('--fiber-shadow',choices=['auto','default','transmit','knots','tau16','tau10','light','tau16-light','tau-safe','shared-dsm','bundle','pixel','stable','bundle-stable','axis','axis-stable','direct-cell','optical','obb','obb-stable','obb-lite','obb-lite-stable','bracket','bracket-wide'],
                   default='default',help='Studio fiber shadow experiments. Shared maps and optical cutoffs can change visibility or adaptive sampling.')
    p.add_argument('--route',choices=studio_profiles.ROUTES,default='base')
    p.add_argument('--path-study',choices=['base','split','gi','both','reservoir','hybrid','reuse','thin','tiles','residual','autogi','segment','cost'],
                   help='experimental adaptive local GPU paths, without NTC or Studio glass/indirect filter')
    p.add_argument('--preparation',choices=['auto','original','lean','stream'],default='auto',
                   help='Local GPU scenes: retire AS scratch, optionally submit vertices early on Vulkan')
    p.add_argument('--gpu-memory',choices=['auto','original','local','pool','pack','release','all','lean','hot','metadata','ray-hot','virtual'],default='original',
                   help='Offline GPU scene placement, shared heap, BLAS compaction or staging retirement')
    p.add_argument('--scene-memory',choices=['auto','original','local','wide','compact','host-packed'],default='auto',
                   help='Offline GPU scene buffers. Vulkan compact and host-packed use 32-byte ray-only vertices in local and host-visible buffers respectively.')
    p.add_argument('--device-start',choices=['auto','early','after-load','tail'],default='auto',
                   help='DXR Studio offline device initialization relative to scene loading')
    p.add_argument('--pipeline',choices=['auto','standard','studio'],default='auto')
    p.add_argument('--build',type=Path)
    p.add_argument('--spp',type=int,default=12)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--ev',type=float,default=0)
    p.add_argument('--blend-view',type=Path,help='Use a trusted Blender scene for OCIO PNG display, including RGB curves')
    p.add_argument('--dxr-flow',action='store_true',
                   help='Enable timing-based DXR Studio submission batches on supported local paths')
    p.add_argument('--gpu-quiet',action='store_true',
                   help='Wait up to about 3 s for two GPU load readings below 45%% before launch (single NVIDIA GPU)')
    p.add_argument('--studio-film-filter',action='store_true',help='Use Cycles Gaussian filtering with compatible Studio lights')
    p.add_argument('--studio-ggx-mix-bump',action='store_true',help='Experimental GGX mix bump with floating-point weights')
    p.add_argument('--studio-local-panel',action='store_true',help='Use proximity-weighted area light proposals with the Studio window guide')
    p.add_argument('--studio-pack-attributes',action='store_true',help='Preclassify Studio maps and pack roughness or tint alongside normals')
    p.add_argument('--studio-fine-mix-normals',action='store_true',help='Center small packed Mix normals on byte 128 (requires 16x gloss)')
    p.add_argument('--studio-boost-gloss-16x',action='store_true',help='Use 16x rare glossy proposals capped at 25%%')
    p.add_argument('--studio-boost-gloss-8x',action='store_true',help='Use 8x rare glossy proposals capped at 25%%')
    p.add_argument('--studio-boost-gloss',action='store_true',help='Oversample rare packed Beckmann lobes with likelihood compensation')
    p.add_argument('--studio-stratify-gloss',action='store_true',help='Stratify sparse packed Beckmann draws')
    p.add_argument('--studio-constant-tiles',action='store_true',help='Hoist constant Studio atlas tiles')
    p.add_argument('--studio-share-maps',action='store_true',help='Share identical Blender PFM maps')
    p.add_argument('--studio-filter-displaced-color',action='store_true',help='Filter layered displacement and albedo together')
    p.add_argument('--studio-layered-detail',action='store_true',
                   help='Experimental UV filtering and painted Beckmann detail (implies layered color)')
    p.add_argument('--studio-layered-color',action='store_true',
                   help='Bake supported painted Blender UV graphs into Studio material maps')
    p.add_argument('--studio-window-guide',action='store_true',
                   help='Guide diffuse paths to a planar sky window and stratify daylight selection')
    p.add_argument('--studio-sample-clamp',action=argparse.BooleanOptionalAction,
                   help='Import Cycles direct and indirect contribution limits (auto with analytic lights + emissive surfaces, two or more lights)')
    p.add_argument('--studio-emissive-surfaces',action='store_true',
                   help='Export constant emission and directional sky surfaces from Blender')
    p.add_argument('--studio-analytic-lights',action='store_true',
                   help='Import Blender SUN and supported lamp nodes, including shadow settings')
    p.add_argument('--cuda-oidn',type=Path,help='OpenImageDenoise.dll for Studio CUDA output')
    p.add_argument('--albedo-guide',action='store_true',help='guide CUDA OIDN through glass')
    p.add_argument('--size',type=int,nargs=2,help='Blender film gate override, otherwise native. Models default to 960 by 540')
    p.add_argument('--azimuth',type=float,default=20)
    p.add_argument('--elevation',type=float,default=15)
    p.add_argument('--fov',type=float,default=42)
    p.add_argument('--key',type=float,default=16)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--obj-memory',choices=['auto','original','batch','arena'],default='auto',
                   help='OBJ loading policy. Original preserves any fast load requested by the selected profile.')
    p.add_argument('--serial-bvh',action='store_true',help='Disable automatic CPU BVH parallel construction')
    p.add_argument('--shadow-aux',choices=['native','fixed','reinsert','dobb','both','morton','ploc','inline','split','inline_split','mini','auto_split','success','adaptive','parallel','bits','prefetch','parallel_scan','deeper'],
                   help='Experimental standard shadow BVH. GPU requires build_aux_frames.py.')
    p.add_argument('--guides',type=Path,help='CPU albedo and normal PFM prefix')
    a=p.parse_args()
    if a.route!='base' and a.profile!='custom':
        p.error('--route requires --profile custom')
    if a.profile!='production' and (a.path_study or a.cuda_oidn):
        p.error('Legacy studies and CUDA export use the production profile')
    if a.guides:
        if a.backend!='cpu': p.error('guides require CPU')
        a.guides=a.guides.resolve()
    if a.backend=='vulkan' and a.seed!=42: p.error('Vulkan uses an internal sequence')
    a.scene=a.scene.resolve(strict=True)
    a.output=a.output.resolve()
    if a.build: a.build=a.build.resolve()
    suffix=a.output.suffix.lower()
    blend=a.scene if a.scene.suffix.lower()=='.blend' else None
    if a.studio_film_filter and not (blend and a.studio_analytic_lights):
        p.error('--studio-film-filter requires Blender input and --studio-analytic-lights')
    if a.studio_local_panel and not a.studio_window_guide:
        p.error('--studio-local-panel requires --studio-window-guide')
    if a.studio_fine_mix_normals and not a.studio_boost_gloss_16x:
        p.error("--studio-fine-mix-normals requires --studio-boost-gloss-16x")
    if sum((a.studio_boost_gloss,a.studio_boost_gloss_8x,a.studio_boost_gloss_16x))>1:
        p.error("Select only one gloss boost")
    if (a.studio_boost_gloss or a.studio_boost_gloss_8x or a.studio_boost_gloss_16x) and not a.studio_stratify_gloss:
        p.error('--studio-boost-gloss requires --studio-stratify-gloss')
    if a.studio_stratify_gloss and not a.studio_pack_attributes:
        p.error('--studio-stratify-gloss requires --studio-pack-attributes')
    if a.studio_pack_attributes and not a.studio_constant_tiles:
        p.error('--studio-pack-attributes requires --studio-constant-tiles')
    if a.studio_ggx_mix_bump and not a.studio_constant_tiles:
        p.error('--studio-ggx-mix-bump requires --studio-constant-tiles')
    if a.studio_constant_tiles and not (blend and a.studio_layered_color and a.studio_layered_detail):
        p.error('--studio-constant-tiles requires Blender layered color and detail')
    if a.studio_share_maps and not blend:
        p.error('--studio-share-maps requires Blender input')
    if a.studio_filter_displaced_color and not a.studio_layered_detail:
        p.error('--studio-filter-displaced-color requires --studio-layered-detail')
    if a.studio_layered_detail and not blend:
        p.error('--studio-layered-detail requires Blender input')
    if a.studio_layered_color and not blend:
        p.error('--studio-layered-color requires Blender input')
    if a.studio_window_guide and (not blend or not a.studio_emissive_surfaces):
        p.error('--studio-window-guide requires Blender input and --studio-emissive-surfaces')
    if a.studio_sample_clamp is not None and not blend:
        p.error('--studio-sample-clamp requires Blender input')
    if a.studio_emissive_surfaces and not blend:
        p.error('--studio-emissive-surfaces requires Blender input')
    if a.studio_analytic_lights and not blend:
        p.error('--studio-analytic-lights requires Blender input')
    if blend:
        if a.backend=='cpu' or a.pipeline=='standard' or a.cuda_oidn:
            p.error('Direct Blender import requires DXR/Vulkan Studio without CUDA output')
        if suffix=='.png' and not a.blend_view:
            a.blend_view=blend
    elif not a.size:
        a.size=(960,540)
    if a.blend_view and (suffix!='.png' or a.cuda_oidn):
        p.error('--blend-view requires linear rendering followed by PNG export without --cuda-oidn')
    if suffix not in ('.pfm','.png'):
        p.error('expected .pfm or .png output')
    if a.spp<1 or a.depth<1 or not -32<=a.ev<=32 or (suffix=='.pfm' and a.ev):
        p.error('positive spp and depth required. EV in [-32,32] applies only to PNG.')
    has_lights=blend is not None or (a.scene.suffix.lower()==".rt" and a.scene.with_suffix('.wfl').is_file())
    studio=a.pipeline=='studio' or (a.pipeline=='auto' and has_lights)
    if studio and (a.backend=='cpu' or not has_lights):
        p.error('Studio requires a .wfl companion and DXR or Vulkan. Select --pipeline standard to ignore .wfl.')
    if a.path_study and (a.backend=='cpu' or a.guides or a.cuda_oidn or a.spp>64 or a.depth>16):
        p.error('Path studies need DXR/Vulkan, beauty only, <=64 spp and <=16 vertices')
    if a.preparation not in ('auto','original') and (a.cuda_oidn or a.backend=='cpu'):
        p.error('Offline preparation requires native GPU output')
    if a.gpu_memory not in ('auto','original') and (a.cuda_oidn or a.backend=='cpu' or a.guides or a.shadow_aux or a.path_study
            or a.scene_memory not in ('auto','original') or a.preparation not in ('auto','original')):
        p.error('GPU memory experiments require native GPU beauty without other placement or study options')
    if a.scene_memory not in ('auto','original') and (a.cuda_oidn or a.backend=='cpu'):
        p.error('Scene memory controls require native GPU output')
    if a.albedo_guide and not a.cuda_oidn:
        p.error('guide requires --cuda-oidn')
    if a.cuda_oidn and (not studio or suffix!='.png' or a.depth!=4 or a.build):
        p.error('CUDA output requires Studio PNG, depth 4 and the default build')
    pipeline='studio' if studio else 'standard'
    print(f'{a.backend} / {pipeline} / {a.spp} spp / depth {a.depth}',flush=True)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=a.output.parent) as folder:
        from render_import import prepare
        if blend:
            from blender_display import export_studio
            a.scene=Path(folder)/'scene.rt'
            export_studio(blend,a.scene,a.size,analytic_lights=a.studio_analytic_lights,
                          emissive_surfaces=a.studio_emissive_surfaces, sample_clamp=a.studio_sample_clamp,
                          window_guide=a.studio_window_guide,layered_color=a.studio_layered_color,
                          layered_detail=a.studio_layered_detail,film_filter=a.studio_film_filter,
                          fine_normals=a.studio_fine_mix_normals,
                          boost_gloss=16 if a.studio_boost_gloss_16x else 8 if a.studio_boost_gloss_8x else a.studio_boost_gloss,local_panel=a.studio_local_panel,pack_attributes=a.studio_pack_attributes,stratify_gloss=a.studio_stratify_gloss,
                          ggx_mix_bump=a.studio_ggx_mix_bump,constant_tiles=a.studio_constant_tiles,
                          share_maps=a.studio_share_maps,filter_displaced_color=a.studio_filter_displaced_color)
        a.scene=prepare(a,Path(folder))
        film=Path(folder)/'frame.pfm'
        if a.cuda_oidn:
            with a.scene.open(encoding='utf-8-sig') as f:
                size=next((line.split() for line in f if line.split()[:1]==['size']),None)
            if not size or len(size)<3 or min(map(int,size[1:3]))<=0:
                p.error('CUDA output requires an explicit size in the root scene')
            width,height=map(int,size[1:3])
            for key in list(os.environ):
                if key.startswith('RT_'): del os.environ[key]
            os.environ.update(RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
            dll=a.cuda_oidn.resolve(strict=True)
            lut=None
            from studio_png import StudioPNG
            os.chdir(ROOT)
            image=Path(folder)/'frame.png'
            with StudioPNG(a.backend,a.scene,a.spp,width,height,dll,lut,direct=True,
                           parallel=True,albedo=a.albedo_guide,ev=a.ev) as session:
                result=session.submit(image).result()
            image.replace(a.output)
            print(json.dumps(dict(output=str(a.output),elapsed_ms=(time.perf_counter()-start)*1000,**result)))
            return
        render(a,film,studio)
        rgb=read_pfm(film,dtype=np.float32)
        if a.blend_view:
            from blender_display import develop
            image=Path(folder)/'frame.png'
            develop(a.blend_view,film,image,a.ev)
            image.replace(a.output)
        elif suffix=='.png':
            x=np.maximum(rgb,0)*2.**a.ev
            x=x/(1+x)
            srgb=np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)
            image=Path(folder)/'frame.png'
            with ThreadPoolExecutor(16) as pool:
                write_png(image,np.rint(srgb[:,:,::-1]*255).astype(np.uint8),pool)
            image.replace(a.output)
        else:
            film.replace(a.output)
    print(json.dumps(dict(output=str(a.output),backend=a.backend,pipeline=pipeline,
        width=rgb.shape[1],height=rgb.shape[0],elapsed_ms=(time.perf_counter()-start)*1000)))


if __name__=='__main__':
    main()
