// Optional first-event conditional mixture. History affects proposals only.
// Alpha is read at primary shade, written at second shade. Never scatter
// a write into another pixel. Each eight-pixel block probes a hashed peer.
float wfPdf(V n,V v,V l,uint finish,float rough);
float wfMixturePdf(V n,V t,V v,V l,V c,uint finish,float rough,float guide);
uint wfReceiverCell(V p) {
    return studioCell(p,8.0,0x568b29adu,1048575u)+1u;
}
float wfReceiverVisibility(uint record,uint cell,uint id) {
    if((record>>4u)!=cell || ((record>>1u)&7u)!=id) return .5;
    return (record&1u)!=0u ? 1.0 : .08;
}
void wfReceiverVote(uint base,uint size,uint i,V dir,float t,V glow) {
#if WF_RECEIVER_GUIDE>=2 && !defined(WF_ALBEDO_GUIDE) && !defined(WF_SPATIAL_GI)
    F ray=wfLoad(wfRaySlot(size,i,0u));
    if(ray.w<2.0 || ray.w>9.0) return;
    uint id=uint(ray.w)-2u;
    uint j=base+10u+12u*id;
    V delta=V(wfLoad(j).w,wfLoad(j+1u).w,wfLoad(j+4u).w)-ray.xyz;
    float z=dot(delta,dir), r=wfLoad(j+5u).w*1.5;
    if(z<=r || dot(delta,delta)-z*z>r*r) return;
    bool ok=abs(t-z)<=r && signalY(glow)>0.0;
    if(!ok && t>=z-r) return;
    uint slot=wfHistory(size,i);
    uint word=(wfReceiverCell(ray.xyz)<<4u)|(id<<1u)|(ok ? 1u : 0u);
    wfStore(slot,F(wfLoad(slot).xyz,float(word)));
#endif
}
void wfReceiverGuide(uint base,uint size,uint i,uint sampleNo,V p,V n,V v,V tint,
    uint finish,float rough,float metal,float a,float b,V incoming,
    inout V dir,inout V throughput,inout float pdf,inout float tag) {
#if !defined(WF_ALBEDO_GUIDE) && !defined(WF_SPATIAL_GI)
    bool glossy=finish==3u && rough>.08 && metal>=0.0;
    if(finish!=0u && !(WF_RECEIVER_GUIDE>=3 && glossy)) return;
    uint count=uint(wfLoad(base+7u).w);
    if(count==0u || count>8u || 2u+3u*count>uint(wfLoad(base).x)) return;
    uint cell=wfReceiverCell(p);
    uint own=0u, peer=0u;
#if WF_RECEIVER_GUIDE>=2
    if(sampleNo>0u) {
        own=uint(wfLoad(wfHistory(size,i)).w);
        uint other=(i&~7u)|((cell^sampleNo)&7u);
        if(other<size && other!=i) peer=uint(wfLoad(wfHistory(size,other)).w);
    }
#endif
    uint key=wfSeed(i)^sampleNo*0x9e3779b9u^0xd5ed2243u;
    float total=0.0, chosen=0.0, width=0.0;
    V axis=n;
    for(uint id=0u;id<count;++id) {
        uint j=base+10u+12u*id;
        V delta=V(wfLoad(j).w,wfLoad(j+1u).w,wfLoad(j+4u).w)-p;
        float d2=dot(delta,delta), r=wfLoad(j+5u).w;
        if(r<=0.0 || d2<=2.25*r*r) continue;
        V l=delta/sqrt(d2);
        float nl=dot(n,l);
        if(nl<.1) continue;
        float s=2.25*r*r/d2;
        if(s<2e-5) continue;
        float mass=min(s,wfLoad(j+9u).w/(3.14159265*d2));
        float visibility=wfReceiverVisibility(own,cell,id);
        if(visibility==.5) visibility=wfReceiverVisibility(peer,cell,id);
        float response=signalY(tint)*nl;
        if(glossy) {
            float g=2.0*nl/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl));
            response=signalY(wfMetal(tint,v,l,rough,n))*g*3.14159265*wfPdf(n,v,l,3u,rough);
        }
        float score=visibility*response*wfLoad(j+8u).w*mass;
        total+=score;
        if(wfRand(key)*total<score) {
            axis=l; chosen=score; width=s/(1.0+sqrt(1.0-s)); tag=float(id+2u);
        }
    }
    if(chosen<1e-6) return;
    float q=.0625*chosen/(chosen+.005);
    if(wfRand(key)<q) {
        float x=a*width;
        dir=wfCosine(axis,x*(2.0-x),b);
    }
    float nl=max(0.0,dot(n,dir));
    float basePdf=wfMixturePdf(n,n,v,dir,tint,finish,rough,0.0);
    pdf=(1.0-q)*basePdf+(dot(axis,dir)>=1.0-width ? q/(6.28318530718*width) : 0.0);
    if(nl<=0.0 || pdf<=0.0) { throughput=V(0,0,0); return; }
    if(glossy) {
        float g=2.0*nl/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl));
        throughput=incoming*wfMetal(tint,v,dir,rough,n)*(g*wfPdf(n,v,dir,3u,rough)/pdf);
    } else throughput=incoming*tint*(nl/(3.14159265*pdf));
#endif
}
