"""Compare moving diffuse reuse with the previous GI variant on the same camera path."""
import sys,json,subprocess
import numpy as np
from PIL import Image
from live_indirect import command,root,out,update,read_pfm,Path,display

paired='--paired' in sys.argv
lean='--lean' in sys.argv or paired
dest=out/('paired' if paired else 'lean' if lean else 'motion')
dest.mkdir(exist_ok=True)


def test(api,room,mode,timing=False):
    name=f'{api}-{room}-{mode}'
    f=dest/(name+'.pfm')
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,f,
                '--temporal-view' if api=='vulkan' else ('--gi-view' if mode=='previous' else '--motion-gi-view'))
    if api=='vulkan':
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/('livegi.spv' if mode=='previous' else 'motiongi.spv')
        cmd[cmd.index('--area-samples')+1]='2'
        cmd+=['--mis','--shadow-segment','offset-origin']
    if lean:
        if api=='vulkan':
            cmd[7]=cmd[7].with_name('motiongi.spv' if mode=='previous' else 'leanmotion.spv')
        else:
            cmd[-1]='--motion-gi-view' if mode=='previous' else '--lean-gi-view'
    if paired:
        if api!='vulkan':
            raise ValueError('paired requires vulkan')
        cmd[7]=cmd[7].with_name('leanmotion.spv' if mode=='previous' else 'pairedmotion.spv')
    stats=dict(api=api,room=room,mode=mode)
    with f.with_suffix('.log').open('w') as log,subprocess.Popen(
            cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True) as p:
        update(p)
        if timing:
            for i in range(32):
                update(p,'trace 0 0 0')
            stats['static_ms']=[update(p,'trace 0 0 0') for _ in range(32)]
            stats['motion_ms']=[update(p,f'trace {i*.002} 0 0')
                                for i in (list(range(1,13))+list(range(11,-1,-1)))*4]
            stats['rotation_ms']=[update(p,f'rotate-trace {i*.00075} 0 0 0 0')
                                  for i in list(range(1,17))+list(range(15,-1,-1))]
            print('quit',file=p.stdin,flush=True)
            print(json.dumps(stats),flush=True)
            return
        for _ in range(8):
            update(p,'trace 0 0 0')
        times=[]
        for state,xs,end in [('static',[0]*24,0),('mid',list(range(1,12)),12),
                             ('return',list(range(11,0,-1)),0)]:
            times.extend(update(p,f'trace {i*.002} 0 0') for i in xs)
            update(p,f'view {end*.002} 0 0')
            im=read_pfm(f,dtype=np.float32)
            ref=read_pfm(out/(('shifted' if end else 'reference')+f'-{api}-{room}.pfm'))
            assert ref.shape==im.shape==(1080,1920,3)
            e=((im-ref)**2).mean(axis=2)
            stats[state]=dict(mse=float(e.mean()),rmse=float(np.sqrt(e.mean())),mean=float(im.mean()),
                              worst100=float(np.partition(e.ravel(),-100)[-100:].sum()))
            Image.fromarray(display(im)).save(dest/f'{name}-{state}.png')
            if state!='mid':
                stats[state+'_ms']=times
                times=[]
        print('quit',file=p.stdin,flush=True)
    print(json.dumps(stats),flush=True)


if __name__=='__main__':
    timing='--timing' in sys.argv
    for api in [a for a in sys.argv[1:] if a not in ('--timing','--lean','--paired')] or (['vulkan'] if paired else ['dxr','vulkan']):
        for room in ['kitchen','bathroom']:
            for mode in ['previous','moving','moving','previous']:
                test(api,room,mode,timing)
