#ifdef WF_SHADOW8
#define S8(j) WF_AUX(256u+(j))
#define S8V(j) V(floats(S8(j)),floats(S8((j)+1u)),floats(S8((j)+2u)))
bool wfBlocker8(uint size,uint samples,V o,V d,float t) {
    uint stride=S8(0u);
    if(stride!=18u && stride!=48u) return false;
    V inv=1.0/(d+V(1e-25,1e-25,1e-25));
    uint pending=0u,node=0u;
    for(uint level=0u;level<9u;++level) {
        uint b=1u+node*stride;
        V origin=S8V(b),scale=S8V(b+3u);
        for(uint c=0u;c<8u;++c) {
            V lo,hi;
            for(uint a=0u;a<3u;++a) {
                if(stride==18u) {
                    uint j=b+6u+a*2u+c/4u,shift=8u*(c&3u);
                    lo[a]=origin[a]+scale[a]*float((S8(j)>>shift)&255u);
                    hi[a]=origin[a]+scale[a]*float((S8(j+6u)>>shift)&255u);
                } else {
                    lo[a]=floats(S8(b+a*8u+c));
                    hi[a]=floats(S8(b+24u+a*8u+c));
                }
            }
            V x=(lo-o)*inv,y=(hi-o)*inv,mn=min(x,y),mx=max(x,y);
            if(max(0.0,max(mn.x,max(mn.y,mn.z)))>min(t,min(mx.x,min(mx.y,mx.z)))) continue;
            if(node==0u) { pending|=1u<<c; continue; }
            uint j=1u+9u*stride+9u*((node-1u)*8u+c);
            V r=o-S8V(j),u=S8V(j+3u),v=S8V(j+6u);
            V h=cross(d,v),q=cross(r,u);
            float det=dot(u,h);
            if(abs(det)<1e-4*length(u)*length(v)) continue;
            float s=dot(r,h)/det,w=dot(d,q)/det,z=dot(v,q)/det;
            if(min(s,w)>1e-4 && s+w<0.9999 && z>0.0005 && z<t-0.0005) return true;
        }
        if(pending==0u) break;
#ifdef WF_DX
        node=uint(firstbitlow(pending))+1u;
#else
        node=uint(findLSB(pending))+1u;
#endif
        pending&=pending-1u;
    }
    return false;
}
#undef S8V
#undef S8
#endif
#ifdef WF_SHADOW_FILTER
#ifdef WF_DX
#define WF_HIST(j) counters[wfHeader(size,3u*samples*wfDepth())+5120u+(j)]
#else
#define WF_HIST(j) state[wfHeader(size,3u*samples*wfDepth())+5120u+((j)>>2u)][(j)&3u]
#endif
float wfShadowHistory(uint size,uint samples,uint sampleNo,uint pixel,V p,uint tag,float raw) {
    uint frame=sampleNo/2u;
    V offset=p-wfEye();
    WF_DIM dim=wfDimensions();
    int x=int(pixel%dim.x), y=int(pixel/dim.x);
#ifdef WF_PAN
    offset.x-=0.015625*(float(frame)-float(samples/2u-1u));
#ifdef WF_DX
    float tangent=lens.x;
#else
    float tangent=params.eyeScale.w;
#endif
    x+=int(floor(0.5+0.015625*float(dim.x)/(2.0*tangent*max(1e-5,dot(offset,wfForward())))));
#endif
    float z=dot(offset,wfForward());
    float total=0.0,mass=0.0;
#ifdef WF_SHADOW_MOMENTS
    float second=0.0;
    uint age=1u;
#endif
    if(frame!=0u && tag<256u) {
        for(int k=0;k<5;k++) {
            int a=x+(k==1?-1:k==2?1:0),b=y+(k==3?-1:k==4?1:0);
            if(a<0 || b<0 || a>=int(dim.x) || b>=int(dim.y)) continue;
            uint addr=((frame+1u)&1u)*size+uint(b)*dim.x+uint(a);
            uint old=WF_HIST(addr);
            if(old==0u || ((old>>16u)&255u)!=tag) continue;
            float delta=abs(wfUnpack(old).x-z)/max(0.001,z*0.01);
            float w=max(0.0,1.0-delta)*(k==0 ? 2.0 : 1.0);
#ifdef WF_SHADOW_MOMENTS
            float v=float((old>>24u)&31u)/31.0;
            if(k==0 && w>0.0) age=min(7u,(old>>29u)+1u);
            total+=w*v;
            second+=w*v*v;
#else
            total+=w*float(old>>24u)/255.0;
#endif
            mass+=w;
        }
    }
    float mean=total/max(mass,1e-6);
#ifdef WF_SHADOW_MOMENTS
    // Estimate local variability from reprojected neighboring visibility.
    float variance=max(0.0,second/max(mass,1e-6)-mean*mean);
    float confidence=1.0-1.0/float(age);
    float blend=min(0.7,min(mass*0.2,confidence+0.2));
    float value=raw+(mean-raw)*blend*(0.4+2.4*min(variance,0.25));
    if((sampleNo&1u)!=0u && tag<256u)
        WF_HIST((frame&1u)*size+pixel)=(wfPack(z,0.0)&65535u)|(tag<<16u)|(uint(value*31.0+0.5)<<24u)|(age<<29u);
#else
    float variance=mean*(1.0-mean);
    float value=raw+(mean-raw)*min(0.65,mass*0.18)*(0.35+2.6*variance);
    if((sampleNo&1u)!=0u && tag<256u)
        WF_HIST((frame&1u)*size+pixel)=(wfPack(z,0.0)&65535u)|(tag<<16u)|(uint(value*255.0+0.5)<<24u);
#endif
    return value;
}
#endif
