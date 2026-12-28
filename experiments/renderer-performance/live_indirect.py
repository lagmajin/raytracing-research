"""Full HD baseline vs split temporal GI. GPU resident, read back only two checkpoints."""
from transport_sweep import command,root,out,read_pfm,Path,json,np,subprocess,update
from PIL import Image
import sys


def display(x):
    x=np.maximum(x,0)
    x=x/(1+x)
    return np.rint(255*np.where(x<=0.0031308,x*12.92,1.055*x**(1/2.4)-0.055)).astype('uint8')


def run(api,room,variant):
    file=out/f'{room}-{api}-{variant}.pfm'
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,file,
                '--gi-view' if variant=='gi' and api=='dxr' else '--temporal-view')
    if api=='vulkan':
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/('livegi.spv' if variant=='gi' else 'base.spv')
        cmd[cmd.index('--area-samples')+1]='2'
        cmd+=['--mis','--shadow-segment','offset-origin']
    ref=read_pfm(out/f'reference-{api}-{room}.pfm',dtype=np.float32)
    assert ref.shape==(1080,1920,3)
    stats=dict(api=api,room=room,mode=variant)
    with file.with_suffix('.log').open('w') as log,subprocess.Popen(
        cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True) as p:
        update(p)
        for _ in range(8):
            update(p,'trace 0 0 0')
        for state in ['static','motion']:
            offsets=[0]*24 if state=='static' else list(range(1,13))+list(range(12,0,-1))
            ts=[update(p,f'trace {i*.002} 0 0') for i in offsets]
            update(p,'view 0 0 0')
            im=read_pfm(file,dtype=np.float32)
            e=np.mean((im.astype(float)-ref)**2,axis=2)
            ms=np.median(ts,axis=0)
            stats[state]=dict(ms=ms.tolist(),p95=float(np.percentile(np.array(ts)[:,0],95)),
                fps=1000/ms[0],wall_fps=1000/ms[1],mse=float(e.mean()),rmse=float(e.mean()**.5),
                mean=float(im.mean()),max=float(im.max()),top100=float(np.partition(e.ravel(),-100)[-100:].sum()))
            Image.fromarray(display(im)).save(file.with_name(file.stem+'-'+state+'.png'))
        print('quit',file=p.stdin,flush=True)
    print(json.dumps(stats),flush=True)


if __name__=='__main__':
    for api in sys.argv[1:] or ['vulkan','dxr']:
        for room in ['bathroom','kitchen']:
            for mode in ['base','gi','gi','base']:
                run(api,room,mode)
