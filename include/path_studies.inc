// Local wavefront studies. No inter-group reads or persistent GI history.
#ifdef WF_DELTA_PATH
bool wfDeltaPath(uint size,uint i,uint bounce,uint sampleNo,bool last,F o,F d,F hit,F attr) {
    V n=dot(hit.xyz,d.xyz)<0.0 ? hit.xyz : -hit.xyz;
    uint kind,finish;
    V axis,glow,tr;
    float rough,ior,skin,metal;
    V tint=wfSurface(attr,d.xyz,n,axis,finish,rough,kind,ior,glow,skin,metal,tr);
    if((kind!=1u && kind!=2u) || finish!=0u || skin>0.0 ||
       max(glow.x,max(glow.y,glow.z))>0.0) return false;
    // Consume the delta vertex in the intersection phase. The normal
    // continuation queue will see the new ray on the next depth step.
    V beta=(bounce==0u ? V(1,1,1) : wfThroughput(size,i).xyz)*tint;
    V dir=reflect(d.xyz,n);
    if(kind==2u) {
        uint seed=wfSeed(i)+sampleNo*0x9e3779b9u+bounce*0x85ebca6bu+0x31415926u;
        float eta=dot(hit.xyz,d.xyz)<0.0 ? 1.0/ior : ior;
        V t=refract(d.xyz,n,eta);
        float r=(1.0-eta)/(1.0+eta);
        float fr=r*r+(1.0-r*r)*pow(max(0.0,1.0+dot(n,d.xyz)),5.0);
        if(dot(t,t)>0.0 && wfRand(seed)>=fr) {
            dir=t;
            beta*=eta*eta;
        }
    }
    if(last || max(beta.x,max(beta.y,beta.z))<=0.0)
        wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
    else {
        V p=o.xyz+hit.w*d.xyz;
        wfSaveRay(size,i,p+n*(dot(n,dir)<0.0 ? -1e-5 : 1e-5),normalize(dir),beta,0.0,true);
    }
    return true;
}
#endif

#ifdef WF_SPATIAL_GI
// One fresh diffuse segment per pixel. The reservoir compares two area
// proposals before committing the suffix. This is a biased spatial-only
// variant: the target uses secondary reflectance as a radiance proxy.
WF_SHARED F giOrigin[64];
WF_SHARED F pairEndpoint[64];
WF_SHARED F giHit[64];
WF_SHARED F giAttr[64];
V giNormal(float tag) {
    uint q=uint(tag)-2u;
    return wfNormal(((q&4095u)<<4u)|((q>>12u)<<20u)|0x00080008u);
}
void giResample(uint size,uint lane,uint i,uint sampleNo,uint studioBase,bool valid,
                F o,F d,inout F hit,inout F attr) {
    float targetY=0.0;
    if(valid && o.w>=2.0 && hit.w>.05) {
        uint kind,finish;
        V axis,glow,tr;
        float rough,ior,skin,metal;
        V n=dot(hit.xyz,d.xyz)<0.0 ? hit.xyz : -hit.xyz;
        V tint=wfSurface(attr,d.xyz,n,axis,finish,rough,kind,ior,glow,skin,metal,tr);
        if(kind==0u && finish==0u && skin<=0.0 && metal<=0.0)
            targetY=.05+max(0.0,dot(tint+glow,V(.2126,.7152,.0722)));
    }
    pairEndpoint[lane]=F(o.xyz+d.xyz*hit.w,targetY);
    giOrigin[lane]=o;
    giHit[lane]=hit;
    giAttr[lane]=attr;
    WF_SYNC;
    uint peer=lane^1u;
    F candidate=pairEndpoint[peer], donor=giOrigin[peer];
    if(targetY<=0.0 || candidate.w<=0.0 || i/wfDimensions().x!=(i^1u)/wfDimensions().x ||
       distance(o.xyz,donor.xyz)>.015) return;
    V nx=giNormal(o.w),ny=giNormal(donor.w);
    if(dot(nx,ny)<.995) return;
    V v=candidate.xyz-o.xyz;
    float dist=length(v);
    if(dist<.05) return;
    V wi=v/dist;
    F other=giHit[peer];
    V old=(candidate.xyz-donor.xyz)/other.w;
    V nz=dot(other.xyz,old)<0.0 ? other.xyz : -other.xyz;
    float qx=max(0.0,dot(nx,wi))*max(0.0,-dot(nz,wi))/(dist*dist);
    float qy=max(0.0,dot(ny,old))*max(0.0,-dot(nz,old))/(other.w*other.w);
    if(qy<1e-9 || qx<.8*qy || qx>1.25*qy) return;
    float weight=candidate.w*qx/qy;
    float sum=targetY+weight;
    uint seed=wfSeed(i)^sampleNo*0x85ebca6bu^0x72335dabu;
    bool replacePath=wfRand(seed)*sum<weight;
    F throughput=wfThroughput(size,i);
    if(replacePath) {
        V tau; F knots;
        if(!wfVisible(o.xyz,wi,dist-4e-5,studioBase,-1.0,tau,knots) ||
           min(tau.x,min(tau.y,tau.z))<.999) return;
        hit=F(other.xyz,dist);
        attr=giAttr[peer];
        wfStore(wfRaySlot(size,i,1u),F(wi,0));
        throughput.w=max(0.0,dot(nx,wi))/3.14159265;
    }
    throughput.xyz*=.5*sum/(replacePath ? candidate.w : targetY);
    wfStore(wfRaySlot(size,i,2u),throughput);
}
#endif
