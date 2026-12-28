"""Counter-only runs and moving-history checks, separate from timing runs."""
from transport_sweep import command,root,out,update,read_pfm,Path,json,np,subprocess


def audit(api,room,spp,policy):
    f=out/'counts.pfm'
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,f,'--local-scene')
    if api=='dxr':
        cmd[3]=str(spp)
        cmd.remove('--no-stats')
        if policy:
            cmd.extend(['--transport-policy','--paired-rr'])
    else:
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/('paths_policy.spv' if policy else 'paths.spv')
        cmd[cmd.index('--area-samples')+1]=str(max(2,spp))
        cmd[cmd.index('--indirect-samples')+1]=str(spp)
        cmd+=['--mis','--shadow-segment','offset-origin']
        if policy:
            cmd.append('--paired-rr')
    p=subprocess.run(cmd,capture_output=True,text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-600:])
    if api=='dxr':
        stats=json.loads(Path(str(f)+'.json').read_text())
        shadow,bounce=stats['shadow_rays'],stats['bounce_rays']
    else:
        shadow,bounce,_=read_pfm(f).sum((0,1))
    return dict(api=api,room=room,spp=spp,policy=policy,shadow=int(shadow),bounce=int(bounce))


def temporal(api,room,haar):
    f=out/f'history-{api}-{room}-{haar}.pfm'
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,f,
                '--haar-view' if haar and api=='dxr' else '--temporal-view')
    if api=='vulkan':
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/('haar.spv' if haar else 'base.spv')
    with subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        update(proc)
        for i in range(8):
            update(proc,'trace 0.04 0 0')
        moving=[update(proc,f'trace {i*.002} 0 0') for i in range(19,0,-1)]
        update(proc,'view 0 0 0')
        print('quit',file=proc.stdin,flush=True)
    ref=read_pfm(root/room/(api+'-ref64.pfm'))
    return dict(api=api,room=room,haar=haar,motion=np.median(moving,axis=0).tolist(),
                mse=float(np.mean((read_pfm(f)-ref)**2)))


if __name__=='__main__':
    for api in ['dxr','vulkan']:
        for room in ['bathroom','kitchen']:
            for flag in [False,True]:
                print(json.dumps(temporal(api,room,flag)),flush=True)
            for spp in [1,4,16,64]:
                for flag in [False,True]:
                    print(json.dumps(audit(api,room,spp,flag)),flush=True)
