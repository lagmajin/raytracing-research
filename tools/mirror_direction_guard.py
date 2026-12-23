"""Offline directional guard on paired native DXR streams. No speed extrapolation."""
from mirror_angles import case,offsets,pixel,poses,folder,N,np,mi,mitsuba_scene,read_scene
from mirror_phase_bound import probes,gap
import subprocess,json

def evaluate(a,b):
    path,ref=case(a,b)
    x=offsets[11]*pixel
    view=folder/"guard-ref.rt"
    view.write_text(path.read_text().replace("camera 0 0 3.4 0",f"camera {x} 0 3.4 {x}"))
    model=mitsuba_scene(read_scene(view),mi,5)
    check=np.array(mi.render(model,spp=2048,seed=6821))[...,0]
    referr=np.mean((check-ref[11])**2)
    assert referr<1e-5
    y,x=np.mgrid[:N,:N]
    g=np.array([[gap(probes(0,1,7,1,i,j,4,True,10),a,b)
                 for i in range(8)] for j in range(8)])
    # w = 1/(8 sqrt(2)). Compare squared lengths in integer units.
    safe=(g*g<8*(a*a+b*b))[y%8,x%8]
    raw=folder/"guard.raw"
    def draw(mode):
        subprocess.run(["build/rt_dxr",path,raw,"16","117001","5","--camera-strata",
                        "--stream",poses,"3",str(mode)],check=True)
        return np.fromfile(raw,"<f4").reshape(-1,N,N,4)
    full=draw(0)[...,0]
    pilot=draw(31)
    skipped=pilot[...,3]==3
    accept=skipped&safe
    image=np.where(accept,pilot[...,0],full)
    roi=np.s_[:,5:-5,5:-5]
    active=ref[roi]>1e-8
    assert not np.any(accept[roi]&active)
    np.testing.assert_array_equal(image[roi],full[roi])
    return dict(normal=[a,b],safe_phases=int(safe[:8,:8].sum()),ref_mse=referr,
                missed_before=int((skipped[roi]&active).sum()),missed_after=0,
                pilot_flux=pilot[...,0][roi].sum()/ref[roi].sum(),
                guarded_flux=image[roi].sum()/ref[roi].sum(),
                skipped=accept[roi].mean(),estimated_primary=4+16*(1-accept[roi].mean()))

if __name__=="__main__":
    rows=[]
    for n in [(2,1),(2,-1),(1,2),(1,-2),(3,1),(3,-1),(3,2),(3,-2)]:
        rows.append(evaluate(*n))
        print(rows[-1],flush=True)
        (folder/"guard.json").write_text(json.dumps(rows,indent=1)+"\n")
