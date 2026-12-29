#define WF_DX 1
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
    Quad q=quads[lights[k]];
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
        Material m=materials[x.material];
        bin=m.kind==4u ? ((m.texturePad.x&127u)==2u ? 2u : 1u) : m.kind==0u ? 0u : 3u;
    }
    return x.found;
}
float3 wfSurface(float4 a,float3 n,out float3 axis,out uint finish,out float rough,out uint kind,out float ior,out float3 glow,out float skin,out float metal,out float3 transmission) {
    glow=0; skin=0; metal=-1.0; transmission=0;
    Material m=materials[asuint(a.z)];
    kind=m.kind==5 ? 4 : m.kind==4 ? 0 : m.kind;
    ior=m.ior;
    rough=m.alpha;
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
    if((groups.z&512u)!=0u && kind==0 && all(c==1.0) && intensity.y<0) {
        float2 uv=clamp(frac(a.xy),.001,.999)*.5;
        float3 props=checkerTexture.SampleLevel(checkerSampler,float3(uv+float2(0,.5),m.textureLayer),0).rgb;
        glow=4*checkerTexture.SampleLevel(checkerSampler,float3(uv+float2(.5,0),m.textureLayer),0).rgb;
        c=checkerTexture.SampleLevel(checkerSampler,float3(uv,m.textureLayer),0).rgb;
        skin=props.b;
        if(skin>0) c=lerp(c,checkerTexture.SampleLevel(checkerSampler,float3(uv+.5,m.textureLayer),0).rgb,skin);
        rough=clamp(props.r*props.r,.025,1.0);
        metal=clamp(props.g,0.0,1.0);
        return c;
    }
    if(intensity.y<0 && (kind==0 || kind==4))
        c*=checkerTexture.SampleLevel(checkerSampler,float3(a.xy*m.uvScale+m.uvOffset,m.textureLayer),0).rgb;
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
