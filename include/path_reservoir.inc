#ifdef WF_PATH_RESERVOIR
// Fresh planes 0..3 stay immutable throughout the retirement dispatch.
// Planes 4..6 belong to this receiver only, never a neighboring lane.
bool wfVisible(V o,V d,float limit,uint studioBase,float threshold,out V transmittance,out F depths);
uint pathRecord(uint size,uint i) {
    return (wfBasePlanes()+3u)*size+((wfFlags()&512u)!=0u ? 1024u : 0u)+i;
}
float pathTarget(V c) { return max(1e-7,dot(c,V(.2126,.7152,.0722))); }
void pathRetire(uint size,uint i,uint sampleNo) {
    uint j=pathRecord(size,i);
    if(sampleNo==0u) {
        wfStore(j+size,F(0,0,0,0));
        wfStore(j+3u*size,F(0,0,0,0));
        wfStore(j+6u*size,F(0,0,0,0));
        return;
    }
    F beta=wfLoad(j+size);
    if(beta.w!=float(sampleNo)) {
        wfStore(j+6u*size,F(0,0,0,0));
        return;
    }
    F x=wfLoad(j), localZ=wfLoad(j+2u*size);
    V nx=wfNormal(bits(x.w));
    V before=wfLoad(j+3u*size).xyz;
    V chosen=before;
    F z=localZ;
    float mass=pathTarget(before), count=1.0;
    uint rng=wfSeed(i)^sampleNo*0x9747b28cu;
    bool shifted=false;
    for(uint k=0u;k<2u;++k) {
        uint peer=i^1u;
        if(k==0u && (peer>=size || peer/wfDimensions().x!=i/wfDimensions().x)) continue;
        uint b=k==0u ? pathRecord(size,peer) : j+4u*size;
        F energy;
        float prior;
        if(k==0u) {
            F tint=wfLoad(b+size);
            if(tint.w!=float(sampleNo)) continue;
            energy=F(wfLoad(b+3u*size).xyz/tint.xyz,1);
            prior=1.0;
        } else {
            energy=wfLoad(b+2u*size);
            if(energy.w<=0.0) continue;
            prior=min(energy.w,3.0);
        }
        F y=wfLoad(b), q=wfLoad(b+(k==0u ? 2u : 1u)*size);
        V ny=wfNormal(bits(y.w)), nz=wfNormal(bits(q.w));
        if(distance(x.xyz,y.xyz)>.015 || dot(nx,ny)<.995) continue;
        V a=q.xyz-x.xyz, d=q.xyz-y.xyz;
        float aa=dot(a,a), dd=dot(d,d);
        if(min(aa,dd)<.0025) continue;
        float gx=max(0.0,dot(nx,a))*max(0.0,-dot(nz,a))/(aa*aa);
        float gy=max(0.0,dot(ny,d))*max(0.0,-dot(nz,d))/(dd*dd);
        if(gy<1e-8 || gx<.8*gy || gx>1.25*gy) continue;
        V candidate=energy.xyz*beta.xyz;
        float w=prior*pathTarget(candidate)*(gx/gy);
        mass+=w;
        count+=prior;
        if(wfRand(rng)*mass<w) { chosen=candidate; z=q; shifted=true; }
    }
    if(shifted) {
        V v=z.xyz-x.xyz, tau;
        F knots;
        float dist=length(v);
        if(!wfVisible(x.xyz+nx*1e-5,v/dist,dist-4e-5,(wfBasePlanes()+3u)*size,-1.0,tau,knots)
           || min(tau.x,min(tau.y,tau.z))<.999) {
            wfStore(j+6u*size,F(0,0,0,0));
            return;
        }
    }
    V result=chosen*(mass/(count*pathTarget(chosen)));
    wfStore(j+4u*size,x);
    wfStore(j+5u*size,z);
    wfStore(j+6u*size,F(result/beta.xyz,count));
    wfAcc(i,result-before);
}
#endif
