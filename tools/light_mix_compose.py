"""Recompose unit-white Light Mix PFM layers, optionally using keyframes."""
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

from pfm import read_pfm


def rgb(value,label):
    if not isinstance(value,list) or len(value)!=3 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or x<0 for x in value):
        raise ValueError(f'{label} must be three finite nonnegative numbers')
    return np.asarray(value,dtype=np.float64)


def prepare(folder,stream=False):
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    if not isinstance(manifest,dict) or manifest.get('format') not in ('rt-light-mix-v1','rt-light-mix-v2'): raise ValueError('unsupported Light Mix manifest')
    w,h=manifest.get('width'),manifest.get('height')
    lights=manifest.get('lights')
    if type(w) is not int or type(h) is not int or w<1 or h<1 or not isinstance(lights,list):
        raise ValueError('invalid Light Mix dimensions or lights')
    def load(filename):
        if not isinstance(filename,str) or Path(filename).name!=filename:
            raise ValueError('layer must be a simple filename')
        pixels=read_pfm(folder/filename)
        if pixels.shape!=(h,w,3): raise ValueError('Light Mix layer dimensions differ')
        return pixels
    rest=load(manifest.get('remainder'))
    environment=load(manifest.get('environment')) if manifest['format']=='rt-light-mix-v2' else None
    layers=[]; defaults=[]; objects=[]
    for i,light in enumerate(lights):
        if not isinstance(light,dict) or light.get('index')!=i: raise ValueError('invalid light index')
        pixels=load(light.get('file'))
        layers.append(folder/light['file'] if stream else pixels)
        defaults.append(rgb(light.get('rgb'),f'light {i} RGB'))
        name=light.get('object','')
        if not isinstance(name,str): raise ValueError('invalid light object name')
        objects.append(name)
    return rest,environment,layers,np.asarray(defaults,dtype=np.float64).reshape(-1,3),objects


def scalar(value,label,nonnegative=False):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or (nonnegative and value<0):
        raise ValueError(f'{label} must be a finite'+(' nonnegative' if nonnegative else '')+' number')
    return float(value)


def sparse_indices(values,count,label):
    """Resolve JSON object keys as canonical decimal light indices."""
    if not isinstance(values,dict): raise ValueError(f'{label} must map light indices to values')
    for key,value in values.items():
        if not isinstance(key,str) or not key.isascii() or not key.isdecimal() or (len(key)>1 and key[0]=='0'):
            raise ValueError(f'{label} index must be a canonical nonnegative decimal string')
        try: index=int(key)
        except ValueError: raise ValueError(f'{label} index is too large') from None
        if index>=count: raise ValueError(f'{label} index {key} is out of range')
        yield index,value


def parse_components(obj,defaults,objects,has_environment):
    if not isinstance(obj,dict): raise ValueError('mix state must be an object')
    unknown=set(obj)-{'time','lights','objects','light_overrides','remainder','environment','light_intensity','light_intensity_overrides','object_intensity','light_tint','light_tint_overrides','object_tint','exposure_ev','solo_objects','solo_lights','mute_objects','mute_lights'}
    if unknown: raise ValueError(f'unknown state fields: {sorted(unknown)}')
    if 'lights' in obj:
        values=obj['lights']
        if not isinstance(values,list) or len(values)!=len(defaults): raise ValueError('lights must contain one RGB per layer')
        lights=np.asarray([rgb(v,f'light {i} RGB') for i,v in enumerate(values)]).reshape(-1,3)
    else: lights=defaults.copy()
    if 'objects' in obj:
        groups=obj['objects']
        if not isinstance(groups,dict): raise ValueError('objects must map names to RGB')
        for name,color in groups.items():
            if not name or name not in objects: raise ValueError(f'unknown light object {name!r}')
            value=rgb(color,f'object {name} RGB')
            for i,object_name in enumerate(objects):
                if object_name==name: lights[i]=value
    for index,value in sparse_indices(obj.get('light_overrides',{}),len(defaults),'light_overrides'):
        lights[index]=rgb(value,f'light {index} override RGB')
    rest=rgb(obj.get('remainder',[1,1,1]),'remainder')
    if 'environment' in obj and not has_environment: raise ValueError('environment requires a v2 Light Mix manifest')
    environment=rgb(obj['environment'],'environment') if 'environment' in obj else rest.copy()
    intensity=np.ones(len(defaults),dtype=np.float64)
    if 'light_intensity' in obj:
        values=obj['light_intensity']
        if not isinstance(values,list) or len(values)!=len(defaults): raise ValueError('light_intensity must contain one number per layer')
        intensity=np.asarray([scalar(v,f'light {i} intensity',True) for i,v in enumerate(values)])
    for index,value in sparse_indices(obj.get('light_intensity_overrides',{}),len(defaults),'light_intensity_overrides'):
        intensity[index]=scalar(value,f'light {index} intensity override',True)
    group_intensity=np.ones(len(defaults),dtype=np.float64)
    if 'object_intensity' in obj:
        groups=obj['object_intensity']
        if not isinstance(groups,dict): raise ValueError('object_intensity must map names to numbers')
        for name,value in groups.items():
            if not name or name not in objects: raise ValueError(f'unknown light object {name!r}')
            value=scalar(value,f'object {name} intensity',True)
            for i,object_name in enumerate(objects):
                if object_name==name: group_intensity[i]=value
    tint=np.ones((len(defaults),3),dtype=np.float64)
    if 'light_tint' in obj:
        values=obj['light_tint']
        if not isinstance(values,list) or len(values)!=len(defaults): raise ValueError('light_tint must contain one RGB multiplier per layer')
        tint=np.asarray([rgb(v,f'light {i} tint') for i,v in enumerate(values)]).reshape(-1,3)
    for index,value in sparse_indices(obj.get('light_tint_overrides',{}),len(defaults),'light_tint_overrides'):
        tint[index]=rgb(value,f'light {index} tint override')
    group_tint=np.ones((len(defaults),3),dtype=np.float64)
    if 'object_tint' in obj:
        groups=obj['object_tint']
        if not isinstance(groups,dict): raise ValueError('object_tint must map names to RGB multipliers')
        for name,value in groups.items():
            if not name or name not in objects: raise ValueError(f'unknown light object {name!r}')
            value=rgb(value,f'object {name} tint')
            for i,object_name in enumerate(objects):
                if object_name==name: group_tint[i]=value
    def selected(kind):
        names=obj.get(kind+'_objects',[])
        indices=obj.get(kind+'_lights',[])
        if not isinstance(names,list) or any(not isinstance(name,str) or not name or name not in objects for name in names):
            raise ValueError(f'{kind}_objects must be a list of known light object names')
        if not isinstance(indices,list) or any(type(i) is not int or i<0 or i>=len(defaults) for i in indices):
            raise ValueError(f'{kind}_lights must be a list of valid light indices')
        return {i for i,name in enumerate(objects) if name in names}.union(indices)
    solo=selected('solo')
    muted=selected('mute')
    enabled=np.asarray([float((not solo or i in solo) and i not in muted) for i in range(len(defaults))])
    exposure=scalar(obj.get('exposure_ev',0),'exposure_ev')
    if not -1022<=exposure<=1023: raise ValueError('exposure_ev must be between -1022 and 1023')
    return lights,rest,environment,intensity,group_intensity,tint,group_tint,enabled,exposure


def evaluate(components):
    lights,rest,environment,intensity,group_intensity,tint,group_tint,enabled,exposure=components
    with np.errstate(over='ignore',invalid='ignore'):
        scale=math.exp2(exposure)
        lights=lights*intensity[:,None]*group_intensity[:,None]*tint*group_tint*enabled[:,None]*scale
        rest=rest*scale
        environment=environment*scale
    if not np.isfinite(lights).all() or not np.isfinite(rest).all() or not np.isfinite(environment).all(): raise ValueError('mix settings exceed finite range')
    return lights,rest,environment


def parse_state(obj,defaults,objects,has_environment):
    return evaluate(parse_components(obj,defaults,objects,has_environment))


def settings(config,defaults,objects,when,has_environment):
    if config is None: return defaults,np.ones(3),np.ones(3)
    if not isinstance(config,dict): raise ValueError('mix config must be an object')
    if 'keyframes' not in config: return parse_state(config,defaults,objects,has_environment)
    if set(config)!={'keyframes'}: raise ValueError('keyframes config cannot contain other fields')
    frames=config['keyframes']
    if not isinstance(frames,list) or not frames: raise ValueError('keyframes must be nonempty')
    states=[]
    for frame in frames:
        if not isinstance(frame,dict) or isinstance(frame.get('time'),bool) or not isinstance(frame.get('time'),(int,float)) or not math.isfinite(frame['time']):
            raise ValueError('keyframe time must be finite')
        state=parse_components(frame,defaults,objects,has_environment)
        if states and frame['time']<=states[-1][0]: raise ValueError('keyframe times must increase')
        states.append((float(frame['time']),*state))
    if when<=states[0][0]: return evaluate(states[0][1:])
    if when>=states[-1][0]: return evaluate(states[-1][1:])
    for left,right in zip(states,states[1:]):
        if left[0]<=when<=right[0]:
            t=(when-left[0])/(right[0]-left[0])
            return evaluate(tuple(a*(1-t)+b*t for a,b in zip(left[1:],right[1:])))
    raise RuntimeError('keyframe interval not found')


def write(path,image):
    if not np.isfinite(image).all() or np.any(np.abs(image)>np.finfo(np.float32).max):
        raise ValueError('output exceeds finite float32')
    h,w=image.shape[:2]
    with path.open('xb') as f:
        f.write(f'PF\n{w} {h}\n-1.0\n'.encode('ascii'))
        f.write(np.ascontiguousarray(image[::-1],dtype='<f4').tobytes())


def compose_lobes(folder, manifest, config, overrides, when):
    """Use the existing animated Light Mix controls as multiplicative RGB gains."""
    sources = manifest["sources"]
    lobes = manifest["lobes"]
    if (not isinstance(sources, list) or sources != ["environment", "remainder"] +
            [f"light{i}" for i in range(len(sources)-2)] or
            lobes != ["diffuse","specular","reflection","refraction","sss","coat","visible"] or
            manifest.get("encoding") != "relative-rgb"):
        raise ValueError("invalid source or lobe list")
    if not isinstance(overrides, dict) or set(overrides)-set(lobes):
        raise ValueError("lobe settings must map known components to mix states")
    defaults = np.ones((len(sources)-2, 3))

    def gains(state):
        lights, rest, sky = settings(state, defaults, sources[2:], when, True)
        return np.vstack((sky, rest, lights))

    global_gain = gains(config)
    image = None
    for lobe in lobes:
        weights = global_gain * gains(overrides.get(lobe))
        for source, weight in zip(sources, weights):
            layer = read_pfm(folder / f"{source}.{lobe}.pfm")
            if layer.shape[:2] != (manifest["height"], manifest["width"]):
                raise ValueError("light/lobe dimensions differ")
            if image is None:
                image = np.zeros_like(layer)
            image += layer * weight
    return image


def meter_values(meter, gains):
    """Photopic lux from linear sRGB irradiance, excluding environment and unlit."""
    if meter.get("format") != "rt-lux-v1" or len(meter["lights"]) != len(gains):
        raise ValueError("meter must match the capture's numbered lights")
    def component(key):
        values = np.array([rgb(light[key],key) for light in meter["lights"]])
        return (values * gains) @ [.2126, .7152, .0722]
    return component("direct"), component("reflected")


def report_meter(meter, manifest, config, when):
    if manifest.get("format") != "rt-light-lobes-v1":
        raise ValueError("--meter requires a source-by-lobe capture")
    sources = manifest["sources"][2:]
    # Camera exposure and artistic BSDF edits do not change physical illuminance.
    state = json.loads(json.dumps(config)) if config is not None else {}
    for frame in state.get("keyframes", [state]):
        frame.pop("exposure_ev", None)
    gains, _, _ = settings(state, np.ones((len(sources),3)), sources, when, True)
    d, r = meter_values(meter, gains)
    print(f"t={when:g} fixture_lux={d.sum()+r.sum():.3f} direct={d.sum():.3f} reflected={r.sum():.3f}")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('output',type=Path,help='PFM path, or output prefix with --frames')
    parser.add_argument('--meter',type=Path,help='rt_lux JSON for this same scene and emitter order')
    parser.add_argument('--config',type=Path)
    parser.add_argument('--lobe-config',type=Path,help='per-component Light Mix settings or keyframes')
    parser.add_argument('--time',type=float,default=0)
    parser.add_argument('--frames',type=int,default=1)
    parser.add_argument('--fps',type=float,default=24)
    parser.add_argument('--stream',action='store_true',help='read one light layer at a time to reduce memory use')
    args=parser.parse_args()
    if not math.isfinite(args.time) or not math.isfinite(args.fps) or args.fps<=0 or not 1<=args.frames<=100000:
        parser.error('time/fps/frames invalid')
    manifest=json.loads((args.directory/'manifest.json').read_text(encoding='utf-8'))
    matrix=manifest.get('format')=='rt-light-lobes-v1' if isinstance(manifest,dict) else False
    overrides=json.loads(args.lobe_config.read_text(encoding='utf-8')) if args.lobe_config else {}
    if not matrix:
        if args.lobe_config: raise ValueError('--lobe-config requires a light/lobe capture')
        rest,environment,layers,defaults,objects=prepare(args.directory,args.stream)
    config=json.loads(args.config.read_text(encoding='utf-8')) if args.config else None
    meter=json.loads(args.meter.read_text(encoding="utf-8-sig")) if args.meter else None
    outputs=[args.output] if args.frames==1 else [Path(str(args.output)+f'_{i:04d}.pfm') for i in range(args.frames)]
    if any(p.exists() for p in outputs): raise ValueError('output exists; choose a new path')
    for i,path in enumerate(outputs):
        if meter is not None:
            report_meter(meter,manifest,config,args.time+i/args.fps)
        if matrix:
            write(path,compose_lobes(args.directory,manifest,config,overrides,args.time+i/args.fps))
            continue
        colors,rest_scale,environment_scale=settings(config,defaults,objects,args.time+i/args.fps,environment is not None)
        image=rest*rest_scale
        if environment is not None: image=image+environment*environment_scale
        for layer,color in zip(layers,colors):
            if args.stream:
                if not np.any(color):
                    if not layer.is_file(): raise ValueError(f'missing Light Mix layer: {layer}')
                    continue
                layer=read_pfm(layer)
                if layer.shape!=rest.shape: raise ValueError('Light Mix layer dimensions differ')
            image=image+layer*color
        write(path,image)
    print(f'wrote {len(outputs)} image(s)')


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,TypeError,KeyError,json.JSONDecodeError) as exc:
        print(f'light_mix_compose: {exc}',file=sys.stderr)
        raise SystemExit(1)
