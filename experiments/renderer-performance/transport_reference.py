"""Independent high-sample HDR references for transport_sweep.py."""
from transport_sweep import command,root,out,read_pfm,Path,json,np,subprocess


def reference_settings(api,cmd):
    if api=='dxr':
        cmd[3:5]=['128','8019']
    else:
        shader=out/'reference.spv'
        subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2',
                        '-DRT_AREA_TEST_SEED=8019','-DRT_WALK_TEST_SEED=307',
                        'shaders/nri_hybrid_direct_shadow.comp','-o',str(shader)],check=True)
        cmd[7]=shader
        cmd[cmd.index('--area-samples')+1]='64'
        cmd[cmd.index('--indirect-samples')+1]='64'
        cmd+=['--mis','--shadow-segment','offset-origin','--gpu-mean','--resident-frames','2']


def reference(api,room):
    f=out/f'reference-{api}-{room}.pfm'
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,f,'--local-scene')
    reference_settings(api,cmd)
    p=subprocess.run(cmd,capture_output=True,text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-600:])
    ref=read_pfm(f)
    for file in sorted(out.glob(f'{api}-{room}-*.pfm')):
        if 'pilot1' in file.name:
            continue
        im=read_pfm(file)
        target=ref*0.5 if file.stem.endswith('-1') else ref
        mse=float(np.mean((im-target)**2))
        print(json.dumps(dict(image=file.name,mse=mse,rmse=mse**.5)),flush=True)


if __name__=='__main__':
    for backend in ['dxr','vulkan']:
        for scene in ['bathroom','kitchen']:
            reference(backend,scene)
