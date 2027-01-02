#ifdef WF_HOT_BIN
ByteAddressBuffer wfClassTable : register(t5);
uint wfHotBin(uint mid) {
#ifdef WF_VECTOR_BIN
    uint4 bins=wfClassTable.Load4((mid>>2u)*16u);
    return bins[mid&3u];
#else
    return wfClassTable.Load(mid*4u);
#endif
}
#endif
#define WF_DX 1
#if WF_LANES
#include "studio_lanes.hlsli"
#endif
float4 wfLoad(uint i) { return outputImage[i]; }
void wfStore(uint i,float4 v) { outputImage[i]=v; }
void wfAcc(uint i,float3 v) { outputImage[i]+=float4(v,0); }
float3 wfForward(){return forward.xyz;}
float3 wfLensOffset(float x,float y){return x*right.xyz+y*up.xyz;}
float3 wfEye(){return eye.xyz;}
float3 wfCamera(uint i,float a,float b) {
    float x=(2*(float(i%dimensions.x)+a)/float(dimensions.x)-1)*lens.x;
    float y=(1-2*(float(i/dimensions.x)+b)/float(dimensions.y))*lens.x/lens.y;
    return normalize(forward.xyz+right.xyz*x+up.xyz*y);
}
float3 wfSky(uint i,float3 d){return environmentRadiance(d);}
uint wfLights(){return control.w;}
uint wfSeed(uint i){return i^(control.x^42u);}
float3 wfEmitter(float4 a,float3 outgoing,out float projected) {
    Quad q=quads[asuint(a.w)];
    projected=max(0.,dot(emitterAreaVector(q),outgoing));
    return emitterRadiance(q,outgoing);
}
float3 wfLight(uint k,float3 p,float u,float v,out float3 d,out float t,out float projected) {
#ifdef WF_SHARE_EMITTER
    uint primitive=0;
    if(WaveActiveAllEqual(k)) {
        if(WaveIsFirstLane()) primitive=lights[k];
        primitive=WaveReadLaneFirst(primitive);
    } else primitive=lights[k];
    Quad q=quads[primitive];
#else
    Quad q=quads[lights[k]];
#endif
    d=sampleEmitter(q,u,v)-p;
    t=length(d); d/=max(t,1e-8);
    projected=max(0.,dot(emitterAreaVector(q),-d));
    return emitterRadiance(q,-d)*projected/max(t*t,1e-16);
}
bool wfProxyVisible(float3 o,float3 d,float t) {return !intersect(o,d,1e-6,t,true).found;}
bool wfProxyHit(float3 o,float3 d,float low,float high,out float4 h,out float4 a,out uint bin) {
    Hit x=intersect(o,d,low,high,false);
    h=float4(x.n,x.t); a=float4(x.uv,asfloat(x.material),asfloat(x.quadIndex));
    bin=0;
    if(x.found) {
#ifdef WF_HOT_BIN
    bin=wfHotBin(x.material);
#else
        Material m=materials[x.material];
        bin=m.kind==4u ? ((m.texturePad.x&127u)==2u ? 2u : 1u) : m.kind==0u ? 0u : 3u;
#endif
    }
    return x.found;
}
#if defined(WF_NTC) && defined(RT_CHECKER)
float3 studioTex(uint layer,float2 uv,bool glassVector) {
    uint width,height,layers;
    checkerTexture.GetDimensions(width,height,layers);
    float2 p=frac(uv)*float2(width,height)-.5;
    float2 f=frac(p);
    float3 c[4];
    [unroll] for(uint j=0;j<4;j++) {
        int2 q=int2(floor(p))+int2(j&1u,j>>1);
        q=(q+int2(width,height))%int2(width,height);
        uint z=uint(checkerTexture.Load(int4(q,layer,0)).r*65535.0+.5);
        if(glassVector) {
            float x=float(z&63u);
            float2 qv=float2(float((z>>6u)&31u),float(z>>11u))-16.0;
            float2 slope=qv*(.0625/13.0)+max(qv-13.,float2(0,0))*(.4375/2.-.0625/13.)
                       -max(-qv-13.,float2(0,0))*(.4375/3.-.0625/13.);
            c[j]=float3(x*(.25/47.)+max(0.,x-47.)*(.75/16.-.25/47.),.5+slope);
            continue;
        }
        // Inverse quantizer: channel-wise linear skip plus one fitted ReLU.
        float3 v=float3(z&31u,(z>>5u)&63u,z>>11u);
        float3 h=float3(112,116,112)/255.0;
        float3 k=float3(16,32,16);
        c[j]=v*(h/k)+max(v-k,float3(0,0,0))*((1.0-h)/(k-1.0)-h/k);
    }
    return lerp(lerp(c[0],c[1],f.x),lerp(c[2],c[3],f.x),f.y);
}
#elif defined(RT_CHECKER)
float3 studioTex(uint layer,float2 uv,bool glassVector) {
#ifdef WF_TEST_NEIGHBOR
    uint w,h,layers;
    checkerTexture.GetDimensions(w,h,layers);
    float2 pos=frac(uv)*float2(w,h)-.5;
    int2 q=int2(floor(pos));
    // Keep hardware filtering for wrap/clamp boundaries.
    if(all(q>=0) && all(q+1<int2(w,h))) {
        int2 first=WaveReadLaneFirst(q);
        uint firstLayer=WaveReadLaneFirst(layer);
        float3 texels[4];
        [unroll] for(uint j=0;j<4;j++) {
            int2 xy=q+int2(j&1,j>>1);
            int2 rel=xy-first;
            bool reuse=layer==firstLayer && all(rel>=0) && all(rel<=1);
            float3 value=0;
            if(!reuse || WaveIsFirstLane()) value=checkerTexture.Load(int4(xy,layer,0)).rgb;
            texels[j]=value;
        }
        float3 taps[4];
        [unroll] for(uint t=0;t<4;t++) taps[t]=WaveReadLaneFirst(texels[t]);
        [unroll] for(uint k=0;k<4;k++) {
            int2 rel=q+int2(k&1,k>>1)-first;
            if(layer==firstLayer && all(rel>=0) && all(rel<=1))
                texels[k]=taps[rel.x+2*rel.y];
        }
        float2 f=frac(pos);
        return lerp(lerp(texels[0],texels[1],f.x),lerp(texels[2],texels[3],f.x),f.y);
    }
#endif
    return checkerTexture.SampleLevel(checkerSampler,float3(uv,layer),0).rgb;
}
#endif
#ifdef RT_CHECKER
float3 studioTex(uint layer,float2 uv) { return studioTex(layer,uv,false); }
#endif
#ifdef WF_CLEAR_SHADOW
// OBJ export flips Blender V, so the bitangent follows decreasing OBJ V.
float3 glassNormal(float3 n,float3 e1,float3 e2,float2 du,float2 dv,float2 xy) {
    float det=du.x*dv.y-du.y*dv.x;
    if(abs(det)<1e-12) return n;
    float3 t=(e1*dv.y-e2*du.y)*sign(det);
    t-=n*dot(t,n);
    if(dot(t,t)<1e-16) return n;
    t=normalize(t);
    float3 b=cross(n,t);
    if(dot(b,(e1*dv.x-e2*du.x)*sign(det))<0.0) b=-b;
    return normalize(n*sqrt(max(1e-6,1.0-dot(xy,xy)))+t*xy.x+b*xy.y);
}
#endif
float3 wfSurface(float4 a,float3 ray,float3 n,out float3 axis,out uint finish,out float rough,out uint kind,out float ior,out float3 glow,out float skin,out float metal,out float3 transmission) {
    glow=0; skin=0; metal=-1.0; transmission=0;
#if WF_LANES==2
    Material m=wfSharedMaterial(asuint(a.z));
#else
    Material m=materials[asuint(a.z)];
#endif
    kind=m.kind==5 ? 4 : m.kind==4 ? 0 : m.kind;
    ior=m.ior;
    rough=kind==2u ? 0.0 : m.alpha;
    finish=(m.texturePad.x&128u)!=0u ? (m.texturePad.x&127u) : 0u;
    if(m.kind==4u && m.texturePad.x==0u) { finish=3u; rough=max(rough,.001); }
    axis=0;
    if(finish!=0u && finish!=3u && asuint(a.w)!=0xffffffffu) {
        Quad face=quads[asuint(a.w)];
        axis=sfAxis(n,finish==4u ? (dot(face.u,face.u)>dot(face.v,face.v) ? face.u : face.v) : face.u*face.uvV.y-face.v*face.uvU.y);
    }
    if(finish==4u) { transmission=m.lo.xyz; return m.color; }
    float3 c=m.color;
#ifdef RT_CHECKER
    if(kind==4u && m.ior<0 && m.textureLayer!=0u) {
        ray=reflect(ray,n);
        float phi=abs(ray.x)+abs(ray.z)>0 ? atan2(ray.z,ray.x) : 0;
        float2 sky=float2(.5+phi*.159154943,clamp(acos(clamp(ray.y,-1.,1.))*.318309886,.002,.998));
        return c*studioTex(m.textureLayer,sky);
    }
    if(kind==2u && m.textureLayer!=0u) {
        float3 packedMap=studioTex(m.textureLayer,a.xy,m.alpha < -1.5);
        rough=packedMap.r;
#ifdef WF_CLEAR_SHADOW
        if(m.alpha<0 && asuint(a.w)!=0xffffffffu) {
            Quad face=quads[asuint(a.w)];
            axis=glassNormal(n,face.u,face.v,face.uvU,face.uvV,packedMap.gb*2.0-1.0);
        }
#endif
    }
    [branch] if((groups.z&512u)!=0u && kind==0 && m.ior<0 && intensity.y<0) {
        ior=-m.ior;
        // Keep one additional texel clear of resampled atlas boundaries.
        uint aw,ah,al;
        checkerTexture.GetDimensions(aw,ah,al);
        float2 inset=min(.5,3.0/float2(aw,ah));
        float2 uv=clamp(frac(a.xy),inset,1.0-inset)*.5;
#ifdef WF_TEST_SHARE
        float3 props;
        uint3 key=uint3(m.textureLayer,asuint(uv));
        bool leader=WaveIsFirstLane();
        bool reuse=all(key==WaveReadLaneFirst(key));

        props=glow=c=float3(0,0,0);
        if(leader || !reuse) {
            props=studioTex(m.textureLayer,uv+float2(0,.5));
            glow=4*studioTex(m.textureLayer,uv+float2(.5,0));
            c=studioTex(m.textureLayer,uv);
        }
        props=reuse ? WaveReadLaneFirst(props) : props;
        glow=reuse ? WaveReadLaneFirst(glow) : glow;
        c=reuse ? WaveReadLaneFirst(c) : c;
#else
        // Reserved Studio atlas metadata: constant roughness and Mix factor.
        float3 props;
        [branch] if(m.color.r<1.0)
            props=float3(m.color.gb,0.0);
        else props=studioTex(m.textureLayer,uv+float2(0,.5));
        [branch] if(m.color.r==1.0 || m.color.r==0.125) glow=4*studioTex(m.textureLayer,uv+float2(.5,0));
        c=studioTex(m.textureLayer,uv);
#endif
        float3 extra=studioTex(m.textureLayer,uv+.5);
        // Packed R carries roughness or tint. GB retain tangent slopes.
        if(m.color.r==0.5) {
            props=float3(extra.r,1.0,0.0);
            extra.r=.75;
        }
        skin=props.b;
        // Signed XY around byte 128. Restore slopes after bilinear interpolation.
        bool narrowMix=m.color.r==.984375 || m.color.r==.9921875;
        if(narrowMix) {
            extra.gb=.5+(extra.gb*255.0-128.0)*(m.color.r==.9921875 ? 0.5/4064.0 : 0.5/254.0);
        }
        bool packedMix=narrowMix || m.color.r==.375 || m.color.r==.625 || m.color.r==.875 || m.color.r==.9375 || m.color.r==.96875;
        bool painted=packedMix || (extra.r>.999 && extra.g<.001 && (abs(extra.b-.45)<.006 || abs(extra.b-.55)<.006) && skin==0.0);
        if(packedMix) {
            // Use tint and slopes in place, without a round trip via emission.
            transmission.x=-5.0-clamp(extra.r,0.0,1.0);
            transmission.z=(narrowMix || m.color.r==.96875) ? 4.0 : m.color.r==.9375 ? 3.0 : m.color.r==.875 ? 2.0 : m.color.r==.625 ? 1.0 : 0.0;
            extra.r=1.0;
            glow*=0.0;
        } else if(painted) {
            extra.gb=glow.rg*.25;
            transmission.x=(extra.b<.5 ? -5.0 : -1.0)-clamp(glow.b*.25,0.0,1.0);
            glow*=0.0;
        }
#ifdef WF_CLEAR_SHADOW
        if(skin>0) c=lerp(c,extra,skin);
        else {
            // A reserved value outside the packed normal disk marks
            // Blender's constant-weight Diffuse/Glossy Mix Shader.
            if(!painted && extra.r>.999 && extra.g<.001 && ((extra.b>.01 && extra.b<.34) || (extra.b>.66 && extra.b<.99))) {
                transmission.x=extra.b>.5 ? -3.0-clamp((extra.b-.675)/.30,0.0,1.0)
                                           : -1.0-clamp((extra.b-.025)/.30,0.0,1.0);
            } else {
                // Narrow signed normal tile, centered exactly on byte 128.
                if(props.g>.999 && abs(extra.r-.625)<.003 && glow.b==0.0) {
                    extra.gb=.5+(extra.gb*255.0-128.0)*(0.5/8128.0);
                    extra.r=.75;
                }
                // Reserved glossy atlas tag, separate from dielectric F0.
                if(props.g>.999 && abs(extra.r-.75)<.003 && glow.b==0.0)
                    finish=6u;
                else if(!painted) transmission.x=extra.r;
#ifdef WF_STUDIO_TRANSMISSION
                if(extra.r>=.5 && glow.b>3.99) {
                    transmission.x=max(0.0,extra.r-128.0/255.0);
                    transmission.y=clamp(glow.r*.25,0.0,1.0);
                    ior=1.0+glow.g*.5;
                    glow*=0.0;
                }
#endif
                [branch] if((narrowMix ? abs(extra.g-.5)+abs(extra.b-.5)>1e-7 : extra.g+extra.b>0.0) && asuint(a.w)!=0xffffffffu) {
                    Quad face=quads[asuint(a.w)];
                    axis=glassNormal(n,face.u,face.v,face.uvU,face.uvV,extra.gb*2.0-1.0);
                }
            }
        }
#else
        if(skin>0.0) c=lerp(c,extra,skin);
#endif
        rough=clamp(props.r*props.r,(finish==6u || painted) ? .001 : .025,1.0);
        metal=clamp(props.g,0.0,1.0);
        return c;
    }
    if(intensity.y<0 && (kind==0 || kind==4))
        c*=studioTex(m.textureLayer,a.xy*m.uvScale+m.uvOffset);
#endif
    return c;
}
#include "../include/path_wave.inc"
#ifdef WF_GRAPH
struct GridRecord { uint3 grid : SV_DispatchGrid; };
struct TileRecord { uint base; };
// Cull empty 64-pixel shadow tiles before launching the ray-query node.
[Shader("node")]
[NodeLaunch("broadcasting")]
[NodeIsProgramEntry]
[NodeMaxDispatchGrid(65535,1,1)]
[NumThreads(64,1,1)]
void QueueShadow(DispatchNodeInputRecord<GridRecord> input, uint3 tid:SV_DispatchThreadID,
                 [MaxRecords(64)] NodeOutput<TileRecord> TraceShadow) {
    uint base=tid.x*64, size=dimensions.x*dimensions.y;
    bool activeTile=false;
    if(base<size) activeTile=asuint(outputImage[6*size+base].y)!=0;
    ThreadNodeOutputRecords<TileRecord> work=TraceShadow.GetThreadNodeOutputRecords(activeTile ? 1 : 0);
    if(activeTile) work.Get().base=base;
    work.OutputComplete();
}
[Shader("node")]
[NodeLaunch("broadcasting")]
[NodeDispatchGrid(1,1,1)]
[NumThreads(64,1,1)]
void TraceShadow(DispatchNodeInputRecord<TileRecord> tile,uint lane:SV_GroupIndex) {
    wfRun(tile.Get().base,lane,dimensions.x*dimensions.y,groups.x,groups.y,dimensions.z,false,false);
}
#else
#ifndef WF_ROWS
#define WF_ROWS 8
#endif
[numthreads(8,WF_ROWS,1)]
void main(uint3 groupId:SV_GroupID,uint lane:SV_GroupIndex) {
    uint base=(groupId.y*((dimensions.x+7)/8)+groupId.x)*(8*WF_ROWS);
    if(base>=dimensions.x*dimensions.y) return;
    wfRun(base,lane,dimensions.x*dimensions.y,groups.x,groups.y,dimensions.z,(groups.z&1u)!=0u,groups.x/3u+1u==(dimensions.w&0xffffffu));
}

#endif
