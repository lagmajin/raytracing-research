"""Probe a partial workgroup strip, a shared edge and overlapping primary hits."""
import subprocess
import tempfile
from pathlib import Path
from live_temporal import command

build=Path('build-hybrid-preview-vulkan')
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    # 19 workgroups across, last strip has just three groups.
    (folder/(folder.name+'.rt')).write_text("""size 149 77
camera 0 1 4 0 1 0 0 1 0 50
material w diffuse .5 .5 .5
material r diffuse .8 .1 .2
material l light 10 10 10
quad w -2 0 2 4 0 0 0 0 -4
quad w -3 0 -1 6 0 0 0 3 0
quad r -1 0 0 2 0 0 0 2 0
quad l -.4 2.5 -.4 .8 0 0 0 0 .8
""")
    output=folder/'test.pfm'
    cmd=command('vulkan',build,folder,output,'--local-scene')
    cmd[cmd.index('--area-samples')+1]='2'
    cmd+=['--mis','--shadow-segment','offset-origin','--resident-frames','3','--gpu-mean']
    refs={'roompacked':'roompacked','roomfast':'roompacked','roomdense':'roomdense','roomlocal':'roomdense','roomauto':'roomdense','roomrapid':'roomauto'}
    for mode in ('roomhq','roomstrip','roomprune','roomtail',*refs):
        cmd[7]=build/'cuts'/(mode+'.spv')
        args=cmd+['--direct-mode','full-ray','--ray-only']
        if mode in refs:
            args.append('--packed-vertices')
        if mode in ('roomdense','roomlocal','roomauto','roomrapid'):
            args+=['--triangle-positions','vertex-buffer']
        if mode=='roomhq':
            subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
            expected=output.read_bytes()
        output.unlink()
        args+=['--timing-batches','3','--timing-reference',build/'cuts'/(refs.get(mode,'roomhq')+'.spv')]
        p=subprocess.run(args,check=True,capture_output=True,text=True)
        if p.stdout.count('reference_ms=')!=2:
            raise ValueError('missing reference timings')
        if p.stdout.count('resident_batch=')!=2 or output.read_bytes()!=expected:
            raise ValueError(mode+' changed accumulated pixels or batch count')
    # The aperture shifts the ray origin but leaves the focus plane fixed.
    scene=Path(cmd[1])
    original=scene.read_text()
    scene.write_text(original+'\nfocus 4\naperture .03\naperture-blades 6\n')
    lens=cmd+['--direct-mode','full-ray','--ray-only','--packed-vertices','--triangle-positions','vertex-buffer']
    subprocess.run(lens,check=True,capture_output=True)
    if output.read_bytes()==expected:
        raise ValueError('aperture had no effect')
    pair=lens.copy()
    pair[pair.index('--resident-frames')+1]='2'
    subprocess.run(pair+['--film-pair'],check=True,capture_output=True)
    if subprocess.run(lens+['--film-pair'],capture_output=True).returncode==0:
        raise ValueError('three-frame film pair accepted')
    scene.write_text(original)
    full=cmd+['--direct-mode','full-ray','--ray-only']
    for args in (full,full+['--packed-vertices'],cmd+['--timing-batches','2'],cmd+['--timing-batches','101']):
        if subprocess.run(args,capture_output=True).returncode==0:
            raise ValueError('invalid batch mode accepted')
print('Resident GPU accumulation and partial strips passed')
