// A block packs 64 items. Global mode concatenates their ranges across
// the film. Random dimensions always use the original pixel ID.
// Plane 0 accumulates radiance. Planes 1..3 hold ray + throughput,
// 4..5 hit data then shadow rays, 6 queue indices, 7 shadow weight.
// Packed rays release plane 3 for shadow weight. Adaptive mode appends
// mean, M2 and guide planes after the resulting seven or eight planes.
// Flags: 1 force sort, 2 global, 4 compressed, 8 finishes, 16 adaptive.
#ifdef WF_DX
#ifndef WF_ROUTE
#define WF_ROUTE 0
#endif
#ifndef WF_HAIR
#define WF_HAIR 0
#endif
#ifndef WF_LINK
#define WF_LINK 0
#endif
#ifndef WF_BOUNCE
#define WF_BOUNCE 0
#endif
#define V float3
#define F float4
#define U uint4
#define bits asuint
#define floats asfloat
#define WF_SHARED groupshared
#define WF_SYNC GroupMemoryBarrierWithGroupSync()
#define WF_ADD(dst,x,old) InterlockedAdd(dst,x,old)
#else
#define V vec3
#define F vec4
#define U uvec4
#define bits floatBitsToUint
#define floats uintBitsToFloat
#define WF_SHARED shared
#define WF_SYNC barrier()
#define WF_ADD(dst,x,old) old=atomicAdd(dst,x)
#endif
// Four byte counters, at most 64 increments each. Addition cannot
// carry between bins. All lanes enter, including holes with a zero addend.
#if defined(WF_DX) || defined(WF_SUBGROUP)
#ifdef WF_DX
#define WF_SUM(x) WaveActiveSum(x)
#define WF_PREFIX(x) WavePrefixSum(x)
#define WF_FIRST WaveIsFirstLane()
#define WF_READ(x) WaveReadLaneFirst(x)
#else
#define WF_SUM(x) subgroupAdd(x)
#define WF_PREFIX(x) subgroupExclusiveAdd(x)
#define WF_FIRST (gl_SubgroupInvocationID==subgroupBroadcastFirst(gl_SubgroupInvocationID))
#define WF_READ(x) subgroupBroadcastFirst(x)
#endif
#define WF_RESERVE(counter,delta,result) { \
    uint increment=(delta); \
    if((options&16384u)!=0u) { \
        uint totalWave=WF_SUM(increment), priorWave=0u; \
        if(WF_FIRST && totalWave!=0u) { WF_ADD(counter,totalWave,priorWave); } \
        result=WF_READ(priorWave)+WF_PREFIX(increment); \
    } else if(increment!=0u) { WF_ADD(counter,increment,result); } \
}
#else
#define WF_RESERVE(counter,delta,result) { uint increment=(delta); if(increment!=0u) { WF_ADD(counter,increment,result); } }
#endif
// Dispatch records are {count, ceil(count/64), 1, 1}. A distinct record
// per producer keeps even skipped passes empty without CPU readback.
#ifdef WF_DX
uint wfFlags(){ return groups.z; }
uint wfIndex(uint addr,uint k){ return asuint(outputImage[addr][k]); }
uint wfDepth(){ return dimensions.w&0xffffffu; }
uint wfHeader(uint size,uint j){return 8u+4u*j;}
uint wfCount(uint h){return counters[h];}
uint wfReserve(uint h,uint count) {
    uint start;
    InterlockedAdd(counters[h],count,start);
    InterlockedMax(counters[h+1u],(start+count+63u)/64u);
    return start;
}
void wfEnqueue(uint size,uint index,uint stream,uint pixel) {
    outputImage[6u*size+index][stream]=asfloat(pixel);
}
uint wfPack(float a,float b){return f32tof16(a)|(f32tof16(b)<<16u);}
float2 wfUnpack(uint x){return float2(f16tof32(x),f16tof32(x>>16u));}
#define W2 float2
#else
uint wfFlags(){return wfFixedFlags==0xffffffffu ? uint(params.up.w) : wfFixedFlags;}
uint wfIndex(uint addr,uint k){return state[addr][k];}
uint wfDepth(){return (scenePaths()&0x7ffffu)+1u;}
uint wfHeader(uint size,uint j){return size*(((wfFlags()&32u)!=0u ? 2u : 0u)+((wfFlags()&16u)!=0u ? 3u : 0u)+((wfFlags()&4u)!=0u ? 7u : 8u))+((wfFlags()&512u)!=0u ? 1024u : 0u)+j;}
uint wfCount(uint h){return state[h].x;}
uint wfReserve(uint h,uint count) {
    uint start=atomicAdd(state[h].x,count);
    atomicMax(state[h].y,(start+count+63u)/64u);
    return start;
}
void wfEnqueue(uint size,uint index,uint stream,uint pixel) {
    state[6u*size+index][stream]=pixel;
}
uint wfPack(float a,float b){return packHalf2x16(vec2(a,b));}
vec2 wfUnpack(uint x){return unpackHalf2x16(x);}
#define W2 vec2
#endif
#ifdef WF_TEST_CDF
// One static conditional distribution per group. x = one-based sun,
// y = dominant PMF times count, z = other PMF times count, w = count.
WF_SHARED F wfGlossPmf;
#endif
WF_SHARED uint wfStart;
WF_SHARED uint wfNext;
uint wfOct(V n) {
    n/=max(1e-20,abs(n.x)+abs(n.y)+abs(n.z));
    W2 p=n.xy;
    if(n.z<0.0) p=(1.0-abs(p.yx))*W2(p.x<0.0?-1.0:1.0,p.y<0.0?-1.0:1.0);
    return uint(round((p.x+1.0)*32767.5))|(uint(round((p.y+1.0)*32767.5))<<16u);
}
V wfNormal(uint word) {
    W2 p=W2(word&65535u,word>>16u)/32767.5-1.0;
    V n=V(p,1.0-abs(p.x)-abs(p.y));
    if(n.z<0.0) n.xy=(1.0-abs(p.yx))*W2(p.x<0.0?-1.0:1.0,p.y<0.0?-1.0:1.0);
    return normalize(n);
}
// The camera and every continuation write directly in the selected layout.
// Only the ray fields move. A short last tile ends exactly at the hit plane.
uint wfRaySlot(uint size,uint i,uint field) {
    if(WF_ROUTE!=14 && WF_ROUTE!=15) return (field+1u)*size+i;
    uint width=WF_ROUTE==14 ? 32u : 64u;
    uint start=i&~(width-1u);
    uint fields=(wfFlags()&4u)!=0u ? 2u : 3u;
    return size+start*fields+field*min(width,size-start)+(i-start);
}
void wfSaveTaggedRay(uint size,uint i,V origin,V d,V beta,float pdf,float tag,float depthTag) {
    wfStore(wfRaySlot(size,i,0u),F(origin,depthTag));
    if((wfFlags()&4u)!=0u) {
        // Throughput is nonnegative. Preserve position and MIS density in FP32.
        V b=min(beta,V(65504,65504,65504));
        wfStore(wfRaySlot(size,i,1u),F(floats(wfOct(d)),floats(wfPack(b.x,b.y)),
            floats(wfPack(b.z,tag)),pdf));
    } else {
        wfStore(wfRaySlot(size,i,1u),F(d,tag));
        wfStore(wfRaySlot(size,i,2u),F(beta,pdf));
    }
}
void wfSaveRay(uint size,uint i,V origin,V d,V beta,float pdf,bool delta) {
    wfSaveTaggedRay(size,i,origin,d,beta,pdf,delta ? 1.0 : 0.0,1.0);
}
F wfDirection(uint size,uint i) {
    F d=wfLoad(wfRaySlot(size,i,1u));
    if((wfFlags()&4u)!=0u) return F(wfNormal(bits(d.x)),wfUnpack(bits(d.z)).y);
    return d;
}
F wfThroughput(uint size,uint i) {
    if((wfFlags()&4u)==0u) return wfLoad(wfRaySlot(size,i,2u));
    F d=wfLoad(wfRaySlot(size,i,1u));
    return F(wfUnpack(bits(d.y)),wfUnpack(bits(d.z)).x,d.w);
}
#ifdef WF_DX
#define WF_DIM uint2
uint2 wfDimensions(){return dimensions.xy;}
#else
#define WF_DIM uvec2
uvec2 wfDimensions(){return uvec2(imageSize(outputImage));}
#endif
uint wfBasePlanes(){return (wfFlags()&4u)!=0u ? 7u : 8u;}
// The reflected share follows the primary lobe, including through later
// vertices. Primary NEE has its own direction and therefore its own share.
// Store RGB8 as an exactly representable integer, never quantize beauty.
bool wfSplit(){return (wfFlags()&32u)!=0u;}
uint wfAlbedo(uint size,uint i){return (wfBasePlanes()+3u)*size+i;}
uint wfSpec(uint size,uint i){return (wfBasePlanes()+4u)*size+i;}
float wfShare(V spec,V response) {
    V f=clamp(spec/max(response,V(1e-20,1e-20,1e-20)),V(0,0,0),V(1,1,1));
    return dot(round(f*255.0),V(1,256,65536));
}
F queueMean(uint i) {
    WF_DIM dim=wfDimensions();
    F m=wfLoad(wfBasePlanes()*dim.x*dim.y+i);
    m.w=abs(m.w);
    return m;
}
F queueMoments(uint i,uint size){return wfLoad((wfBasePlanes()+1u)*size+i);}
F resolveSignal(uint i,uint size){return F(0,0,0,0);}
F resolveGuide(uint i,uint size){return wfLoad((wfBasePlanes()+2u)*size+i);}
#include "adaptive_resolve.inc"
#include "path_filter.inc"
// The final shadow dispatch only covers visible candidates. Retire the
// previous sample on the next full-film launch, including misses.
uint wfResearch() {
#ifdef WF_RESEARCH
    return wfFlags();
#elif defined(WF_ROULETTE)
    return wfFlags()&4456448u;
#else
    return 0u;
#endif
}
// Scratch is per film pixel, never per sorted lane. Local queues only.
float wfRand(inout uint s);
uint wfHistory(uint size,uint i) {
    return (wfBasePlanes()+3u+(wfSplit()?2u:0u))*size+1024u+i;
}
#ifdef WF_PATH_RESERVOIR
#include "path_reservoir.inc"
#endif
#if defined(WF_SKIP_GI) || defined(WF_REUSE_COUNTS)
#include "path_skip.inc"
#endif
// Publish indices, not payloads. Primary shade/shadow dispatches finish
// before any consumers run. Highest film index wins ties deterministically.
uint studioCell(V p,float scale,uint salt,uint size) {
    V cell=floor(p*scale);
    uint h=bits(cell.x)*0x7feb352du ^ bits(cell.y)*0x846ca68bu ^ bits(cell.z)*0x9e3779b9u ^ salt;
    h=(h^(h>>16u))*0x85ebca6bu;
    return (h^(h>>13u))%size;
}
// Immutable per-sample primary records. The preceding shade dispatch clears
// the two owner tables before the shadow pass publishes any addresses.
uint fiberCell(V source,V dir,uint size,uint level) {
    uint mask=level==0u ? 0xffc0ffc0u : 0xff00ff00u;
    return studioCell(source,level==0u ? 500.0 : 125.0,wfOct(-dir)&mask,size);
}
void fiberReset(uint size,uint i) {
#ifdef WF_DX
    counters[8u+i]=0u;
    counters[8u+size+i]=0u;
#else
    state[wfHistory(size,i)+4u*size]=U(0,0,0,0);
#endif
}
void fiberPublish(uint size,uint key,uint level,uint i) {
#ifdef WF_DX
    InterlockedMax(counters[8u+key+size*level],i+1u);
#else
    atomicMax(state[wfHistory(size,key)+4u*size][level],i+1u);
#endif
}
uint fiberOwner(uint size,uint key,uint level) {
#ifdef WF_DX
    return counters[8u+key+size*level];
#else
    return state[wfHistory(size,key)+4u*size][level];
#endif
}
void studioClear(uint size,uint i) {
#ifdef WF_DX
    counters[8u+i]=0u;
    counters[8u+size+i]=0u;
#else
    state[wfHistory(size,i)+10u*size]=U(0,0,0,0);
#endif
}
void studioPublish(uint size,uint key,uint channel,uint i) {
#ifdef WF_DX
    InterlockedMax(counters[8u+key+size*channel],i+1u);
#else
    atomicMax(state[wfHistory(size,key)+10u*size][channel],i+1u);
#endif
}
uint studioFind(uint size,uint key,uint channel) {
#ifdef WF_DX
    return counters[8u+key+size*channel];
#else
    return state[wfHistory(size,key)+10u*size][channel];
#endif
}
// Sample word high bits are uniform within the dispatch. Only native,
// local adaptive studio sequences use them.
uint studioRawWord() {
#ifdef WF_DX
    return groups.y;
#else
    return uint(params.right.w);
#endif
}
// Preserve the full service frame number in bits 8..13.
uint visibilityMode(uint w) {
    return (w&1245184u)==1245184u ? ((w>>15u)&1u)|((w>>18u)&2u)|((w>>19u)&12u) : 0u;
}
bool temporalLamp(uint mode){return mode>=6u && mode!=10u && mode!=11u;}
bool fastTicket(uint mode){return mode==11u || mode==13u;}
uint studioWord() {
    uint w=studioRawWord();
    return visibilityMode(w)!=0u ? w&~(65536u|131072u|32768u|524288u|8388608u|6291456u) : w;
}
uint earBase(uint size,uint i) {
    return wfHistory(size,i)+(((studioWord()&2097152u)!=0u ? 3u :
                               ((studioWord()&1048576u)!=0u || (wfResearch()&8192u)!=0u) ? 1u : 0u))*size;
}
bool areaReplay(uint s){return s>=6u && (s%8u==6u || s%8u==7u);}
#ifdef WF_DI_QUEUE
#if WF_DI_RETRY != 1 || !defined(WF_FRAME_PAIR) || !defined(WF_DI_TAIL)
#error Queue requires two pilots and one retry
#endif
#define wfAdd(sz,px,v,b,share) wfAddFrame(sz,px,v,b,share,frameDI,false)
void wfAddFrame(uint size,uint i,V value,uint bounce,float directShare,uint frame,bool glint) {
#else
void wfAdd(uint size,uint i,V value,uint bounce,float directShare) {
#endif
#if defined(WF_SHADOW_AUDIT) || defined(WF_DI_COUNT)
    return;
#endif
    if((studioWord()&2097152u)!=0u && areaReplay(studioWord()&255u))
        value*=wfLoad(wfHistory(size,i)+2u*size).x;
#ifdef WF_DI_TAIL
    // Biased option: untouched camera hits and all primary direct lighting.
    // Only consult history for large indirect contributions.
    if(bounce>0u) {
        float lum=dot(value,V(0.2126,0.7152,0.0722));
        if(lum>8.0) {
#ifdef WF_DI_RETRY
            F pilot=wfLoad(i);
            float limit=max(8.0,4.0*abs(pilot.w));
            // Negative W marks a clipped pixel. Preserve the same limit
            // for the second pilot and all remaining pilot contributions.
            if(lum>limit) {
#ifdef WF_DI_QUEUE
                // One writer per pixel per phase. The last shadow stage never
                // produces continuation rays, leaving its header free.
                if(pilot.w>=0.0) {
                    uint h=wfHeader(size,(3u*frame+2u)*3u*wfDepth()-1u);
                    wfEnqueue(size,wfReserve(h,1u),3u,i);
                }
#ifdef WF_DI_GLINT
                // Preserve a bounded shoulder on specular emitter hits.
                if(glint) limit+=limit*(1.0-limit/lum);
#endif
#endif
                wfStore(i,F(pilot.xyz,-max(2.0,abs(pilot.w))));
            }
#else
            float limit=max(8.0,4.0*wfLoad(i).w);
#endif
            value*=min(1.0,limit/lum);
        }
    }
#endif
    wfAcc(i,value);
#ifdef WF_PATH_RESERVOIR
    if(bounce>0u) wfAcc(pathRecord(size,i)+3u*size,value);
#endif
#ifndef WF_TERMINAL_AUDIT
    if(bounce>0u && (studioWord()&1048576u)!=0u)
        wfAcc(wfHistory(size,i),value);
#endif
    if(wfSplit()) {
        uint addr=wfSpec(size,i);
        F sum=wfLoad(addr);
        uint p=uint(bounce==0u ? directShare : sum.w);
        V fraction=V(p&255u,(p>>8u)&255u,p>>16u)/255.0;
        wfStore(addr,F(sum.xyz+fraction*value,sum.w));
    }
}
// Pilot requires research scratch and cannot coexist with the indirect plane.
// Exclusive modes use the indirect+pilot pair and frame bits 10..11.
// 00 surface, 01 weight window, 10 film shift, 11 stochastic fiber shadow. Bits 8..9 are mode-local.
bool surfaceCache(){return (studioWord()&1117184u)==1114112u;}
bool filmShift(){return (studioWord()&1117184u)==1116160u;}
bool weightWindow(){return (studioWord()&1117184u)==1115136u;}
bool windowStats(){return weightWindow() && (studioWord()&512u)!=0u;}
bool surfaceStats(){return surfaceCache() && (studioWord()&512u)!=0u;}
uint studioFrame(){return (studioWord()&1114112u)==1114112u || (studioWord()&6291456u)!=0u ? 0u : (studioWord()>>8u)&63u;}
bool compactEar(){return (studioWord()&4194816u)==4194816u;}
bool guardedArea(){return (studioWord()&2097408u)==2097408u;}
bool studioPilot(){return (studioWord()&1114112u)==65536u && (wfResearch()&1572864u)!=0u;}

// Immutable world-space diffuse records after four training samples.
// 0 indirect sum, 1 centroid/primitive, 2 tint sum/normal, 3 irradiance/pi
// and fourth-sample validity, 4 Vulkan hash, 5 optional diagnostic counts.
void surfaceRetire(uint size,uint i,uint s,uint samples) {
    uint j=wfHistory(size,i);
    if(s==0u) {
#ifdef WF_DX
        counters[8u+i]=0u;
#else
        state[j+4u*size]=U(0,0,0,0);
#endif
        wfStore(j+size,F(0,0,0,0));
        wfStore(j+2u*size,F(0,0,0,0));
        wfStore(j+3u*size,F(0,0,0,0));
        if(surfaceStats()) wfStore(j+5u*size,F(0,0,0,0));
    } else if(s==4u) {
        F record=wfLoad(j+size);
        F valid=wfLoad(j+3u*size);
        if(valid.w!=4.0) return;
        V rho=wfLoad(j+2u*size).xyz;
        V light=wfLoad(j).xyz*float(samples)/max(rho,V(.001,.001,.001));
        wfStore(j+3u*size,F(light,4));
        uint key=studioCell(record.xyz,48.0,bits(record.w),size);
#ifdef WF_DX
        InterlockedMax(counters[8u+key],i+1u);
#else
        atomicMax(state[wfHistory(size,key)+4u*size].x,i+1u);
#endif
    }
}
bool surfaceQuery(uint size,uint i,uint s,V p,V n,uint primitive,V tint,out V value) {
    uint j=wfHistory(size,i);
    value=V(0,0,0);
    if(s<4u) {
        F a=wfLoad(j+size), b=wfLoad(j+2u*size);
        if(s!=0u && (wfLoad(j+3u*size).w!=float(s) || bits(a.w)!=primitive ||
           distance(a.xyz,p)>.018 || dot(wfNormal(bits(b.w)),n)<.995)) return false;
        wfStore(j+size,F(a.xyz+(p-a.xyz)/float(s+1u),floats(primitive)));
        wfStore(j+2u*size,F(b.xyz+tint,floats(wfOct(n))));
        wfStore(j+3u*size,F(0,0,0,float(s+1u)));
        return false;
    }
    if(surfaceStats()) wfAcc(j+5u*size,V(1,0,0));
    uint key=studioCell(p,48.0,primitive,size);
#ifdef WF_DX
    uint owner=counters[8u+key];
#else
    uint owner=state[wfHistory(size,key)+4u*size].x;
#endif
    if(owner==0u) return false;
    uint k=wfHistory(size,owner-1u);
    F a=wfLoad(k+size);
    V delta=p-a.xyz;
    if(bits(a.w)!=primitive || dot(delta,delta)>.000324 ||
       dot(n,wfNormal(bits(wfLoad(k+2u*size).w)))<.995) return false;
    V light=wfLoad(k+3u*size).xyz;
    float corrected=0.0;
    if((studioWord()&256u)!=0u) {
        // Directional finite difference, clamped to the measured segment.
        uint peer=(owner-1u)^1u;
        if(peer>=size || peer/wfDimensions().x!=(owner-1u)/wfDimensions().x) return false;
        uint r=wfHistory(size,peer);
        F b=wfLoad(r+size), other=wfLoad(r+3u*size);
        V axis=b.xyz-a.xyz;
        float d2=dot(axis,axis);
        if(other.w!=4.0 || bits(b.w)!=primitive || d2<1e-9 || d2>.0009 ||
           dot(n,wfNormal(bits(wfLoad(r+2u*size).w)))<.995 ||
           length(light-other.xyz)>.015+.35*length(light)) return false;
        float t=clamp(dot(delta,axis)/d2,0.0,1.0);
        if(length(delta-axis*t)>.006) return false;
        light+=t*(other.xyz-light);
        corrected=t>0.0 ? 1.0 : 0.0;
    }
    if(surfaceStats()) wfAcc(j+5u*size,V(0,1,corrected));
    value=tint*light;
    return true;
}
bool studioCold(uint size,uint i,uint channel) {
    if(!studioPilot()) return false;
    uint packedCount=uint(wfLoad(wfHistory(size,i)+17u*size)[channel]);
    uint trials=packedCount&4095u;
    return trials>=8u && (packedCount>>12u)*16u<trials;
}
// In a diagnostic pass each channel stores attempts + 4096 * successes.
// Keep the diagnostic plane separate from the shadow records.
bool studioStats(){return (wfResearch()&2105344u)==2105344u;}
void studioTick(uint size,uint i,V delta) {
    if(studioStats() || studioPilot()) {
        uint addr=wfHistory(size,i)+17u*size;
        wfStore(addr,wfLoad(addr)+F(delta,0));
    }
}
F studioPacked(F a,F b) {
    a=clamp(a,F(-65504,-65504,-65504,-65504),F(65504,65504,65504,65504));
    b=clamp(b,F(-65504,-65504,-65504,-65504),F(65504,65504,65504,65504));
    return floats(U(wfPack(a.x,a.y),wfPack(a.z,a.w),wfPack(b.x,b.y),wfPack(b.z,b.w)));
}
F studioBias(F x){return F(wfUnpack(bits(x.x)),wfUnpack(bits(x.y)));}
F studioSlope(F x){return F(wfUnpack(bits(x.z)),wfUnpack(bits(x.w)));}
void wfCountRay(uint size,uint i,V count) {
#ifdef WF_REUSE_COUNTS
    wfAcc(reuseCounter(size,i),count);
#endif
    if((wfResearch()&8192u)!=0u && !studioStats() && (studioWord()&32768u)==0u) {
        uint j=wfHistory(size,i);
        wfStore(j,wfLoad(j)+F(count,0));
    }
}
// Fixed elevation for the screen baseline. World cells additionally
// learn two input weights by backpropagating the RGB residual.
// Each positive ReLU on the sphere integrates to pi. Nonnegative
// online readout weights are also the mixture masses for cosine sampling.
bool directionalFit() {
    return (wfResearch()&(~8191u))==32768u && (studioWord()&32768u)!=0u;
}
V guideAxis(uint k) {
    return (k==0u ? V(1,1,1) : k==1u ? V(1,-1,-1) :
            k==2u ? V(-1,1,-1) : V(-1,-1,1))*.57735026919;
}
F guideFeatures(V d) {
    return max(F(0,0,0,0),F(dot(d,guideAxis(0u)),dot(d,guideAxis(1u)),
                            dot(d,guideAxis(2u)),dot(d,guideAxis(3u))));
}
float studioHidden(V d,F frame) {
    // Constant predictor control: identical world lookup, storage and update gate.
    if((wfResearch()&(~8191u))==(1048576u|131072u) && (studioWord()&32768u)!=0u) return 0.0;
    return max(0.0,d.z+d.x*frame.y+d.y*frame.z);
}
#ifdef WF_LIGHT_LAYERS
// One lane owns each path at a given stage. Keep the selected light in the
// unused split-share slot until its shadow test has returned.
uint wfLayerCount(uint size){return uint(wfLoad((wfBasePlanes()+3u)*size).x);}
// Include directional unlit emitters in the same transport partition as glow.
void wfRecordEmission(uint size,uint i,uint bounce,V emitted,float tag) {
#ifdef WF_EMISSION_AUDIT
    // Last event only. Camera emission remains in its own RGB planes.
    if(bounce>0u && wfLayerCount(size)>=10u) {
        uint bin=(bounce>1u ? 2u : 0u)+(tag==1.0 ? 1u : 0u);
        uint addr=wfHistory(size,i)+(7u+bin)*size;
        F e=wfLoad(addr);
        e.w+=dot(emitted,V(.2126,.7152,.0722));
        wfStore(addr,e);
    }
#endif
    uint count=wfLayerCount(size);
    if(bounce>=2u || (bounce==0u && count>=3u)) {
        uint slot=wfHistory(size,i)+(bounce==0u ? 1u : count+1u)*size;
        for(uint k=0u;k<3u;++k) {
            F data=wfLoad(slot+k*size);
            data.w+=emitted[k];
            wfStore(slot+k*size,data);
        }
    }
}
// Extra light-layer alpha channels 6..9 store linear solar energy.
void wfSolarEnergy(uint size,uint i,uint bounce,uint pair,V value) {
    uint addr=wfHistory(size,i)+(7u+pair+(bounce==0u ? 0u : 1u))*size;
    F data=wfLoad(addr);
    data.w+=dot(value,V(.2126,.7152,.0722));
    wfStore(addr,data);
}
void wfLayerAdd(uint size,uint i,uint light,uint bounce,V value) {
#ifndef WF_EMISSION_AUDIT
    if(wfLayerCount(size)>=10u) {
        uint address=(wfBasePlanes()+3u)*size;
        if(wfLoad(address+10u).w==-1831.0 && float(light+1u)==floor(wfLoad(address+26u).w))
            wfSolarEnergy(size,i,bounce,0u,value);
    }
#endif
    uint base=wfHistory(size,i)+size;
    wfAcc(base+light*size,value);
    if(bounce==0u) wfAcc(base+wfLayerCount(size)*size,value);
}
#endif
bool wfUpdate(uint i,uint size,uint sampleNo,uint samples) {
    if(sampleNo==0u && visibilityMode(studioRawWord())!=0u) {
        uint row=wfHistory(size,i)+size;
        uint mode=visibilityMode(studioRawWord());
        if(mode<5u || studioFrame()==0u) wfStore(row,F(0,0,0,0));
        if(studioFrame()==0u && (studioRawWord()&8388608u)!=0u)
            wfStore(row+((mode==1u || mode==3u)?2u:1u)*size,F(0,0,0,0));
    }
#ifdef WF_LIGHT_LAYERS
    if(sampleNo==0u)
        for(uint k=0u;k<=wfLayerCount(size)+2u;++k) wfStore(wfHistory(size,i)+(1u+k)*size,F(0,0,0,0));
#endif
    if(windowStats() && sampleNo==0u) wfStore(wfHistory(size,i)+size,F(0,0,0,0));
    if(surfaceCache() && sampleNo<=4u) surfaceRetire(size,i,sampleNo,samples);
    if((wfResearch()&1572864u)!=0u) studioClear(size,i);
    if(sampleNo==0u && studioFrame()!=0u) {
        // Previous resolve already retired the final sample. Retain Welford
        // mean, M2, guide, convergence, model and reservoirs in place.
        if(studioPilot()) wfStore(wfHistory(size,i)+17u*size,F(0,0,0,0));
        return wfLoad(wfBasePlanes()*size+i).w>0.0;
    }
    if(sampleNo==0u) {
        uint j=wfHistory(size,i);
        if((studioWord()&2097152u)!=0u) wfStore(j+size,F(0,0,0,0));
        if((studioWord()&4194304u)!=0u) {
            uint e=earBase(size,i);
            wfStore(e,F(0,0,0,0));
            if(!compactEar()) wfStore(e+size,F(0,0,0,0));
        }
        if((studioWord()&1048576u)!=0u) wfStore(j,F(0,0,0,0));
        if((wfResearch()&16384u)!=0u) wfStore(j,F(0,0,0,0));
        if((wfResearch()&1048576u)!=0u) {
            wfStore(j+11u*size,F(0,0,0,0));
            wfStore(j+12u*size,F(0,0,0,0));
        }
        if((wfResearch()&2097152u)!=0u) {
            wfStore(j+6u*size,F(0,0,0,0));
            for(uint z=13u;z<17u;++z) wfStore(j+z*size,F(0,0,0,0));
        }
        if((wfResearch()&65536u)!=0u) {
            wfStore(j+8u*size,F(0,0,0,0));
            wfStore(j+9u*size,F(0,0,0,0));
        }
        if((wfResearch()&229376u)!=0u) wfStore(j+2u*size,F(0,0,0,0));
        if((wfResearch()&229376u)!=0u) {
            wfStore(j+3u*size,F(0,0,0,0));
            wfStore(j+4u*size,F(0,0,0,0));
        }
        if(studioPilot()) wfStore(j+17u*size,F(0,0,0,0));
        if((wfResearch()&131072u)!=0u) {
            wfStore(j+5u*size,F(0,0,0,0));
        }
        if((wfResearch()&8192u)!=0u) wfStore(j+(studioStats()?17u*size:0u),F(0,0,0,0));
        if(wfSplit()) {
            wfStore(wfAlbedo(size,i),F(0,0,0,0));
            wfStore(wfSpec(size,i),F(0,0,0,0));
        }
        wfStore(wfBasePlanes()*size+i,F(0,0,0,0));
        wfStore((wfBasePlanes()+1u)*size+i,F(0,0,0,0));
        wfStore((wfBasePlanes()+2u)*size+i,F(0,0,0,0));
        return true;
    }
    F prev=wfLoad(wfBasePlanes()*size+i);
    if(prev.w<0.0) return false;
    // Publish after fresh even samples only. No writes to reservoirs
    // during either member of a replay pair, even for retired neighbors.
    if((studioWord()&2097152u)!=0u && (sampleNo&1u)!=0u && !areaReplay(sampleNo-1u)) {
        uint h=wfHistory(size,i)+size;
        F res=wfLoad(h);
        float lum=signalY(wfLoad(i).xyz)*float(samples);
        float target=1.0+(guardedArea() ? .125 : .5)*lum/(max(lum,0.0)+.1);
        uint rng=wfSeed(i)^sampleNo*0x75bcd15u;
        res.z+=target;
        res.w+=1.0;
        if(wfRand(rng)*res.z<target) res.xy=F(float(sampleNo-1u),target,0,0).xy;
        wfStore(h,res);
    }
    if((studioWord()&4194304u)!=0u) {
        uint e=earBase(size,i);
        if(compactEar()) {
            // z = opportunities*65536 + traced segments*256 + (p*256-1).
            // Exactly representable through 255 samples. w holds prefix Y.
            F st=wfLoad(e);
            uint packedState=uint(st.z);
            uint steps=(packedState>>8u)&255u;
            if(steps>0u) {
                float p=float((packedState&255u)+1u)/256.0;
                float tail=max(0.0,signalY(wfLoad(i).xyz)-st.w)*float(samples);
                st.x+=tail*tail*p;
                st.y+=float(steps)/p;
                st.z=float(packedState&0xffff0000u);
                wfStore(e,st);
            }
        } else {
            F obs=wfLoad(e+size);
            if(obs.w>0.0 && wfLoad(e).w>0.0) {
                F stats=wfLoad(e);
                float tail=max(0.0,signalY(wfLoad(i).xyz-obs.xyz))*float(samples);
                // Inverse inclusion weighting for the second moment of the
                // unscaled continuation, using actual subsequent trace count.
                stats.x+=tail*tail*stats.w;
                stats.y+=obs.w/stats.w;
                wfStore(e,stats);
                wfStore(e+size,F(0,0,0,0));
            }
        }
    }
    if((wfResearch()&229376u)!=0u) {
        uint j=wfHistory(size,i);
        F prefix=wfLoad(j+3u*size);
        if(prefix.w>0.0) {
            V tail=max(V(0,0,0),(wfLoad(i).xyz-prefix.xyz)*float(samples));
            F proposal=wfLoad(j+2u*size);
            float score=dot(tail,V(.2126,.7152,.0722));
            if((wfResearch()&98304u)==32768u) {
                // Directional first moment of measured indirect contributions.
                F prior=wfLoad(j+4u*size);
                if(directionalFit()) {
                    F x=guideFeatures(proposal.xyz);
                    float e=min(score,2.0)-dot(x,prior);
                    wfStore(j+4u*size,max(F(0,0,0,0),prior+x*(.35*e/(.1+dot(x,x)))));
                } else {
                    V moment=prior.xyz*.8+proposal.xyz*min(score,2.0);
                    wfStore(j+4u*size,F(moment,length(moment)));
                }
            } else if((wfResearch()&65536u)!=0u) {
                F reservoir=wfLoad(j+4u*size);
                float mass=.875*reservoir.w+score;
                uint state = wfSeed(i)^(sampleNo+studioFrame()*samples)*0x94d049bbu;
                F selected=wfLoad(j+8u*size);
                if(score>0.0 && wfRand(state)*mass<score) {
                    reservoir.xyz=proposal.xyz;
                    selected.xyz=tail/score;
                    if((wfResearch()&2097152u)!=0u) {
                        wfStore(j+15u*size,wfLoad(j+13u*size));
                        wfStore(j+16u*size,wfLoad(j+14u*size));
                    }
                }
                // Same forgetting factor for effective path count and target mass.
                wfStore(j+8u*size,F(selected.xyz,.875*selected.w+1.0));
                wfStore(j+4u*size,F(reservoir.xyz,mass));
            }
            if((wfResearch()&131072u)!=0u && !studioCold(size,i,1u)) {
                // Online linear readout of two fixed ReLU features (bias, elevation).
                F params16=wfLoad(j+5u*size), bias=studioBias(params16), slope=studioSlope(params16);
                bool world=(wfResearch()&1048576u)!=0u;
                F frame=F(0,0,0,0);
                if(world) frame=wfLoad(j+12u*size);
                float x=studioHidden(proposal.xyz,frame);
                V err=tail-bias.xyz-x*slope.xyz;
                V delta=err*(.2/(1.0+x*x));
                if(world && x>0.0) {
                    float gradient=clamp(.05*dot(err,slope.xyz),-.02,.02);
                    frame.yz=clamp(frame.yz+gradient*proposal.xy,W2(-1,-1),W2(1,1));
                    wfStore(j+12u*size,frame);
                }
                wfStore(j+5u*size,studioPacked(F(bias.xyz+delta,bias.w+1.0),
                    F(slope.xyz+x*delta,.8*slope.w+.2*dot(err,err))));
            }
            wfStore(j+3u*size,F(0,0,0,0));
        }
    }
    F m=wfLoad((wfBasePlanes()+1u)*size+i);
#ifdef WF_ALBEDO_GUIDE
    // One value per retired sample, including misses. The indirect plane
    // accumulates RGB separately and its fourth component is otherwise free.
    if((studioWord()&1048576u)!=0u) {
        uint address=wfHistory(size,i);
        F sum=wfLoad(address);
        sum.w+=max(0.0,wfLoad(i).w-1.0);
        wfStore(address,sum);
    }
#endif
    V value=wfLoad(i).xyz*float(samples);
    float tolerance=.18;
    // Both native + tube bits select NAS. Native traversal takes precedence.
    if((wfFlags()&3072u)==3072u && prev.w>=4.0 && prev.w<11.0 && samples==12u) {
        float scale=max(.02,length(prev.xyz));
        float cv=sqrt(max(0.0,(m.x+m.y+m.z)/(prev.w-1.0)))/scale;
        float last=length(value-prev.xyz)/scale;
        V hidden=max(V(0,0,0),V(1.0-cv,.5-last,1.0-10.0*scale));
        float score=-.09981636+.07502449*prev.w+dot(hidden,V(.48621215,.18489065,.03400678));
        if(scale>.035 && last<.85 && cv<.95) tolerance+=.105*clamp((score-.48)*4.0,0.0,1.0);
    }
    F avg=updateMoments(value,prev,m,tolerance);
    // A dark pilot is not evidence of convergence with rare light or
    // lobe choices. Preserve the requested first sample batch in Studio.
    if((wfFlags()&512u)!=0u && sampleNo<=16u) avg.w=abs(avg.w);
    wfStore(wfBasePlanes()*size+i,avg);
    wfStore((wfBasePlanes()+1u)*size+i,m);
    return avg.w>0.0;
}
WF_SHARED uint wfCounts;
#if !defined(WF_DX) || WF_ROUTE==11 || WF_ROUTE==12
// Only the phase-0 direction study needs the 64-index scatter buffer.
WF_SHARED uint wfSecondary[(WF_ROUTE==11 || WF_ROUTE==12) ? 64 : 1];
#endif

float wfRand(inout uint s) {
    s=s*1664525u+1013904223u;
    uint x=s;
    x=(x^(x>>16u))*0x7feb352du;
    x=(x^(x>>15u))*0x846ca68bu;
    return float((x^(x>>16u))>>8u)*(1.0/16777216.0);
}
#if !defined(WF_DX) || WF_ROUTE==1 || WF_ROUTE==9 || WF_ROUTE==10
// Breadth-first prefixes of 1, 3 or 7 internal nodes.
#define WF_TOP_WORDS (WF_ROUTE==10 ? 42 : (WF_ROUTE==9 ? 18 : 6))
WF_SHARED F wfTop[WF_TOP_WORDS];
#endif
// Oriented great-circle edge of the clipped spherical polygon.
float wfProjectedEdge(V a,V b,V n) {
    V axis=cross(a,b);
    float r=length(axis);
    if(r<1e-18) return 0.0;
#ifdef WF_DX
    float angle=atan2(r,dot(a,b));
#else
    float angle=atan(r,dot(a,b));
#endif
    return dot(axis,n)*(angle/r);
}
float wfProjectedMass(V p,V u,V v,V n) {
    // Stream the clipped vertices, keeping the horizon edge and winding.
    V a=p+v,first=V(0,0,0),prev=first;
    float ha=dot(a,n),sum=0.0;
    bool seen=false;
#ifdef WF_DX
    [loop]
#endif
    for(int k=0;k<4;++k) {
        V b=k==0 ? p : (k==1 ? p+u : (k==2 ? p+u+v : p+v));
        float hb=dot(b,n);
        if((ha<0.0 && hb>0.0) || (ha>0.0 && hb<0.0)) {
            V cut=a+(b-a)*(ha/(ha-hb));
            if(seen) sum+=wfProjectedEdge(prev,cut,n);
            else first=cut;
            seen=true;
            prev=cut;
        }
        if(hb>=0.0) {
            if(seen) sum+=wfProjectedEdge(prev,b,n);
            else first=b;
            seen=true;
            prev=b;
        }
        a=b;
        ha=hb;
    }
    return .5*abs(sum+wfProjectedEdge(prev,first,n));
}
// Density relative to uniform area, not the continuous cosine law.
// Use the actual branch probabilities even for tiny, partially clipped cells.
float wfProjectedQuad(V center,V u,V v,V n,inout float x,inout float y) {
    float area=length(cross(u,v));
    if(!(area>1e-8 && dot(cross(u,v),-center)>1e-6*area)) return 1.0;
    // Do not spend five polygon integrals on lights with small angular extent.
    if(max(dot(u,u),dot(v,v))<.25*dot(center,center)) return 1.0;
    V p=center-.5*(u+v);
    float mass=wfProjectedMass(p,u,v,n);
    if(!(mass>1e-5 && mass<3.142)) return 1.0;
    float density=1.0,loX=0.0,loY=0.0;
    bool alongU=dot(u,u)>dot(v,v);
    // A 4:1 or thinner rectangle gets two cuts along its long axis only.
    bool strip=WF_ROUTE!=17 && max(dot(u,u),dot(v,v))>=16.0*min(dot(u,u),dot(v,v));
#ifdef WF_DX
    [loop]
#endif
    for(int k=0;k<(strip ? 2 : 4);++k) {
        bool horizontal=strip ? alongU : (k&1)==0;
        if(horizontal) u*=.5;
        else v*=.5;
        float left=wfProjectedMass(p,u,v,n);
        float q=mass>1e-6 ? clamp(left/mass,.025,.975) : .5;
        float r=horizontal ? x : y;
        bool high=r>=q;
        float prob=high ? 1.0-q : q;
        density*=2.0*prob;
        r=clamp((r-(high ? q : 0.0))/prob,0.0,.99999994);
        if(horizontal) x=r;
        else y=r;
        if(high) {
            p+=horizontal ? u : v;
            float span=(strip ? k==0 : k<2) ? .5 : .25;
            if(horizontal) loX+=span;
            else loY+=span;
        }
        mass=high ? max(0.0,mass-left) : left;
    }
    x=min(.99999994,loX+(strip ? (alongU ? .25 : 1.0) : .25)*x);
    y=min(.99999994,loY+(strip ? (alongU ? 1.0 : .25) : .25)*y);
    return density;
}
// In coordinates divided by plane distance the area element subtends
// dx dy / (1+x*x+y*y)^(3/2). Integrate first in y, then in x. A zero
// return selects the original uniform-area estimator before either draw.
float wfSolidRect(V center,V edgeU,V edgeV,inout float u,inout float v) {
    float uu=dot(edgeU,edgeU),ww=dot(edgeV,edgeV);
    if(max(uu,ww)<.25*dot(center,center) || min(uu,ww)<1e-12) return 0.0;
    float width=sqrt(uu),height=sqrt(ww);
    V ex=edgeU/width,ey=edgeV/height;
    float z=-dot(cross(ex,ey),center);
    if(z<=.01*max(width,height) || abs(dot(ex,ey))>1e-6) return 0.0;
    float cx=dot(center,ex),cy=dot(center,ey);
    float x0=cx-.5*width,x1=cx+.5*width,y0=cy-.5*height,y1=cy+.5*height;
    float zz=z*z;
    float a=y0/sqrt(zz+y0*y0),b=y1/sqrt(zz+y1*y1);
    float t0=x0/sqrt(zz+x0*x0),t1=x1/sqrt(zz+x1*x1);
    float lo=asin(b*t0)-asin(a*t0),hi=asin(b*t1)-asin(a*t1);
    float omega=hi-lo;
    if(!(omega>.03)) return 0.0;
    // Invert phi = asin(b*t)-asin(a*t) for t=x/hypot(x,z).
    float phi=lo+u*omega;
    float s=sin(phi),d=b-a*cos(phi);
    float t=s/sqrt(max(1e-20,d*d+a*a*s*s));
    float x=z*t/sqrt(max(1e-8,1.0-t*t));
    float k=zz+x*x;
    float h0=y0/sqrt(k+y0*y0),h1=y1/sqrt(k+y1*y1);
    float h=h0+v*(h1-h0);
    float y=h*sqrt(k/max(1e-8,1.0-h*h));
    u=sfClamp((x-x0)/width);
    v=sfClamp((y-y0)/height);
    return omega;
}
float wfTreeScore(uint j,uint rootIndex,V p,V n,out float child) {
    F c,face;
    float radius2;
#if !defined(WF_DX) || WF_ROUTE==1 || WF_ROUTE==9 || WF_ROUTE==10
    if((WF_ROUTE==1 || WF_ROUTE==9 || WF_ROUTE==10) && j-rootIndex<uint(WF_TOP_WORDS)) {
        uint offset=j-rootIndex;
        c=wfTop[offset]; face=wfTop[offset+1u]; radius2=wfTop[offset+2u].x;
    } else
#endif
    {
        c=wfLoad(j); face=wfLoad(j+1u); radius2=wfLoad(j+2u).x;
    }
    child=face.w;
    V delta=c.xyz-p;
    float d2=max(dot(delta,delta),1e-8);
    V wi=delta/sqrt(d2);
    float projected=dot(face.xyz,face.xyz)>0.0 ? max(.04,dot(face.xyz,-wi)) : 1.0;
    float incidence=max(face.w<0.0 ? .05 : .35,dot(n,wi));
    return c.w*projected*incidence/(d2+radius2);
}
#ifdef WF_GLASS_BVH
uint wfLowBit(uint mask) {
#ifdef WF_DX
    return uint(firstbitlow(mask));
#else
    return uint(findLSB(mask));
#endif
}
// Up to 32 lamps: one bit per internal node, then one per candidate.
// Keep evaluation in lamp order, including overlapping lights.
uint wfLampMask(uint root,V p,V dir,uint count) {
    uint pending=1u, result=0u;
    while(pending!=0u) {
        uint node=wfLowBit(pending);
        pending&=pending-1u;
        for(uint side=0u;side<2u;++side) {
            uint addr=root+6u*node+3u*side;
            V delta=wfLoad(addr).xyz-p;
            float bound=wfLoad(addr+2u).y;
            float t=max(0.0,dot(delta,dir));
            V perp=delta-dir*t;
            // Fail open with old buffers and near tangencies.
            if(bound>0.0 && dot(perp,perp)>bound+1e-5*(1.0+dot(delta,delta))) continue;
            int link=int(wfLoad(addr+1u).w);
            if(link<0) result|=1u<<uint(-link-1);
            else if(link>0 && uint(link)<count) pending|=1u<<uint(link-1);
        }
    }
    return result;
}
#endif
#ifdef WF_CORRELATED_OPAQUE
// Fits from ggx_directional.py over the Studio alpha interval [.025,1].
float wfSmithLoss(float a,float v) {
    float x=v/(a+v);
    float p=.18093504+x*(.62809668+x*(-.36765377+x*(-2.25282702+1.84855693*x)));
    float q=-.04460033+x*(-3.61981609+x*(9.93265022-6.92973570*x));
    float r=5.09857738+x*(-6.70264012+2.80348253*x);
    return clamp(x*(p+a*(q+a*(r+a*(-2.18159290+2.26853648*x)))),0.0,.70);
}
#ifdef WF_DIRECTIONAL_ALBEDO
float wfSmithAttenuation(float a,float v,float f0) {
    float lost=wfSmithLoss(a,v);
    float num=.8917665+v*(-2.7629966+v*(2.8613654-.9748153*v))
        +a*(-.4929835+v*(.9454139-.5818575*v)+a*(.4375157-.1490439*v-.2156453*a));
    float den=1.0+v*(-1.1423359+v*(9.9745548+4.2430091*v))
        +a*(10.5593146+v*(-14.7001292-54.1598446*v)+a*(9.714475+69.8640886*v-7.8269612*a));
    float edge=clamp(num/max(den,1e-5),0.0,1.0-lost);
    return clamp((f0*(1.0-lost)+(1.0-f0)*edge)/(1.0-lost*(f0+(1.0-f0)/21.0)),.001,1.0);
}
#endif
// With visible-normal sampling, G2/G1(view) = 2*N.L / denominator.
float wfSmithDenominator(float a,float v,float l) {
    float a2=a*a;
    float sv=sqrt(a2+(1.0-a2)*v*v);
    float sl=sqrt(a2+(1.0-a2)*l*l);
    return max(1e-12,2.0*(l*sv+v*sl)/(v+sv));
}
#endif
V wfMetal(V f0,V view,V lightDir,float alpha,V n) {
    float x=1.0-sqrt(sfClamp(.5+.5*dot(view,lightDir)));
    V white=V(1,1,1);
    V fresnel=f0+(white-f0)*(x*x*x*x*x);
    // Approximate repeated microfacet reflections by a geometric series.
    float a=alpha;
#ifdef WF_CORRELATED_OPAQUE
    float loss=wfSmithLoss(a,sfClamp(dot(n,view)));
#else
    // Directional escape fit to separable Smith GGX (ggx_escape.py).
    float t=a/max(1e-6,a+sfClamp(dot(n,view)));
    // At alpha=1, E=2*(1-ln 2)/(1+N.V) exactly.
    float loss=a-.61370564*t+(1.0-a)*(
        a*(-1.69171831+a*(1.54320451-.24112296*a))+
        t*(1.11897693+a*(2.22616831-1.28336612*a)
           +t*(-.61022515-.77486266*a+.15568469*t)));
#endif
    V mean=f0+(white-f0)/21.0;
    return fresnel/(white-mean*clamp(loss,0.0,.70));
}
V wfCosine(V n,float a,float b) {
    V u=normalize(cross(n,abs(n.z)<0.99 ? V(0,0,1) : V(0,1,0)));
    float phi=6.28318530718*b;
    return sqrt(a)*(cos(phi)*u+sin(phi)*cross(n,u))+sqrt(1.0-a)*n;
}
#ifdef WF_RECEIVER_GUIDE
#include "path_receiver.inc"
#endif
// Recover the same proposal at the next surface without storing ray IDs.
// History is per pixel, per cluster and valid only within this camera batch.
#ifdef WF_EMISSION_PAIR
float wfGroupPower(uint base,uint id,uint word) {
    uint j=base+10u+12u*id;
    uint s=(word>>(2u*id))&3u;
    float v=s==0u ? .5 : s==1u ? .2 : s==2u ? .05 : 1.0;
    return wfLoad(j+8u).w*wfLoad(j+9u).w*v;
}
#endif
uint wfContributionSlot(uint base,uint count,uint key,uint historySlot,out uint shift) {
    shift=0u;
#ifndef WF_ALBEDO_GUIDE
    if(count>=5u && (studioWord()&1048576u)!=0u) {
        float mode=wfLoad(base+6u).w;
        if(mode!=-1703.0 && mode!=-1704.0) return 0u;
        float groups=wfLoad(base+7u).w;
        if(groups>=1.0 && groups<=float(min(8u,(count-2u)/3u))) {
            float u=wfRand(key)*groups;
            uint groupId=min(uint(groups)-1u,uint(u));
            if(mode==-1704.0) {
                uint entry=bits(wfLoad(base+19u+12u*groupId).w);
                uint alt=(entry>>9u)&7u;
                if((u-float(groupId))*511.0>=float(entry&511u) && alt<uint(groups)) groupId=alt;
            }
#ifdef WF_EMISSION_PAIR
            // Reserve draw two for the conditional cone/cosine mixture.
            // Replay draws three and four before updating this pixel's history.
            if(groups>1.0 && mode==-1703.0) {
                wfRand(key);
                uint alt=(groupId+1u+min(uint(groups)-2u,uint(wfRand(key)*(groups-1.0))))%uint(groups);
#ifdef WF_EMISSION_NO_HISTORY
                uint word=0u;
#else
                uint word=uint(wfLoad(historySlot).w);
#endif
                float x=wfGroupPower(base,groupId,word), y=wfGroupPower(base,alt,word);
                if(wfRand(key)*(x+y)<y) groupId=alt;
            }
#endif
            shift=2u*groupId;
            return base+10u+12u*groupId;
        }
    }
#endif
    return 0u;
}
void wfEmissionFeedback(uint base,uint size,uint i,uint sampleNo,V dir,float distanceHit,V glow) {
#ifdef WF_RECEIVER_GUIDE
    if((studioWord()&1048576u)!=0u && wfLoad(base).x>=5.0 && wfLoad(base+6u).w==-1705.0) {
        wfReceiverVote(base,size,i,dir,distanceHit,glow);
        return;
    }
#endif
    uint shift;
    uint j=wfContributionSlot(base,uint(wfLoad(base).x),
        wfSeed(i)^sampleNo*0xa8f13c91u^0xc32a74e1u,wfHistory(size,i),shift);
    if(j==0u) return;
    V delta=V(wfLoad(j).w,wfLoad(j+1u).w,wfLoad(j+4u).w)-wfLoad(wfRaySlot(size,i,0u)).xyz;
    float along=dot(delta,dir), r=1.5*wfLoad(j+5u).w;
    if(along<=r || dot(delta,delta)-along*along>r*r) return;
    // A nearer surface is evidence of obstruction. An emissive hit within
    // the proxy is evidence of visibility. Ambiguous misses do not vote.
    bool blocked=distanceHit<along-r;
    bool success=abs(distanceHit-along)<=r && max(glow.x,max(glow.y,glow.z))>0.0;
    if(!blocked && !success) return;
    uint address=wfHistory(size,i);
    F history=wfLoad(address);
    uint word=uint(history.w);
    uint state=(word>>shift)&3u;
    state=success ? 3u : min(2u,state==3u ? 1u : state+1u);
    history.w=float((word&~(3u<<shift))|(state<<shift));
    wfStore(address,history);
}
#ifdef WF_MESH_NEE
uint wfPickTriangle(uint base,uint count,inout uint key) {
    uint first=base+1024u-3u*count;
    float target=wfRand(key)*wfLoad(base+1023u).w;
    uint lo=0u,hi=count-1u;
    while(lo<hi) {
        uint mid=(lo+hi)>>1u;
        if(wfLoad(first+3u*mid+2u).w<=target) lo=mid+1u;
        else hi=mid;
    }
    return first+3u*lo;
}
// Condition both estimates on the same sampled triangle. The CDF
// selects a complete estimator, so it cancels from the MIS partition.
float wfMeshDensity(uint j,V p,V dir) {
    V u=wfLoad(j+1u).xyz,v=wfLoad(j+2u).xyz;
    V h=cross(dir,v);
    float det=dot(u,h);
    if(det==0.0) return 0.0;
    V r=p-wfLoad(j).xyz;
    float x=dot(r,h)/det;
    if(x<0.0 || x>1.0) return 0.0;
    V s=cross(r,u);
    float y=dot(dir,s)/det;
    float t=dot(v,s)/det;
    return t>0.0 && y>=0.0 && x+y<=1.0 ? 2.0*t*t/abs(det) : 0.0;
}
V wfMeshDraw(uint j,V p,float a,float b) {
    return wfLoad(j).xyz-p+sqrt(a)*((1.0-b)*wfLoad(j+1u).xyz+b*wfLoad(j+2u).xyz);
}
#endif
// Conditional mixture: choose a textured-emission cluster first, then
// evaluate both densities for that cluster. The sample still traverses
// the scene normally. No extra unoccluded radiance is added.
void wfEmissionGuide(uint base,uint count,uint key,V p,V n,float a,float b,uint historySlot,V albedo,bool primary,bool densityOnly,
                     inout V dir,inout V throughput,inout float pdf) {
    if(count<4u) return;
    // A thin, axis-aligned window bound is a proposal only. Rays still
    // test the actual geometry. Use the same solid-angle mixture on both
    // branches, including cosine samples whose direction crosses the box.
    if(count>=6u && wfLoad(base+10u).w==-1831.0) {
        float sky=count>=7u ? wfLoad(base+27u).w : 0.0;
        bool maskedPortal=sky<=-1048576.0 && sky>-2097152.0;
#ifdef WF_PRIMARY_PORTAL
        // Spend the portal proposal only at the first diffuse camera hit.
        // Later segments retain full hemisphere support via cosine sampling.
        if(!primary) return;
#else
        if(!primary && !maskedPortal) return;
#endif
        V center=V(wfLoad(base+11u).w,wfLoad(base+14u).w,wfLoad(base+15u).w)-p;
        V halfSize=V(wfLoad(base+18u).w,wfLoad(base+19u).w,wfLoad(base+22u).w);
        V mask=V(halfSize.x==0.0 ? 1.0 : 0.0,halfSize.y==0.0 ? 1.0 : 0.0,halfSize.z==0.0 ? 1.0 : 0.0);
        float z=dot(center,mask);
        // Restrict the proposal, never the actual emitter or visibility.
        V span=V(1,1,1)-mask;
        float radius=2.0*abs(z);
        V lateral=center*span;
        V lo=max(lateral-halfSize,-radius*span);
        V hi=min(lateral+halfSize,radius*span);
        if(hi.x<lo.x || hi.y<lo.y || hi.z<lo.z) return;
        center=mask*z+.5*(lo+hi);
        halfSize=.5*(hi-lo);
        float area=4.0*dot(halfSize,halfSize.yzx);
        if(abs(z)<1e-4 || area<=0.0 || dot(n,center)+dot(abs(n),halfSize)<=0.0) return;
        // Projected-area proxy only controls the mixture weight. Evaluate
        // the exact proposal PDF below even when the center is below horizon.
        float d2=dot(center,center);
        float front=max(0.0,dot(n,center)+.25*dot(abs(n),halfSize));
        float q=min(.25,area*abs(z)*front/(3.14159265*d2*d2));
        if(!(q>(maskedPortal ? .03125 : .005))) return;
        // Orient the sampling rectangle towards the receiver. Its angular
        // density must also be evaluated on the cosine branch for MIS.
        // Split the clipped u interval at zero tangent slope. Normalize the
        // two constant radiances by their actual widths, including empty bins.
        // Rectified portal: condition a piecewise constant angular map
        // on the visible rectangle, then sample its marginal and conditional.
        if(maskedPortal) {
#ifdef WF_PRIMARY_PORTAL
            q*=2.0; // at least half the probability remains on cosine
#endif
            // Spend secondary guide work only on large projected openings.
            if(!primary && q<.125) return;
            if(!primary) q=.125;
            uint code=uint(-sky);
            float w00=float(code&31u),w10=float((code>>5u)&31u);
            float w01=float((code>>10u)&31u),w11=float((code>>15u)&31u);
            V portalAxis=mask.yzx,portalTangent=mask.zxy;
            float iz=1.0/abs(z);
            // Rectify slope t with t/sqrt(1+t^2). The inverse and
            // solid-angle Jacobian below use the same change of variables.
            F slope=F(dot(lo,portalAxis),dot(hi,portalAxis),dot(lo,portalTangent),dot(hi,portalTangent))*iz;
            F rect=slope/sqrt(1.0+slope*slope);
            float x0=rect.x,x1=rect.y;
            float y0=rect.z,y1=rect.w;
            float xn=clamp(0.0,x0,x1),yn=clamp(0.0,y0,y1);
            float left=w00*(yn-y0)+w01*(y1-yn);
            float right=w10*(yn-y0)+w11*(y1-yn);
            float first=left*(xn-x0);
            float total=first+right*(x1-xn);
            if(!(total>1e-8) || min(left,right)<=0.0) return;
            if(!densityOnly && wfRand(key)<q) {
                float r=a*total;
                bool neg=r<first;
                float x=neg ? x0+r/left : xn+(r-first)/right;
                float below=neg ? w00 : w10,above=neg ? w01 : w11;
                float t=b*(neg ? left : right),bottom=below*(yn-y0);
                float y=t<bottom ? y0+t/below : yn+(t-bottom)/above;
                dir=normalize(mask*sign(z)+portalAxis*(x/sqrt(1.0-x*x))+portalTangent*(y/sqrt(1.0-y*y)));
            }
            float dn=dot(dir,mask),c=max(0.0,dot(n,dir))*.318309886;
            float density=0.0;
            if(z*dn>0.0) {
                float x=dot(dir,portalAxis)/abs(dn),y=dot(dir,portalTangent)/abs(dn);
                if(x>=dot(lo,portalAxis)*iz && x<=dot(hi,portalAxis)*iz && y>=dot(lo,portalTangent)*iz && y<=dot(hi,portalTangent)*iz) {
                    float cell=x<0.0 ? (y<0.0 ? w00 : w01) : (y<0.0 ? w10 : w11);
                    float jac=abs(dn)*sqrt((1.0+x*x)*(1.0+y*y));
                    density=cell/(total*jac*jac*jac);
                }
            }
            pdf=(1.0-q)*c+q*density;
            throughput*=c/max(pdf,1e-12);
            return;
        }
        sky=sky>=.125 && sky<=.875 ? sky : .5;
        float cut=clamp(-dot(lo,mask.yzx)/dot(hi-lo,mask.yzx),0.0,1.0);
        float normSky=cut*(1.0-sky)+(1.0-cut)*sky;
        V portalU=2.0*halfSize*mask.yzx;
        V portalV=2.0*halfSize*mask.zxy*(z>0.0 ? 1.0 : -1.0);
        // Mix the angular proposal with a radiance-weighted aperture.
        // Both PDFs apply to every direction, including cosine samples.
        float ua=a, ub=b;
        float omega=wfSolidRect(center,portalU,portalV,ua,ub);
        float skyMix=omega>0.0 ? abs(sky-.5) : 1.0;
        if(skyMix>=1.0 || (skyMix>0.0 && wfRand(key)<skyMix)) {
            float sampleU=a*normSky;
            float leftMass=cut*(1.0-sky);
            float warp=sampleU<leftMass ? sampleU/(1.0-sky) : cut+(sampleU-leftMass)/sky;
            a=warp;
        } else {
            a=ua;
            b=ub;
        }
        if(wfRand(key)<q)
            dir=normalize(center+(a-.5)*portalU+(b-.5)*portalV);
        float cosine=max(0.0,dot(n,dir));
        float den=dot(dir,mask);
        float extra=0.0;
        if(z*den>0.0) {
            float t=z/den;
            V diff=abs(dir*t-center)-halfSize;
            if(dot(max(diff,V(0,0,0)),V(1,1,1)-mask)==0.0)
                extra=(omega>0.0 ? (1.0-skyMix)/omega : 0.0)+skyMix*t*t/(area*abs(den))*((dot(dir,mask.yzx)<0.0 ? 1.0-sky : sky)/normSky);
        }
        pdf=(1.0-q)*cosine*.318309886+q*extra;
        throughput*=cosine*.318309886/max(pdf,1e-12);
        return;
    }
    float mode=wfLoad(base+6u).w;
    bool contribution=mode==-1703.0 || mode==-1704.0;
    if(mode!=-1701.0 && mode!=-1702.0 && !contribution) return;
    float groups=wfLoad(base+7u).w;
    if(groups<1.0 || groups>float((count-2u)/2u)) return;
    uint shift=0u;
    uint j;
    if(contribution) {
        if(historySlot==0u) return;
        j=wfContributionSlot(base,count,key,historySlot,shift);
        if(j==0u) return;
        wfRand(key);
    } else j=base+10u+8u*min(uint(groups)-1u,uint(wfRand(key)*groups));
    V delta=V(wfLoad(j).w,wfLoad(j+1u).w,wfLoad(j+4u).w)-p;
    float r=wfLoad(j+5u).w, d2=dot(delta,delta);
    if(r<=0.0 || d2<=r*r) return;
    bool localGuide=mode==-1702.0;
    // Reject distant clusters before normalizing the direction.
    if(localGuide && d2>1024.0*r*r) return;
    V axis=delta/sqrt(d2);
    float facing=dot(axis,n);
    if(facing<.1) return;
    float sin2=min(.99,2.25*r*r/d2);
    float width=sin2/(1.0+sqrt(1.0-sin2));
    if(width<1e-5) return;
    // Cosine mass of a cone wholly above the tangent plane. For a
    // clipped cone use this only as a heuristic, never as its density.
    float q=localGuide ? min(.0625, .5*facing*sin2) : .125*facing;
    if(contribution) {
        // Estimated Lambertian return. The area proxy only sets the mixture
        // probability; actual visibility and throughput come from tracing.
        float area=wfLoad(j+9u).w;
        if(mode==-1704.0) area=floats(bits(area)&0xfffff000u);
        float mass=min(sin2,area/(3.14159265*d2));
        float score=signalY(albedo)*facing*wfLoad(j+8u).w*mass;
        if(score<1e-5) return;
#ifdef WF_EMISSION_NO_HISTORY
        uint state=0u;
#else
        uint state=(uint(wfLoad(historySlot).w)>>shift)&3u;
#endif
        float visibility=state==0u ? .5 : state==1u ? .2 : state==2u ? .05 : 1.0;
        score*=visibility;
        q=.125*score/(score+.005);
    }
    if(wfRand(key)<q) {
        float t=a*width;
        dir=wfCosine(axis,t*(2.0-t),b);
    }
    float cosine=max(0.0,dot(n,dir));
    float density=(1.0-q)*cosine;
    if(dot(axis,dir)>=1.0-width) density+=q/(2.0*width);
    throughput*=cosine/max(density,1e-12);
    pdf=density/3.14159265;
}
// Isotropic GGX visible-normal sampling (spherical cap). Return the
// reflection density in solid angle for both sides of the MIS pair.
// Tokuyoshi & Eto, isotropic upper-hemisphere case. The stretched
// cap area ratio is also the inverse density change for valid directions.
float wfCapK(float nv,float alpha) {
    if((studioWord()&8388608u)==0u || nv<=0.0 || alpha>1.0 || alpha<=0.0)
        return 1.0;
    float s=sqrt(max(0.0,1.0-nv*nv));
    float a2=alpha*alpha;
    return min(1.0,(1.0-a2)*(1.0+s)/(1.0+s+a2*(1.0-s))+1e-6);
}
V wfGloss(V n,V v,float alpha,float a,float b,out float areaRatio) {
    V t=normalize(cross(n,abs(n.z)<.99 ? V(0,0,1) : V(0,1,0)));
    V stretched=normalize(v*alpha+n*((1.0-alpha)*dot(n,v)));
    float k=wfCapK(dot(n,v),alpha), c=dot(n,stretched);
    areaRatio=k==1.0 ? 1.0 : (1.0+k*c)/(1.0+c);
    float z=1.0-a*(1.0+k*c);
    float phi=6.28318530718*b;
    V h=stretched+n*z+(t*cos(phi)+cross(n,t)*sin(phi))*sqrt(max(0.0,1.0-z*z));
    h=h*alpha+n*((1.0-alpha)*dot(n,h));
    return dot(h,h)>1e-20 ? reflect(-v,normalize(h)) : -n;
}
// Isotropic Beckmann, sampled in projected normal measure. The
// Smith rational fit is evaluated as G1(c)/c, including grazing rays.
float wfBeckmannMask(float c,float alpha) {
    float s=alpha*sqrt(max(0.0,1.0-c*c));
    if(c>=1.6*s) return 1.0/max(c,1e-8);
    return (3.535*s+2.181*c)/max(1e-20,s*s+2.276*c*s+2.577*c*c);
}
float wfBeckmannD(V n,V h,float alpha) {
    float c=dot(n,h);
    if(c<=0.0) return 0.0;
    V tangent=h-c*n;
    float a2=alpha*alpha;
    return exp(-dot(tangent,tangent)/(a2*c*c))/(3.14159265*a2*c*c*c*c);
}
float wfPdf(V n,V v,V l,uint finish,float rough) {
    float nl=sfClamp(dot(n,l));
    if(finish==4u) return abs(dot(n,l))*(dot(n,l)<0.0 ? .3 : .7)/3.14159265;
    if(finish==6u) {
        if(nl<=0.0 || dot(v+l,v+l)<1e-16) return 0.0;
        V h=normalize(v+l);
        return wfBeckmannD(n,h,rough)*sfClamp(dot(n,h))/max(1e-8,4.0*dot(v,h));
    }
    if(finish!=3u) return nl/3.14159265;
    if(nl<=0.0) return 0.0;
    float nv=sfClamp(dot(n,v)), a2=rough*rough;
    float h2=sfSquare(nv+nl)/max(1e-16,dot(v+l,v+l));
    float q=1.0-(1.0-a2)*sfClamp(h2);
    return a2/(6.28318530718*q*q*(nv+sqrt(a2+(1.0-a2)*nv*nv)));
}
// Sample the upper varnish interface in the grain frame. Invalid
// reflections carry zero weight (no rejection / PDF renormalization).
float wfCoatAlpha(V c,float rough) {
    return clamp(rough+0.18*(0.45-sfClamp(1.9*c.y+0.5*c.x)),0.125,0.55);
}
V wfCoatSample(V n,V t,V v,float alpha,float a,float b) {
    float r=sqrt(a/max(1e-8,1.0-a));
    float phi=6.28318530718*b;
    V h=normalize(n+r*alpha*(0.62*cos(phi)*t+1.18*sin(phi)*cross(n,t)));
    return reflect(-v,h);
}
// Generated by neural_probes.py guide(). Keep both proposals in support.
float wfGuide(V n,V v,V c,float rough,uint finish) {
    if(finish!=1u || (wfFlags()&128u)==0u) return 0.25;
    V x=V(sfClamp(dot(n,v)),sfClamp(dot(c,V(.2126,.7152,.0722))),wfCoatAlpha(c,rough));
    float q=-0.145992298;
    q+=0.034389991*max(0.0,dot(x,V(-0.989121350,1.192166104,0.754769644))+(-0.357970804));
    q-=1.117716128*max(0.0,dot(x,V(-0.367786651,-0.671089675,-0.145977893))+(0.225305496));
    q+=0.102929728*max(0.0,dot(x,V(1.287925261,1.000269420,1.281902227))+(-2.363744755));
    q-=1.255312800*max(0.0,dot(x,V(0.193974419,0.136321124,1.074030622))+(-1.261914610));
    q+=0.350340194*max(0.0,dot(x,V(0.920230900,1.532033080,0.392620845))+(-1.819027424));
    q+=0.574656894*max(0.0,dot(x,V(0.577103791,-0.659969414,0.005114313))+(-0.154800495));
    q+=1.124729425*max(0.0,dot(x,V(-0.636463646,-0.311794856,-0.361766872))+(0.991945231));
    q-=0.046757870*max(0.0,dot(x,V(0.541952220,0.337769127,-1.230232195))+(-0.033541348));
    q+=0.263791763*max(0.0,dot(x,V(-0.316595451,-2.207471098,1.226229293))+(0.271613667));
    q-=0.125536747*max(0.0,dot(x,V(-0.322389116,0.827921442,-2.172043887))+(0.284682294));
    q-=0.225179614*max(0.0,dot(x,V(0.097167319,1.541630395,-0.370147346))+(-1.102311773));
    q+=0.419771155*max(0.0,dot(x,V(-1.525930407,1.126806793,0.164380070))+(-0.302284138));
    return clamp(q,.08,.75);
}
float wfMixturePdf(V n,V t,V v,V l,V c,uint finish,float rough,float guide) {
    if(finish==3u && (studioWord()&8388608u)!=0u) {
        float nv=sfClamp(dot(n,v));
        float len=sqrt(rough*rough+(1.0-rough*rough)*nv*nv);
        return wfPdf(n,v,l,finish,rough)*(len+nv)/max(1e-12,len+wfCapK(nv,rough)*nv);
    }
    if(finish!=1u || (wfFlags()&8u)==0u) return wfPdf(n,v,l,finish,rough);
    float nl=dot(n,l);
    if(nl<=0.0 || dot(v+l,v+l)<1e-16) return 0.0;
    V h=normalize(v+l);
    float alpha=wfCoatAlpha(c,rough);
    float ax=0.62*alpha, ay=1.18*alpha;
    float nh=sfClamp(dot(h,n));
    float q=sfSquare(dot(h,t)/ax)+sfSquare(dot(h,cross(n,t))/ay)+nh*nh;
    float p=nh/(4.0*3.14159265*ax*ay*q*q*max(1e-8,dot(v,h)));
    return (1.0-guide)*nl/3.14159265+guide*p;
}
// studio_tubes emits right triangles on a square enclosing each finite
// cylinder. Re-query up to the best analytic entry to preserve hit order.
bool wfTubeTrace(V o,V d,float limit,out F hit,out F attr,out uint bin) {
    float low=1e-6;
    hit=F(0,0,0,limit); attr=F(0,0,0,0); bin=0u;
    bool found=false;
    for(uint j=0u;j<32u && low<hit.w;++j) {
        F h,a; uint k;
        if(!wfProxyHit(o,d,low,hit.w,h,a,k)) break;
#ifdef WF_DX
        bool hair=materials[bits(a.z)].texturePad.x==132u && bits(a.w)!=0xffffffffu;
#else
        bool hair=materials[bits(a.z)].finishData.x==4u;
#endif
        if(!hair) {
            if(h.w<hit.w) {hit=h; attr=a; bin=k; found=true;}
            break;
        }
#ifdef WF_DX
        Quad face=quads[bits(a.w)];
        V base=face.p, u=face.u, v=face.v;
#else
        TriangleData face=triangles[bits(a.w)];
        V base=face.a.xyz, u=face.b.xyz-base, v=face.c.xyz-base;
#endif
        low=h.w+max(1e-6,2e-7*h.w);
        V outward=normalize(cross(u,v));
        if(dot(outward,d)>=0.0) continue;
        float radius=.5*length(u), len=length(v);
        if(len<1e-7 || radius<1e-7) continue;
        V axis=v/len;
        // Solve near the box entry to avoid subtracting camera-scale squares.
        V q=(o+h.w*d)-(base+.5*u-radius*outward);
        V dir=d-axis*dot(d,axis), radial=q-axis*dot(q,axis);
        float A=dot(dir,dir), B=dot(dir,radial);
        float det=B*B-A*(dot(radial,radial)-radius*radius);
        if(A<1e-9 || det<=0.0) continue;
        float dt=(-B-sqrt(det))/A;
        float axial=dot(q+dt*d,axis);
        if(axial<0.0 || axial>len || dt< -2e-6 || h.w+dt>=hit.w || h.w+dt<=1e-6) continue;
        hit=F(normalize(radial+dt*dir),h.w+dt);
        attr=a; bin=k; found=true;
    }
    return found;
}
// Native AABB records encode center, perpendicular radius and segment.
float wfFiberRoot(V o,V d,V base,V u,V v,float limit,float storedRadius2,V storedAxis,float storedLength) {
    float len=(WF_ROUTE==30 || WF_ROUTE==34) ? storedLength : length(v);
    if(len<1e-7) return -1.0;
    V axis=(WF_ROUTE==30 || WF_ROUTE==34) ? storedAxis : v/len;
    float nearT=dot(base-o,d)/dot(d,d);
    V q=(o+nearT*d)-base;
    if(WF_ROUTE>=40 && WF_ROUTE<=42) {
        // Test only the separating axis perpendicular to ray and fiber.
        // A square of half-width r has support <= sqrt(2)*r in that plane.
        // Inflate to tolerate roundoff, and let near-parallel rays through.
        V sep=cross(d,axis);
        float gap=dot(q,sep),norm2=dot(sep,sep);
        float r2=dot(u,u);
        if(norm2>1e-8 && gap*gap>(2.01*r2+1e-10*(1.0+dot(q,q)+len*len))*norm2) return -2.0;
    }
    if(WF_ROUTE>=37 && WF_ROUTE<=39) {
        // Separating axes of the infinite ray line and the oriented prism
        // enclosing the strand. Missing the line also excludes its segment.
        V x=normalize(cross(axis,abs(axis.z)<.8 ? V(0,0,1) : V(0,1,0)));
        V y=cross(axis,x);
        V m=cross(q-.5*len*axis,d);
        V delta=abs(V(dot(m,x),dot(m,y),dot(m,axis)));
        V speed=abs(V(dot(d,x),dot(d,y),dot(d,axis)));
        float pad=2e-6+2e-6*(len+length(q));
        float r=length(u)+pad,z=.5*len+pad;
        // The projected speed can vanish on parallel rays. Bound the
        // cancellation in dot(cross(...),axis) separately from box inflation.
        float guard=pad*max(abs(d.x),max(abs(d.y),abs(d.z)));
        if(delta.x>r*speed.z+z*speed.y+guard || delta.y>r*speed.z+z*speed.x+guard ||
           delta.z>r*(speed.x+speed.y)+guard) return -2.0;
    }
    V dir=d-axis*dot(axis,d),radial=q-axis*dot(axis,q);
    float A=dot(dir,dir),B=dot(dir,radial);
    float disc=B*B-A*(dot(radial,radial)-(WF_HAIR!=0 ? storedRadius2 : dot(u,u)));
    if(A<1e-9 || disc<=0.0) return -1.0;
    float dt=(-B-sqrt(disc))/A;
    float z=dot(q+dt*d,axis), distanceT=nearT+dt;
    return z>=0.0 && z<=len && distanceT>1e-6 && distanceT<limit ? distanceT : -1.0;
}
// A single uniform threshold tests the running product for achromatic
// fibers. Preserve the exact RGB product when the shared LUT is absent.
float wfFiberThreshold(uint pixel,uint ordinal,uint bounce) {
    if((studioWord()&1117184u)!=1117184u) return -1.0;
    uint randomState=pixel^(ordinal*0x9e3779b9u)^(bounce*0x85ebca6bu)^0x4c7646b1u;
    return wfRand(randomState);
}
// Keep the first layer deterministic: test U*T against T^n, then
// return T for surviving nonempty segments. E[weight | n>=1] = T^n.
float wfFiberScale(float commonT) {
    return (studioWord()&256u)!=0u ? commonT : 1.0;
}
V wfFiberWeight(float threshold,float commonT,V product) {
    if(threshold<0.0 || commonT<=0.0 || product.x==1.0) return product;
    return V(1,1,1)*wfFiberScale(commonT);
}
// Q8.23 optical depth. Both operands <= 150 * 2^23, so addition cannot wrap.
// Saturating nonnegative integer sums commute for a fixed set of candidates.
U wfOpticalAdd(U tau,V t) {
    V depth=-log2(max(t,V(1e-37,1e-37,1e-37)));
    depth=V(t.x>0.0 ? depth.x : 150.0,t.y>0.0 ? depth.y : 150.0,t.z>0.0 ? depth.z : 150.0);
    return min(tau+U(round(depth*8388608.0),0u),U(1258291200u,1258291200u,1258291200u,0u));
}
V wfOpticalResult(U tau,float commonT) {
    if(commonT<=0.0) return exp2(V(tau.xyz)*(-1.0/8388608.0));
    // Preserve the original FP32 product for uniform media.
    float tr=1.0;
    for(uint j=0u;j<tau.w;++j) tr*=commonT;
    return V(tr,tr,tr);
}
bool wfNativeMasked(uint maskBits,V o,V d,float limit,bool shadow,float commonT,float threshold,out F h,out F a,out uint k) {
    U tau=U(0u,0u,0u,0u);
    uint visited[32];
    if((WF_ROUTE==49 || WF_ROUTE==50) && shadow)
        for(uint n=0u;n<32u;++n) visited[n]=0u;
    uint nearest=0xffffffffu, tie=0xffffffffu;
    if(threshold>=0.0) threshold*=wfFiberScale(commonT);
    k=0u; h=F(1,1,1,0); a=F(0,0,0,0);
#ifdef WF_DX
    RayDesc ray;
    ray.Origin=o; ray.Direction=d; ray.TMin=1e-6; ray.TMax=limit;
#ifdef WF_CLEAR_SHADOW
    // Blender Light Path override. Keep ordinary visibility rays opaque.
    RayQuery<RAY_FLAG_NONE> query;
    query.TraceRayInline(world,shadow ? (RAY_FLAG_FORCE_NON_OPAQUE|RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH)
                                      : RAY_FLAG_FORCE_OPAQUE,maskBits,ray);
#else
    RayQuery<RAY_FLAG_FORCE_OPAQUE> query;
    query.TraceRayInline(world,shadow ? RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH : RAY_FLAG_NONE,maskBits,ray);
#endif
    while(query.Proceed()) {
#ifdef WF_CLEAR_SHADOW
        if(query.CandidateType()==CANDIDATE_NON_OPAQUE_TRIANGLE) {
            uint slot=faceSlot(query.CandidateInstanceID(),query.CandidatePrimitiveIndex())/2u;
            Material blocker=materials[quads[slot].material];
            if(blocker.ior!=-6.0 && blocker.kind!=2u && !(blocker.kind==5u && blocker.ior<0.0 &&
               (blocker.ior<=-3.0 || query.CandidateTriangleFrontFace()))) query.CommitNonOpaqueTriangleHit();
            continue;
        }
#endif
        if(query.CandidateType()==CANDIDATE_PROCEDURAL_PRIMITIVE) {
            Quad f=quads[query.CandidateInstanceID()+query.CandidatePrimitiveIndex()];
            float depthT=wfFiberRoot(o,d,f.p,f.u,f.v,limit,f.uv0.x,f.n0,f.nU.x);
            // Pilot only: count a ray once per instance, including noncontiguous callbacks.
            if((WF_ROUTE==49 || WF_ROUTE==50) && shadow) {
                WF_DIM dims=wfDimensions();
                uint pixels=dims.x*dims.y;
#ifdef WF_DX
                uint instanceKey=query.CandidateInstanceIndex();
#else
                uint instanceKey=rayQueryGetIntersectionInstanceIdEXT(query,false);
#endif
                if(instanceKey<1024u && pixels>=8192u) {
                    uint wordIndex=instanceKey>>5u,bitMask=1u<<(instanceKey&31u);
                    bool firstVisit=(visited[wordIndex]&bitMask)==0u;
                    visited[wordIndex]|=bitMask;
#ifdef WF_DX
                    uint at=pixels+3u*instanceKey;
                    InterlockedAdd(counters[at],1u);
                    if(firstVisit) InterlockedAdd(counters[at+1u],1u);
                    if(depthT>0.0) InterlockedAdd(counters[at+2u],1u);
#else
                    uint at=wfHistory(pixels,instanceKey)+4u*pixels;
                    atomicAdd(state[at].x,1u);
                    if(firstVisit) atomicAdd(state[at].y,1u);
                    if(depthT>0.0) atomicAdd(state[at].z,1u);
#endif
                }
            }
            if((WF_ROUTE==39 || WF_ROUTE==42 || WF_ROUTE==44 || WF_ROUTE==45 || WF_ROUTE==46 || WF_ROUTE==48) && shadow) {
                a.x+=1.0;
                if(depthT==-2.0) a.y+=1.0;
                if(depthT>0.0) a.z+=1.0;
            }
            if(depthT>0.0) {
                if(shadow) {
                    if(WF_ROUTE==36) {
                        uint fid=query.CandidateInstanceID()+query.CandidatePrimitiveIndex();
                        a.x+=1.0;
                        k+=fid;
                    }
                    if(WF_ROUTE==20 || WF_ROUTE==25 || WF_ROUTE==26 || WF_ROUTE==29 || (WF_ROUTE>=31 && WF_ROUTE<=33) || (wfResearch()&16384u)!=0u) {
                        h.w=h.w==0.0 ? depthT : min(h.w,depthT);
                        a.w=max(a.w,depthT);
                    }
                    if(WF_ROUTE==35) {
                        if(commonT>0.0) ++tau.w;
                        else tau=wfOpticalAdd(tau,clamp(materials[f.material].lo.xyz,V(0,0,0),V(1,1,1))*.909);
                    } else if(commonT>0.0) {
                        h.xyz*=commonT;
                        if(h.x<=threshold) return true;
                    }
                    else h.xyz*=clamp(materials[f.material].lo.xyz,V(0,0,0),V(1,1,1))*.909;
                }
                else {
                    float bound=limit;
                    if(query.CommittedStatus()!=COMMITTED_NOTHING) bound=query.CommittedRayT();
                    // At equal FP32 distance prefer the original strand ordinal.
                    // Keep traversal's committed t but shade our canonical ID.
                    if(depthT<=bound) {
                        uint key=bits(f.uv0.y);
                        if(depthT<bound || key<tie) {
                            nearest=query.CandidateInstanceID()+query.CandidatePrimitiveIndex();
                            tie=key;
                        }
                        if(depthT<bound) query.CommitProceduralPrimitiveHit(depthT);
                    }
                }
            }
        }
    }
    if(query.CommittedStatus()==COMMITTED_NOTHING) {
        if(WF_ROUTE==35 && shadow) h.xyz=wfOpticalResult(tau,commonT);
        return false;
    }
    if(shadow) return true;
    bool strand=query.CommittedStatus()==COMMITTED_PROCEDURAL_PRIMITIVE_HIT;
    uint j=query.CommittedPrimitiveIndex(),inst=query.CommittedInstanceID();
    uint id=strand ? nearest : faceSlot(inst,j)/2u;
    Quad f=quads[id];
    float dist=query.CommittedRayT();
    V base=f.p,axis=f.v;
    uint mid=f.material;
    if(!strand) {
        float2 uv=query.CommittedTriangleBarycentrics();
        a.xy=f.uv0+uv.x*f.uvU+uv.y*f.uvV;
        h.xyz=normalize(f.n0+uv.x*f.nU+uv.y*f.nV);
        if(dot(h.xyz,cross(f.u,f.v))<0.0) h.xyz=-h.xyz;
    }
#ifdef WF_HOT_BIN
    k=wfHotBin(mid);
#else
    Material m=materials[mid];
    k=m.kind==4u ? ((m.texturePad.x&127u)==2u ? 2u : 1u) : m.kind==0u ? 0u : 3u;
#endif
#else
    rayQueryEXT query;
#ifdef WF_CLEAR_SHADOW
    uint flags=shadow ? (gl_RayFlagsNoOpaqueEXT|gl_RayFlagsTerminateOnFirstHitEXT) : gl_RayFlagsOpaqueEXT;
#else
    uint flags=gl_RayFlagsOpaqueEXT|(shadow?gl_RayFlagsTerminateOnFirstHitEXT:0u);
#endif
    rayQueryInitializeEXT(query,sceneAS,flags,maskBits,o,1e-6,d,limit);
    while(rayQueryProceedEXT(query)) {
#ifdef WF_CLEAR_SHADOW
        if(rayQueryGetIntersectionTypeEXT(query,false)==gl_RayQueryCandidateIntersectionTriangleEXT) {
            uint slot=rayQueryGetIntersectionInstanceCustomIndexEXT(query,false)+RT_PRIMITIVE(query,false);
            MaterialData blocker=sceneMaterial(triangles[slot].ids.y);
            if(blocker.diffuse.w!=-6.0 && blocker.kind!=4u && !(blocker.kind==2u && blocker.diffuse.w<0.0 &&
               (blocker.diffuse.w<=-3.0 || rayQueryGetIntersectionFrontFaceEXT(query,false)))) rayQueryConfirmIntersectionEXT(query);
            continue;
        }
#endif
        if(rayQueryGetIntersectionTypeEXT(query,false)==gl_RayQueryCandidateIntersectionAABBEXT) {
            TriangleData f=triangles[rayQueryGetIntersectionInstanceCustomIndexEXT(query,false)+RT_PRIMITIVE(query,false)];
            float depthT=wfFiberRoot(o,d,f.a.xyz,f.b.xyz-f.a.xyz,f.c.xyz-f.a.xyz,limit,f.normal.x,f.normal.xyz,f.normal.w);
            // Pilot only: count a ray once per instance, including noncontiguous callbacks.
            if((WF_ROUTE==49 || WF_ROUTE==50) && shadow) {
                WF_DIM dims=wfDimensions();
                uint pixels=dims.x*dims.y;
#ifdef WF_DX
                uint instanceKey=query.CandidateInstanceIndex();
#else
                uint instanceKey=rayQueryGetIntersectionInstanceIdEXT(query,false);
#endif
                if(instanceKey<1024u && pixels>=8192u) {
                    uint wordIndex=instanceKey>>5u,bitMask=1u<<(instanceKey&31u);
                    bool firstVisit=(visited[wordIndex]&bitMask)==0u;
                    visited[wordIndex]|=bitMask;
#ifdef WF_DX
                    uint at=pixels+3u*instanceKey;
                    InterlockedAdd(counters[at],1u);
                    if(firstVisit) InterlockedAdd(counters[at+1u],1u);
                    if(depthT>0.0) InterlockedAdd(counters[at+2u],1u);
#else
                    uint at=wfHistory(pixels,instanceKey)+4u*pixels;
                    atomicAdd(state[at].x,1u);
                    if(firstVisit) atomicAdd(state[at].y,1u);
                    if(depthT>0.0) atomicAdd(state[at].z,1u);
#endif
                }
            }
            if((WF_ROUTE==39 || WF_ROUTE==42 || WF_ROUTE==44 || WF_ROUTE==45 || WF_ROUTE==46 || WF_ROUTE==48) && shadow) {
                a.x+=1.0;
                if(depthT==-2.0) a.y+=1.0;
                if(depthT>0.0) a.z+=1.0;
            }
            if(depthT>0.0) {
                if(shadow) {
                    if(WF_ROUTE==36) {
                        uint fid=rayQueryGetIntersectionInstanceCustomIndexEXT(query,false)+RT_PRIMITIVE(query,false);
                        a.x+=1.0;
                        k+=fid;
                    }
                    if(WF_ROUTE==20 || WF_ROUTE==25 || WF_ROUTE==26 || WF_ROUTE==29 || (WF_ROUTE>=31 && WF_ROUTE<=33) || (wfResearch()&16384u)!=0u) {
                        h.w=h.w==0.0 ? depthT : min(h.w,depthT);
                        a.w=max(a.w,depthT);
                    }
                    if(WF_ROUTE==35) {
                        if(commonT>0.0) ++tau.w;
                        else tau=wfOpticalAdd(tau,clamp(materials[f.ids.y].coeff[0].xyz,V(0,0,0),V(1,1,1))*.909);
                    } else if(commonT>0.0) {
                        h.xyz*=commonT;
                        if(h.x<=threshold) return true;
                    }
                    else h.xyz*=clamp(materials[f.ids.y].coeff[0].xyz,V(0,0,0),V(1,1,1))*.909;
                }
                else {
                    float bound=limit;
                    if(rayQueryGetIntersectionTypeEXT(query,true)!=gl_RayQueryCommittedIntersectionNoneEXT)
                        bound=rayQueryGetIntersectionTEXT(query,true);
                    // At equal FP32 distance prefer the original strand ordinal.
                    // Keep traversal's committed t but shade our canonical ID.
                    if(depthT<=bound) {
                        uint key=f.ids.z;
                        if(depthT<bound || key<tie) {
                            nearest=rayQueryGetIntersectionInstanceCustomIndexEXT(query,false)+RT_PRIMITIVE(query,false);
                            tie=key;
                        }
                        if(depthT<bound) rayQueryGenerateIntersectionEXT(query,depthT);
                    }
                }
            }
        }
    }
    if(rayQueryGetIntersectionTypeEXT(query,true)==gl_RayQueryCommittedIntersectionNoneEXT) {
        if(WF_ROUTE==35 && shadow) h.xyz=wfOpticalResult(tau,commonT);
        return false;
    }
    if(shadow) return true;
    bool strand=rayQueryGetIntersectionTypeEXT(query,true)==gl_RayQueryCommittedIntersectionGeneratedEXT;
    uint id=strand ? nearest : rayQueryGetIntersectionInstanceCustomIndexEXT(query,true)+RT_PRIMITIVE(query,true);
    TriangleData f=triangles[id];
    float dist=rayQueryGetIntersectionTEXT(query,true);
    V base=f.a.xyz,axis=f.c.xyz-base;
    uint mid=f.ids.y;
    if(!strand) {
        a.xy=rayQueryGetIntersectionBarycentricsEXT(query,true);
        h.xyz=normalize(f.normal.xyz);
    }
#ifdef WF_HOT_BIN
    k=wfHotBin(mid);
#else
    uint kind=materials[mid].kind;
    k=kind==5u ? (materials[mid].finishData.x==2u ? 2u : 1u) : kind==0u ? 0u : 3u;
#endif
#endif
    if(strand) {
        V q=o+dist*d-base;
        h.xyz=normalize(q-axis*(dot(axis,q)/dot(axis,axis)));
    }
    h.w=dist; a.z=floats(mid); a.w=floats(id);
    return true;
}

bool wfNative(V o,V d,float limit,bool shadow,float commonT,float threshold,out F h,out F a,out uint k) {
    return wfNativeMasked(WF_ROUTE==36 ? 1u : 255u,o,d,limit,shadow,commonT,threshold,h,a,k);
}
// Diagnostic RGB: sample/bounce/stage, first and second ID (closest) or
// reference and split counts. Include ID-sum mismatch even at equal counts.
void wfCompare(uint size,uint i,uint s,uint b,uint stage,float x,float y) {
    uint ptr=wfHistory(size,i)+5u*size;
    if(wfLoad(ptr).x==0.0) wfStore(ptr,F(float(1u+s*256u+b*4u+stage),x,y,0));
}
bool wfIntersect(V o,V d,out F h,out F a,out uint k) {
    if((wfFlags()&2048u)!=0u) return wfNative(o,d,1e30,false,0.0,-1.0,h,a,k);
    if((wfFlags()&1024u)!=0u) return wfTubeTrace(o,d,1e30,h,a,k);
    return wfProxyHit(o,d,1e-6,1e30,h,a,k);
}
bool wfPassEmitters(bool live,V org,V dir,uint bounce,inout F hit,inout F attr,inout uint bin) {
    // Transparent front faces do not consume a bounce.
    for(uint passIndex=0u;live && bin==3u && passIndex<8u;++passIndex) {
        bool backSide=dot(hit.xyz,dir)>=0.0;
#ifdef WF_DX
        Material portal=materials[bits(attr.z)];
        float code=portal.ior;
        if(portal.kind!=5u || code>=0.0) break;
#else
        MaterialData portal=sceneMaterial(bits(attr.z));
        float code=portal.diffuse.w;
        if(portal.kind!=2u || code>=0.0) break;
#endif
        if(code==-5.0) break; // two-sided emitter, invisible only to shadow rays
        if(backSide && !(bounce==0u && (code==-2.0 || code==-4.0))) break;
        // Scale the offset at long range, preserving thin gaps up close.
        float stepT=max(hit.w+1e-6,hit.w*(1.0+1.1920929e-7));
        live=wfIntersect(org+stepT*dir,dir,hit,attr,bin);
        if(live) hit.w+=stepT;
    }
    return live;
}
// Native-only shadow path. Keep colored fiber transmission and the LUT.
V wfNativeShadow(V o,V d,float limit,uint studioBase,float threshold) {
    F nh,na; uint nk;
    float commonT=(wfFlags()&4096u)!=0u ? .909*wfLoad(studioBase+1023u).y : 0.0;
    bool blocked=wfNative(o,d,limit,true,commonT,threshold,nh,na,nk);
    return blocked ? V(0,0,0) : (wfFiberWeight(threshold,commonT,nh.xyz));
}
bool wfVisible(V o,V d,float limit,uint studioBase,float threshold,out V transmittance,out F depths) {
    depths=F(0,0,0,0);
    transmittance=V(1,1,1);
    if((wfFlags()&2048u)!=0u) {
        F nh,na; uint nk;
        float commonT=(wfFlags()&4096u)!=0u ? .909*wfLoad(studioBase+1023u).y : 0.0;
        bool clear=!wfNative(o,d,limit,true,commonT,threshold,nh,na,nk);
        transmittance=wfFiberWeight(threshold,commonT,nh.xyz);
        depths=F(nh.w,na.w,limit,0);
        return clear;
    }
    if((wfFlags()&1024u)==0u) return wfProxyVisible(o,d,limit);
    F h,a; uint k;
    return !wfTubeTrace(o,d,limit,h,a,k);
}

// Refine a ribbon candidate against the lateral wall in its local frame.
// Keep visibility and ray offsets on the proxy (no second exit surface).
void wfCylinder(uint id,V p,V d,inout V n,inout V axis) {
    if(id==0xffffffffu) return;
#ifdef WF_DX
    Quad face=quads[id];
    V base=face.p, u=face.u, v=face.v;
#else
    TriangleData face=triangles[id];
    V base=face.a.xyz, u=face.b.xyz-base, v=face.c.xyz-base;
#endif
    V width=dot(u,u)<dot(v,v) ? u : v;
    float r2=.25*dot(width,width);
    if(r2<1e-16) return;
    V w=width*(.5/sqrt(r2));
    V t=normalize(cross(n,w));
    V q=p-(base+.5*width);
    V a=d-t*dot(t,d), b=q-t*dot(t,q);
    float aa=dot(a,a), ab=dot(a,b);
    float disc=ab*ab-aa*(dot(b,b)-r2);
    if(aa<1e-6 || disc<=0.0 || dot(b,b)>r2) return;
    float dt=(-ab-sqrt(disc))/aa;
    if(abs(dt)>4.0*sqrt(r2)) return;
    // Filter the proxy normal across the unresolved cylinder footprint.
    n=normalize(n+normalize(b+dt*a));
    axis=t;
}
// GraphicsLab layered_bsdf coatAzimuth, with a bounded heuristic phase
// coefficient instead of the reference random-walk tables. Reciprocal in v,l.
V wfResponse(V c,V n,V t,V v,V l,uint finish,float rough,V fiberTransmission,uint studioBase,out V spec) {
    spec=V(0,0,0);
    if(finish==0u) return c;
    if(finish==4u) {
        // Thin fiber approximation. Two longitudinal lobes about the
        // strand tangent, with colored transmission on the reverse side.
        float tv=dot(t,v), tl=dot(t,l);
        float delta=tv+tl;
        float longitudinal=exp(-12.0*delta*delta);
        float forward=exp(-3.0*delta*delta);
        if((wfFlags()&3072u)!=0u) {
            // Effective keratin IOR. Diameter transmittance to optical depth,
            // Snell chord length and Schlick interface loss. Odd and even
            // passes escape on opposite sides of the idealized cylinder.
            float mu=sfClamp(dot(n,v));
            float f;
            V tau,loop,through;
            if((wfFlags()&4096u)!=0u) {
                float q=255.0*mu;
                uint j=min(254u,uint(q));
                F lo=wfLoad(studioBase+768u+j);
                F row=lo+(q-float(j))*(wfLoad(studioBase+769u+j)-lo);
                f=row.x; tau=row.yyy; loop=row.zzz; through=row.www;
            } else {
                float ct=sqrt(1.0-(1.0-mu*mu)/(1.55*1.55));
                f=.04652+.95348*sfSquare(sfSquare(1.0-mu))*(1.0-mu);
                tau=exp(log(clamp(fiberTransmission,V(.0001,.0001,.0001),V(1,1,1)))*ct);
                loop=f*tau;
                through=sfSquare(1.0-f)*tau/(1.0-loop*loop);
            }
            // Partition the non-interface energy between a pigment body
            // and clear internal paths. TT + TRT <= 1-f even at tau=1.
#if WF_LANES==5
            // Only normalized, achromatic LUT coefficients. Keep all radiance,
            // BSDF angles, PDFs and branch decisions in float32.
            if((wfFlags()&4096u)!=0u && all(c>=V(0,0,0)) && all(c<=V(1,1,1))) {
                vector<float16_t,3> pigment=vector<float16_t,3>(c);
                float16_t tt=float16_t(through.x), encounter=float16_t(tau.x)*0.65h;
                if(dot(n,l)<0.0) {
                    float16_t back=0.30h*tt*(0.9h+0.1h*float16_t(forward))*(1.0h-encounter);
                    return V(back,back,back);
                }
                spec=V(f,f,f)*longitudinal;
                vector<float16_t,3> body=0.70h*pigment*(0.96h+0.04h*float16_t(forward))*float16_t(1.0-f);
                body+=0.30h*tt*(pigment*encounter/(1.0h-encounter*(1.0h-pigment)));
                float16_t trt=0.30h*tt*float16_t(loop.x)*(0.5h+0.5h*float16_t(forward));
                return spec+V(body+trt);
            }
#endif
            const float clearShare=.30;
            if(dot(n,l)<0.0) return clearShare*through*(.9+.1*forward)*((wfFlags()&2048u)!=0u ? 1.0-.65*tau : V(1,1,1));
            spec=V(f,f,f)*longitudinal;
            V body=(1.0-clearShare)*c*(.96+.04*forward)*(1.0-f);
            if((wfFlags()&2048u)!=0u) {
                // Effective bundle model: a fraction of transmitted energy
                // encounters another fiber, with geometric-series returns.
                V encounter=.65*tau;
                V diffuseReturn=c*encounter/(1.0-encounter*(1.0-c));
                body+=clearShare*through*diffuseReturn;
            }
            return spec+clearShare*through*loop*(.5+.5*forward)+body;
        }
        // Geometric return series for repeated internal paths. Reserve
        // part of the single-scatter term for their wider angular spread.
        V pass=clamp(c,V(0,0,0),V(1,1,1));
        float f=.046+.32*sfSquare(1.0-sfClamp(dot(n,v)));
        V loop=f*pass;
        V multi=(1.0-f)*pass*loop/(1.0-loop);
        if(dot(n,l)<0.0) return (1.0-f)*pass*(.29+.16*forward)+multi*.36;
        float grazing=1.0-sfClamp(dot(v,n));
        float glint=(.11+.23*grazing*grazing)*longitudinal;
        spec=V(glint,glint,glint);
        return c*(.59+.09*forward)+multi*.22+spec;
    }
    float nv=sfClamp(dot(n,v)), nl=sfClamp(dot(n,l));
    if(nv*nl<=0.0) return V(0,0,0);
    if(finish==6u) {
        V h=normalize(v+l);
        return c*(.7853981634*wfBeckmannD(n,h,rough)*wfBeckmannMask(nv,rough)*wfBeckmannMask(nl,rough));
    }
    if(finish==3u)
#ifdef WF_CORRELATED_OPAQUE
        return c*(wfPdf(n,v,l,finish,rough)*6.28318530718/wfSmithDenominator(rough,nv,nl));
#else
        return c*(wfPdf(n,v,l,finish,rough)*6.28318530718/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl)));
#endif
    V b=cross(n,t);
    if(finish==2u) {
        float warp=sfSheen(n,t,v,l), weft=sfSheen(n,b,v,l);
        float sheen=0.68*warp+0.32*weft;
        float weave=1.0-0.32*dot(v,t)*dot(l,t)+0.12*dot(v,b)*dot(l,b);
        if((wfFlags()&8u)!=0u) {
            // An approximate yarn layer. A fraction r re-enters the layer
            // after each scattering, losing direction on subsequent events.
            // Escaping radiance: (1-r)*c*(weave + rc + (rc)^2 + ...).
            V albedo=clamp(c,V(0,0,0),V(1,1,1));
            float r=0.32;
            V recirculated=r*albedo;
            V body=(1.0-r)*albedo*(weave+recirculated/(1.0-recirculated));
            spec=(0.35+0.65*albedo)*sheen;
            return 0.94*body+spec;
        }
        spec=(0.35+0.65*c)*sheen;
        return 0.94*weave*c+spec;
    }
    float grain=sfClamp(1.9*c.y+0.5*c.x);
    float alpha=wfCoatAlpha(c,rough);
    float k=0.16*(1.0-alpha);
    float q2=k*k*(1.0-nv*nv)*(1.0-nl*nl);
    float phase=(1.0-q2)/(1.0+q2+2.0*k*(dot(v,l)-nv*nl));
    V base=c*V(.85,.96,1.08)*(.90+.10*grain);
    float coat=sfWoodCoat(n,t,v,l,alpha);
    spec=V(coat,coat,coat);
    return base*sfWoodBase(n,v,l)*phase+spec;
}
// Out of focus, a single lens hit is a poor normal/depth guide for
// the whole footprint. Gather raw means only on the same side of focus.
F studioResolve(uint i,uint size,WF_DIM dim,uint studioBase,uint samples) {
    WF_DIM xy=WF_DIM(i%dim.x,i/dim.x);
    // Reciprocal flux on immutable means. Each edge contributes opposite
    // RGB deltas, even at frame borders and adaptive sample boundaries.
    if((studioWord()&1048576u)!=0u && (wfFlags()&512u)!=0u) {
        F center=queueMean(i), g=resolveGuide(i,size);
        if(g.w<=0.0) return center;
        V flux=V(0,0,0);
        float yc=signalY(center.xyz);
        for(int dy=-2;dy<=2;++dy) for(int dx=-2;dx<=2;++dx) {
            int x=int(xy.x)+dx,y=int(xy.y)+dy;
            if(x<0 || y<0 || x>=int(dim.x) || y>=int(dim.y) || (dx==0 && dy==0)) continue;
            uint j=uint(y)*dim.x+uint(x);
            F neighbor=queueMean(j);
            V other=neighbor.xyz;
            float yo=signalY(other);
            // At eight or more samples only the outlier branch can
            // transfer energy. Reject the pair before fetching guides.
            float peak=max(yc,yo);
            bool extreme=peak>0.0 && peak>8.0*min(yc,yo);
            if(samples>=8u && !extreme) continue;
            F h=resolveGuide(j,size);
            if(h.w<=0.0) continue;
            float similarity=0.0;
            if(samples<8u && abs(h.w-g.w)<=.035*min(h.w,g.w))
                similarity=sfClamp(10.0*dot(g.xyz,h.xyz)-9.0);
            // Coplanar strokes are not noise. Fade ordinary smoothing as
            // samples accumulate and reject high-contrast pairs even at low
            // spp. Keep both weights symmetric for reciprocal flux.
            float gap=(yc-yo)/(.002+yc+yo);
            similarity*=sfClamp((8.0-float(samples))/8.0)/(1.0+32.0*gap*gap);
            // Test the brighter endpoint identically at both ends of each edge.
            // One dominant sample has M2 close to N*(N-1)*mean^2.
            if(extreme) {
                F bright=yc>yo ? center : neighbor;
                V m2=queueMoments(yc>yo ? i : j,size).xyz;
                float denom=bright.w*(bright.w-1.0)*dot(bright.xyz,bright.xyz);
                float dominance=dot(m2,V(1,1,1))/max(denom,1e-18);
                similarity=max(similarity,sfClamp((dominance-.65)*4.0));
            }
            flux+=(other-center.xyz)*(similarity*((1.0/24.0)/(1.0+.1*gap*gap)));
        }
        center.xyz+=flux;
        return center;
    }
    F result=adaptiveResolve(xy,dim,true,false,false,false,false);
    bool focusFilter=(studioWord()&262144u)!=0u;
    if((!focusFilter && (wfFlags()&8388608u)==0u) || samples>24u) return result;
    F optics=wfLoad(studioBase);
    float z=resolveGuide(i,size).w;
    if(z<=0.0 || optics.y<=0.0) return result;
    float blur=optics.y*abs(1.0-optics.z/z);
    if(focusFilter) {
        // Immutable lens history. Reduce spatial shrinkage as temporal support grows.
        F m=queueMean(i);
        float v=meanNoise(m,queueMoments(i,size),resolveSignal(i,size));
        float y=signalY(result.xyz);
        float defocus=clamp(blur*130.0,0.0,1.0);
        float strength=(.32+.54*defocus)*v/(v+.012*y*y+1e-10)
                       *min(1.0,12.0/max(m.w,1.0));
        if(strength<.02) return result;
        bool gi=(studioWord()&1048576u)!=0u && y<.025;
        float scale=float(samples/(studioFrame()+1u));
        V indirect=gi ? wfLoad(wfHistory(size,i)).xyz*(scale/max(m.w,1.0)) : V(0,0,0);
        if(gi) strength=min(.96,strength*1.35+.12*defocus);
        V giSum=indirect;
        V sum=result.xyz;
        float weight=1.0;
        for(int dy=-2;dy<=2;++dy) for(int dx=-2;dx<=2;++dx) {
            int x=int(xy.x)+dx, row=int(xy.y)+dy;
            if(x<0 || row<0 || x>=int(dim.x) || row>=int(dim.y) || (dx==0 && dy==0)) continue;
            uint j=uint(row)*dim.x+uint(x);
            F g=resolveGuide(j,size);
            if(g.w<=0.0 || (z-optics.z)*(g.w-optics.z)<0.0) continue;
            float dz=abs(g.w-z)/min(g.w,z);
            float match=dot(g.xyz,resolveGuide(i,size).xyz);
            if(dz>.025+.1*defocus || match<.985-.25*defocus) continue;
            F q=queueMean(j);
            float l=signalY(q.xyz);
            float noise=meanNoise(q,queueMoments(j,size),resolveSignal(j,size));
            float contrast=(y-l)/(y+l+.001);
            float w=1.0/(1.0+.28*float(dx*dx+dy*dy)+25.0*dz+
                         (14.0-10.0*defocus)*contrast*contrast+noise/(l*l+.000001));
            if(gi) {
                // Limit leakage of isolated bright samples into darker neighbors.
                V otherGI=wfLoad(wfHistory(size,j)).xyz*(scale/max(q.w,1.0));
                float limit=2.0*y+.02;
                float ratio=1.0-clamp((.025-y)*60.0,0.0,1.0)*(1.0-min(1.0,limit/max(l,.00001)));
                giSum+=otherGI*(w*ratio);
                q.xyz*=ratio;
            }
            sum+=q.xyz*w;
            weight+=w;
        }
        if(gi) {
            // Smooth the secondary component more in shadows, without
            // applying the extra correction to direct illumination.
            float extra=.22/(1.0+12.0*y);
            V delta=giSum/weight-indirect;
            result.xyz=max(V(0,0,0),result.xyz+extra*delta);
        }
        result.xyz+=strength*(sum/weight-result.xyz);
        return result;
    }
    float amount=clamp((blur-.003)*65.0,0.0,.85);
    if(amount<=0.0) return result;
    // Sample the firefly-limited estimator, never the raw noisy mean.
    // The resolver reads immutable moment planes, not neighboring output.
    V sum=result.xyz;
    float total=1.0;
    for(int dy=-1;dy<=1;++dy) for(int dx=-1;dx<=1;++dx) {
        if(dx==0 && dy==0) continue;
        int x=int(xy.x)+dx, row=int(xy.y)+dy;
        if(x<0 || row<0 || x>=int(dim.x) || row>=int(dim.y)) continue;
        uint j=uint(row)*dim.x+uint(x);
        float zj=resolveGuide(j,size).w;
        if(zj<=0.0 || (z-optics.z)*(zj-optics.z)<0.0) continue;
        float ratio=abs(zj-z)/min(z,zj);
        if(ratio>.2) continue;
        float w=(1.0-5.0*ratio)/(1.0+.22*float(dx*dx+dy*dy));
        sum+=w*adaptiveResolve(WF_DIM(uint(x),uint(row)),dim,true,false,false,false,false).xyz;
        total+=w;
    }
    result.xyz+=amount*(sum/total-result.xyz);
    return result;
}
#ifdef WF_DIGITS
// One global direction partition followed by stable local LSD passes.
// All 64 lanes participate, including holes at the end of the queue.
WF_SHARED uint wfScatter[64];
WF_SHARED uint wfMasks[8];
uint wfDigit(uint lane,uint item,uint shift) {
    if(lane<8u) wfMasks[lane]=0u;
    WF_SYNC;
    uint digit=(item>>shift)&3u;
    uint word=lane>>5u, flag=1u<<(lane&31u);
#ifdef WF_DX
    InterlockedOr(wfMasks[2u*digit+word],flag);
#define WF_POP countbits
#else
    atomicOr(wfMasks[2u*digit+word],flag);
#define WF_POP bitCount
#endif
    WF_SYNC;
    uint slot=0u;
    for(uint k=0u;k<8u;++k) {
        uint limit=2u*digit+word;
        slot+=uint(WF_POP(wfMasks[k]&(k<limit ? ~0u : k==limit ? flag-1u : 0u)));
    }
#undef WF_POP
    wfScatter[slot]=item;
    WF_SYNC;
    uint result=wfScatter[lane];
    WF_SYNC;
    return result;
}
#endif
#if defined(WF_GRID) || defined(WF_RADIX) || defined(WF_SHADOW8)
// Reserved after all indirect headers by RT_GRID_WAVE. First 2048 words
// are two direction cursors per sample vertex. The rest are grid slots.
#ifdef WF_DX
#define WF_AUX(j) counters[wfHeader(size,3u*samples*wfDepth())+(j)]
#else
#define WF_AUX(j) state[wfHeader(size,3u*samples*wfDepth())+(j)].x
#endif
#endif
#include "shadow_grid.inc"
#if defined(WF_DI_RES) && (!defined(WF_FREQUENCY) || defined(WF_SHADOW8))
#error Tile reservoirs require the frequency grid and exclusive use of the auxiliary tree space
#endif
#ifdef WF_DI_PAIR
// Solid angle of a triangle from the receiver, via the scalar triple product.
float wfSolidTriangle(V a,V b,V c) {
    float x=length(a),y=length(b),z=length(c);
    float num=abs(dot(a,cross(b,c)));
    float den=x*y*z+dot(a,b)*z+dot(b,c)*x+dot(c,a)*y;
    if(num==0.0) return 0.0;
#ifdef WF_DX
    return 2.0*atan2(num,den);
#else
    return 2.0*atan(num,den);
#endif
}
float wfSolidScore(uint k,V p,V n) {
#ifdef WF_DX
    Quad lamp=quads[lights[k]];
    V a=lamp.p-p,b=a+lamp.u,c=a+lamp.v;
    V rgb=materials[lamp.material].color;
    bool tri=triangleEmitter(lamp);
#else
    LightData lamp=lights[k];
    V a,b,c;
    trianglePositions(lamp.meta.y,triangles[lamp.meta.y],a,b,c);
    a-=p; b-=p; c-=p;
    V rgb=lamp.emission.xyz;
    bool tri=lamp.meta.z!=0u;
#endif
    if(dot(a,cross(b-a,c-a))>=0.0) return 0.0;
    V r=tri ? (a+b+c)/3.0 : (b+c)*0.5;
    float omega=wfSolidTriangle(a,b,c);
    if(!tri) omega+=wfSolidTriangle(b,b+c-a,c);
    return omega*max(rgb.x,max(rgb.y,rgb.z))*max(0.0,dot(r,n))/max(length(r),1e-8);
}
#endif
#ifdef WF_DI_FLUX
// Tungsten-inspired solid-angle proxy. Only guides work, never replaces radiance.
float wfIncidentProxy(uint k,V p,V n) {
#ifdef WF_DX
    Quad lamp=quads[lights[k]];
    V r=lamp.p+emitterOffset(lamp)-p;
    V areaN=emitterAreaVector(lamp);
    V rgb=materials[lamp.material].color;
#else
    LightData lamp=lights[k];
    V r=lamp.positionArea.xyz-p;
    V areaN=lamp.normal.xyz*lamp.positionArea.w;
    V rgb=lamp.emission.xyz;
#endif
    float d2=max(dot(r,r),1e-12);
    float omega=min(6.2831853,max(0.0,-dot(areaN,r))/(d2*sqrt(d2)));
    return max(rgb.x,max(rgb.y,rgb.z))*omega*max(0.0,dot(n,r))/sqrt(d2);
}
#endif
#ifdef WF_GRID
// A two-candidate light reservoir shared by a half-unit world cell.
// Build lazily on first access, use a fresh proposal each sample. Racing
// misses may duplicate work. A whole record is published in one atomic.
uint wfCellLight(uint size,uint samples,uint sampleNo,V p,uint lightsN,uint pixel) {
#ifdef WF_FREQUENCY
    // Direct-mapped 16 x 4 x 16. The two count planes alternate per frame.
    V c=floor(p);
    uint key=uint(c.x+8.0)+16u*uint(c.y+1.0)+64u*uint(c.z+8.0);
    uint address=2048u+key;
    uint frame=sampleNo/2u;
    uint cursor=3072u+key;
#ifndef WF_REFRESH
    uint hits=WF_AUX(cursor+1024u*((frame+1u)&1u));
    uint prior=0u;
    WF_ADD(WF_AUX(cursor+1024u*(frame&1u)),1u,prior);
    uint period=hits>=256u ? 1u : hits>=16u ? 2u : 8u;
#else
    uint period=1u;
#endif
    uint old=0u;
    WF_ADD(WF_AUX(address),0u,old);
    // Absolute birth date, not last access: frequent reads cannot keep
    // an obsolete light alive. Only proposals persist, never visibility.
#ifdef WF_WEIGHTED
    // One indivisible word: light:7, birth:6, pair count:5, log mass:14.
    uint age=frame+1u-((old>>7u)&63u);
    if(old!=0u && age<period) return old&127u;
#else
    if(old!=0u && frame+1u-(old>>7u)<period) return old&127u;
#endif
    uint tag=(frame+1u)<<7u;
    V center=c+0.5;
    uint rng=((key*0x7feb352du)^((frame+1u)*1664525u))|1u;
#else
    V c=floor(p*2.0);
    // Keep the entire 18-bit coordinate in the tag; hash collisions
    // cause extra work, never a different light for the same cell.
    uint cell=uint(c.x+32.0)|(uint(c.y+32.0)<<6u)|(uint(c.z+32.0)<<12u);
    uint key=cell;
    key^=key>>16u; key*=0x7feb352du; key^=key>>15u;
    uint address=2048u+(key&2047u);
    uint tag=((sampleNo+1u)<<25u)|(cell<<7u);
    uint old=0u;
#ifndef WF_GRID_REBUILD
    WF_ADD(WF_AUX(address),0u,old);
    if((old&0xffffff80u)==tag) return old&127u;
#endif
    V center=(c+0.5)*0.5;
    uint rng=(key^((sampleNo+1u)*1664525u))|1u;
#endif
    float sum=0.0;
    uint chosen=0u;
    for(uint t=0u;t<2u;++t) {
        uint k=min(uint(wfRand(rng)*float(lightsN)),lightsN-1u);
        V dir; float dist,area;
#ifdef WF_DI_COUNT
        wfAcc(pixel,V(0,0,1));
#endif
        V flux=wfLight(k,center,0.5,0.5,dir,dist,area);
        float weight=max(1e-8,dot(flux,V(0.2126,0.7152,0.0722)));
        sum+=weight;
        if(t==0u || wfRand(rng)*sum<weight) chosen=k;
    }
#ifdef WF_WEIGHTED
    // Equal proposal densities at an unchanged center cancel. Limit the
    // previous stream to 20 fresh pairs and scale its mass accordingly.
    uint pairs=1u;
    if(old!=0u && age<=8u) {
        uint previous=(old>>13u)&31u;
        uint kept=min(previous,20u);
        float mass=exp2(float(old>>18u)/128.0-64.0)*float(kept)/float(max(previous,1u));
        sum+=mass;
        if(wfRand(rng)*sum<mass) chosen=old&127u;
        pairs+=kept;
    }
    uint encoded=uint(clamp((log2(max(sum,1e-18))+64.0)*128.0+0.5,0.0,16383.0));
    tag|=(pairs<<13u)|(encoded<<18u);
#endif
#ifndef WF_GRID_REBUILD
#ifdef WF_DX
    InterlockedExchange(WF_AUX(address),tag|chosen,old);
#else
    atomicExchange(WF_AUX(address),tag|chosen);
#endif
#endif
    return chosen;
}
#endif
#if defined(WF_DELTA_PATH) || defined(WF_SPATIAL_GI)
#include "path_studies.inc"
#endif
// Separate producer/consumer words avoid a device memory group fence.
// Local pixel offsets fit in six bits. Zero denotes an unused lane.
bool wfCompactWord(uint route,uint phase) {
    return route==51u || (route==54u && phase==0u);
}
void wfProfileSort(uint base,uint lane,uint size,bool forceSort) {
    uint entry=base+lane<size ? wfIndex(6u*size+base+lane,3u) : 0u;
    uint bin=(entry>>6u)&3u,rank=0u;
    bool activeLane=entry!=0u;
    if(lane==0u) wfCounts=0u;
#ifdef WF_DX
    AllMemoryBarrierWithGroupSync();
#else
    memoryBarrierBuffer(); barrier();
#endif
    if(activeLane) { WF_ADD(wfCounts,1u<<(8u*bin),rank); }
    WF_SYNC;
    uint prefix=wfCounts*0x01010101u;
    uint count=prefix>>24u;
    uint peak=max(max(wfCounts&255u,(wfCounts>>8u)&255u),max((wfCounts>>16u)&255u,wfCounts>>24u));
    bool identity=!forceSort && count==64u && peak>=60u;
    if(base>=size) return;
    if(identity || count==0u) {
        if(lane==0u) wfStore(6u*size+base,floats(U(0u,identity?65u:0u,0u,0u)));
    } else if(activeLane) {
        uint shift=8u*bin;
        uint slot=((rank>>shift)&255u)+(((prefix<<8u)>>shift)&255u);
        wfStore(6u*size+base+slot,floats(U(base+(entry&63u),count,0u,0u)));
    }
}
// Negative W lanes on the second light carry the RGB L1 contribution
// limits. The legacy guide marker owns those lanes when present.
V wfLimitStudio(V value,uint base,bool activeStudio,uint bounce,float norm,bool lampSample) {
    if(!activeStudio) return value;
    if(wfLoad(base).x<2.0) return value;
    float tag=wfLoad(base+6u).w;
    if(tag==-1705.0) return value;
    float limit=bounce==0u ? -tag : -wfLoad(base+7u).w;
    if(limit<=0.0) return value;
    // Condition on an explicit lamp at each surface. For lamp
    // class probability p, p * clamp(X/p,L) = clamp(X,p*L). BSDF hits
    // are evaluated separately and do not use this lamp class split.
    if(lampSample && wfLoad(base).x>=9.0 &&
       wfLoad(base+10u).w==-1831.0 && wfLoad(base+34u).w==-1833.0)
        limit*=wfLoad(base+35u).w;
    float magnitude=dot(abs(value),V(1,1,1))*norm;
    return magnitude>limit ? value*(limit/magnitude) : value;
}
void wfRun(uint base,uint lane,uint size,uint step,uint sampleNo,uint samples,bool forceSort,bool last) {
    uint visMode=visibilityMode(sampleNo);
    uint options=visMode!=0u ? studioWord() : sampleNo;
    sampleNo&=255u;
    uint i=base+lane;
    uint phase=uint(WF_PHASE);
#ifdef WF_TEST_SPLIT
    if(phase==3u) phase=1u;
#endif
    bool words=WF_ROUTE==51 || WF_ROUTE==52 || WF_ROUTE==54;
    if(WF_ROUTE==53 && step>=65536u) {
        wfProfileSort(base,lane,size,forceSort);
        return;
    }
    uint bounce=step/3u;
    // Only the material phase is specialized. Keep the actual RNG depth.
    if(WF_BOUNCE==1) bounce=0u;
    if(WF_BOUNCE>=2) bounce=max(1u,bounce);
    if(WF_BOUNCE!=0) last=WF_BOUNCE==3;
    bool live=i<size;
    bool studio=(wfFlags()&512u)!=0u;
    uint studioBase=size*(wfBasePlanes()+((wfFlags()&16u)!=0u ? 3u : 0u)+(wfSplit() ? 2u : 0u));
    bool worldQueue=(wfFlags()&2u)!=0u;
    bool compressed=(wfFlags()&4u)!=0u;
    uint weightSlot=(compressed ? 3u : 7u)*size;
    bool adaptive=(wfFlags()&16u)!=0u;
    // The final bounce never emits a continuation. Its unused header and
    // index plane 6.w can hold the following sample's primary queue.
    bool stream=(wfFlags()&256u)!=0u;
    bool packedPrimary=stream && adaptive && sampleNo>=5u && sampleNo<samples;
    if(packedPrimary && phase==0u && step==3u*wfDepth()) {
        if(live) live=wfUpdate(i,size,sampleNo,samples);
        if(lane==0u) wfNext=0u;
        WF_SYNC;
        uint pos=0u;
        WF_RESERVE(wfNext,live ? 1u : 0u,pos)
        WF_SYNC;
        if(lane==0u && wfNext>0u)
            wfStart=wfReserve(wfHeader(size,sampleNo*3u*wfDepth()-1u),wfNext);
        WF_SYNC;
        if(live) wfEnqueue(size,wfStart+pos,3u,i);
        return;
    }
    if(packedPrimary && step==0u) {
        live=i<wfCount(wfHeader(size,sampleNo*3u*wfDepth()-1u));
        if(live) i=wfIndex(6u*size+i,3u);
    } else if(adaptive && phase==0u && step==0u) {
        if(sampleNo>samples) {
            if(WF_ROUTE==49 || WF_ROUTE==50) {
                if(live) {
                    V stats=V(0,0,0);
                    if(i<1024u && size>=8192u) {
#ifdef WF_DX
                        uint at=size+3u*i;
                        stats=V(float(counters[at]),float(counters[at+1u]),float(counters[at+2u]));
#else
                        stats=V(state[wfHistory(size,i)+4u*size].xyz);
#endif
                    }
                    wfStore(i,F(stats,0));
                }
                return;
            }
            if(WF_ROUTE==32 || WF_ROUTE==33 || WF_ROUTE==36 || WF_ROUTE==44 || WF_ROUTE==45 || WF_ROUTE==46 || WF_ROUTE==48 || (WF_ROUTE==39 || WF_ROUTE==42)) {
                if(live) wfStore(i,wfLoad(wfHistory(size,i)+5u*size));
                return;
            }
#ifdef WF_REUSE_COUNTS
            if(live) wfStore(i,wfLoad(reuseCounter(size,i)));
            return;
#endif
#if WF_LANES==4
            if(live) {
                float4 counts=wfLoad(wfHistory(size,i)+size);
                // The PFM transport exposes only RGB. B packs two 8-bit counters.
                counts.z+=256.0*counts.w;
                wfStore(i,counts);
            }
            return;
#endif
            if(WF_ROUTE==18 || filmShift()) {
                if(live) wfStore(i,queueMean(i));
                return;
            }
            if(visMode!=0u && (studioRawWord()&8388608u)!=0u) {
                if(live) wfStore(i,wfLoad(wfHistory(size,i)+((visMode==1u || visMode==3u)?3u:2u)*size));
                return;
            }
            if(windowStats()) {
                if(live) wfStore(i,wfLoad(wfHistory(size,i)+size));
                return;
            }
            if(surfaceStats()) {
                if(live) wfStore(i,wfLoad(wfHistory(size,i)+5u*size));
                return;
            }
#ifdef WF_TERMINAL_AUDIT
            // Counter-only dispatch. No color or timing comparisons on this run.
            if(live && (studioWord()&1048576u)!=0u) wfStore(i,wfLoad(wfHistory(size,i)));
            return;
#endif
            if((wfResearch()&8192u)!=0u) {
                if(live) wfStore(i,wfLoad(wfHistory(size,i)+(studioStats()?17u*size:0u)));
                return;
            }
            WF_DIM dim=wfDimensions();
            // Literal arguments let both shader compilers specialize the
            // inner stencil without a storage selection branch per tap.
            if(wfTiled(dim)) {
                i=wfFillTile(base,lane,size,dim,samples);
                wfStore(i,wfFilter(i,size,dim,samples,true));
            } else if(live && (wfFlags()&96u)!=0u) wfStore(i,wfFilter(i,size,dim,samples,false));
            else if(live) {
                F resolved=studioResolve(i,size,dim,studioBase,samples*(studioFrame()+1u));
#ifdef WF_ALBEDO_GUIDE
                if((studioWord()&1048576u)!=0u)
                    resolved.w=wfLoad(wfHistory(size,i)).w/max(1.0,queueMean(i).w);
#endif
#ifdef WF_LIGHT_LAYERS
                // Light groups are linear sample means. A filtered beauty
                // would leave negative residuals when a light is disabled.
                resolved=queueMean(i);
                float factor=float(samples)/max(1.0,resolved.w);
                for(uint k=0u;k<=wfLayerCount(size);++k) {
                    uint slot=wfHistory(size,i)+(1u+k)*size;
                    F layer=wfLoad(slot);
                    F scaled=layer*factor;
                    // Proposal counters count actual draws, not normalized sample equivalents.
                    if(k>=3u && k<6u && wfLayerCount(size)>=6u) scaled.w=layer.w;
                    wfStore(slot,scaled);
                }
                // The last three alpha lanes hold indirect textured emission.
                // Direct alpha was scaled above. Leave both guide RGBs untouched.
                for(uint k=2u;k<=3u;++k) {
                    uint slot=wfHistory(size,i)+(wfLayerCount(size)+k)*size;
                    F data=wfLoad(slot);
                    data.w*=factor;
                    wfStore(slot,data);
                }
#endif
                wfStore(i,resolved);
            }
            return;
        }
#ifdef WF_REUSE_COUNTS
        if(live && sampleNo==0u) wfStore(reuseCounter(size,i),F(0,0,0,0));
#endif
#ifdef WF_SKIP_GI
#ifdef WF_TILE_GI
        if(sampleNo<samples && (sampleNo&3u)==1u) classifyGI(size,i,lane,samples);
        if(live && sampleNo<samples && (sampleNo&3u)>=2u) retireReuse(size,i,sampleNo,samples);
#else
        if(live) retireReuse(size,i,sampleNo,samples);
#endif
#endif
#ifdef WF_PATH_RESERVOIR
        if(live) pathRetire(size,i,sampleNo);
#endif
        if(live) live=wfUpdate(i,size,sampleNo,samples);
        if(sampleNo==samples) {
#ifdef WF_PRECOMPUTE_LOG
            // Include paths retired early by wfUpdate in the full-film prepare pass.
            if(i<size && wfSplit()) wfPrepareFilter(i,size,samples);
#endif
            return;
        }
    }
    // Continue every random dimension through the frame boundary. Keep
    // the local sample count for normalization and the retirement passes.
    // Clear ownership in the preceding shade dispatch, before queue remapping.
    if((WF_ROUTE==19 || WF_ROUTE==20) && phase==1u && bounce==0u && sampleNo==0u && live)
        wfStore(wfHistory(size,i)+size,F(0,0,0,0));
    if((WF_ROUTE==25 || WF_ROUTE==26 || WF_ROUTE==29 || (WF_ROUTE>=31 && WF_ROUTE<=33)) && phase==1u && bounce==0u && live)
        fiberReset(size,i);
    if(((WF_ROUTE==32 || WF_ROUTE==33) ? phase==1u : ((WF_ROUTE==36 || WF_ROUTE==44 || WF_ROUTE==45 || WF_ROUTE==46 || WF_ROUTE==48 || (WF_ROUTE==39 || WF_ROUTE==42)) && phase==0u)) && bounce==0u && sampleNo==0u && live && studioFrame()==0u)
        wfStore(wfHistory(size,i)+5u*size,F(0,0,0,0));
    if((WF_ROUTE==49 || WF_ROUTE==50) && phase==0u && bounce==0u && sampleNo==0u && live && studioFrame()==0u && i<1024u && size>=8192u) {
#ifdef WF_DX
        uint at=size+3u*i;
        counters[at]=0u; counters[at+1u]=0u; counters[at+2u]=0u;
#else
        state[wfHistory(size,i)+4u*size]=U(0,0,0,0);
#endif
    }
    sampleNo+=studioFrame()*samples;
#ifdef WF_DI_RETRY
    // Keep physical dispatch headers separate from logical frame time.
    uint passDI=sampleNo;
    uint subDI=passDI%(2u+WF_DI_RETRY);
    uint frameDI=passDI/(2u+WF_DI_RETRY);
    bool extraDI=subDI>=2u;
    sampleNo=frameDI*2u+min(subDI,1u);
    uint randomDI=extraDI ? 1024u+passDI : sampleNo;
    if(step==0u && extraDI && live) {
#ifdef WF_DI_QUEUE
        live=i<wfCount(wfHeader(size,passDI*3u*wfDepth()-1u));
        if(live) i=wfIndex(6u*size+i,3u);
#endif
        F pilot=wfLoad(i);
        live=live && pilot.w<0.0;
#ifdef WF_DI_RETRY_AUDIT
        // Capture the actual last-frame retry predicate before any retrace.
        if(frameDI+1u==samples/(2u+WF_DI_RETRY)) {
            if(subDI==2u) wfStore(i,F(live?1.0:0.0,live?float(WF_DI_RETRY):0.0,1.0,0.0));
            live=false;
        }
#endif
        if(live && subDI==2u) {
            // Both pilots were normalized by two. Extra draws use the
            // final denominator and a separate, wider highlight limit.
            wfStore(i,F(pilot.xyz*(2.0/float(2u+WF_DI_RETRY)),-1e20));
        }
    }
#endif
#ifdef WF_FREQUENCY
#ifndef WF_REFRESH
    if(worldQueue && step==0u && (sampleNo&1u)==0u && i<1024u)
        WF_AUX(3072u+i+1024u*((sampleNo/2u)&1u))=0u;
#endif
#endif
#ifdef WF_DI_RETRY
    uint record=passDI*3u*wfDepth()+step;
#else
    uint record=sampleNo*3u*wfDepth()+step;
#endif
#ifdef WF_S8_QUEUE
    // Only the first bounce after the pilot uses the split queue.
    bool splitShadow=worldQueue && bounce==0u && sampleNo>0u && samples<=128u;
    bool auxRay=false;
#ifndef WF_S8_LOCAL
    if(splitShadow && phase==0u && i<2u) WF_AUX(2u*sampleNo+i)=0u;
#endif
#endif
    if(worldQueue && step>0u) {
        live=i<wfCount(wfHeader(size,record-1u));
#ifdef WF_RADIX
        if(live && phase==2u) {
            uint front=WF_AUX(2u*(record/3u));
            if(i>=front) i=size-1u-(i-front);
        }
#endif
#if defined(WF_S8_QUEUE) && !defined(WF_S8_LOCAL)
        if(splitShadow && live && phase==2u) {
            uint frontCount=WF_AUX(2u*sampleNo);
            auxRay=i<frontCount;
            if(!auxRay) i=size-1u-(i-frontCount);
        }
#endif
        if(live) i=wfIndex(6u*size+i,(phase+2u)%3u);
#ifdef WF_S8_LOCAL
        if(splitShadow && live && phase==2u) {
            auxRay=(i&0x80000000u)!=0u;
            i&=0x7fffffffu;
        }
#endif
    }
#ifdef WF_DIGITS
    if(worldQueue && phase==2u) {
        uint item=live ? i : ~0u;
        item=wfDigit(lane,item,22u);
#ifndef WF_OCTANT
        item=wfDigit(lane,item,24u);
#endif
        i=item&0x3fffffu;
        live=item!=~0u;
    }
    uint sortTag=0u;
#endif
#ifdef WF_FRAME_PAIR
#ifdef WF_DI_RETRY
    float wfNorm=extraDI ? float(2u+WF_DI_RETRY) : 2.0;
#else
    float wfNorm=2.0;
#endif
#else
    float wfNorm=float(samples);
#endif
    bool fusedShadow=WF_ROUTE==7 || (WF_ROUTE==8 && last);
    bool continuing=false;
#if WF_LANES==4
    float2 matVisits=float2(0,0);
#endif
    uint bin=0u;
    if(phase==0u) {
        if(live && bounce==0u) {
#if defined(WF_FRAME_PAIR) && !defined(WF_SHADOW_AUDIT) && !defined(WF_DI_COUNT)
#ifdef WF_DI_TAIL
            if((sampleNo&1u)==0u) {
                float past=sampleNo==0u ? 1e20 : dot(wfLoad(i).xyz,V(0.2126,0.7152,0.0722));
                wfStore(i,F(0,0,0,past));
            }
#else
            if((sampleNo&1u)==0u) wfStore(i,F(0,0,0,0));
#endif
#else
            if(adaptive || sampleNo==0u) wfStore(i,F(0,0,0,0));
#endif
            if((wfResearch()&229376u)!=0u) wfStore(wfHistory(size,i)+2u*size,F(0,0,0,0));
#ifdef WF_SHADOW_FILTER
            if((sampleNo&1u)==0u) WF_HIST(((sampleNo/2u)&1u)*size+i)=0u;
#endif
#ifdef WF_S8_REGION
            if(sampleNo==0u && i<576u) WF_AUX(1280u+i)=0u;
#endif
#ifdef WF_DI_RES
            if((sampleNo&1u)==0u && i<576u) WF_AUX(256u+576u*((sampleNo/2u)&1u)+i)=0u;
#endif
            uint cameraPixel=i, cameraSample=sampleNo;
#ifdef WF_DI_RETRY
            cameraSample=randomDI;
#endif
            if((options&2097152u)!=0u && areaReplay(sampleNo)) {
                uint neighbor=i^1u;
                float correction=1.0;
                if(neighbor<size && i/wfDimensions().x==neighbor/wfDimensions().x) {
                    F res=wfLoad(wfHistory(size,neighbor)+size);
                    bool accept=res.w>=2.0 && res.y>0.0;
                    if(guardedArea()) {
                        // First-sample guides are immutable throughout a replay pair.
                        F a0=resolveGuide(i,size), b0=resolveGuide(neighbor,size);
                        float focus=wfLoad(studioBase).z;
                        accept=accept && min(a0.w,b0.w)>0.0 &&
                            abs(a0.w-b0.w)<.02*min(a0.w,b0.w) && dot(a0.xyz,b0.xyz)>.94 &&
                            (a0.w-focus)*(b0.w-focus)>=0.0;
                    }
                    if(accept) {
                        // Replay normalized film and pupil coordinates, not RGB.
                        // Unit Jacobian under a one-pixel film translation.
                        cameraPixel=neighbor;
                        // The opposite point uses the same selected pair and
                        // the same inverse selection probability.
                        cameraSample=uint(res.x)+(sampleNo&1u);
                        correction=res.z/(res.w*res.y);
                    }
                }
                wfStore(wfHistory(size,i)+2u*size,F(correction,0,0,0));
            }
#ifdef WF_DI_HOLDOUT
            cameraSample+=4096u;
#endif
            uint seed=wfSeed(cameraPixel)+cameraSample*0x9e3779b9u;
            float a=wfRand(seed);
            float b=wfRand(seed);
            // Blender Gaussian reconstruction has sigma = width/4.
            // Box-Muller uses the existing two independent camera dimensions.
            float filmTag=studio && wfLoad(studioBase).x>=10.0 ? wfLoad(studioBase+38u).w : 0.0;
            if(filmTag==-1834.0 || (filmTag>=4194304.0 && filmTag<8388608.0)) {
                float sigma=.25*wfLoad(studioBase+39u).w;
                float radius=sigma*sqrt(-2.0*log(max(1e-8,1.0-a)));
                float phase=6.28318530718*b;
                a=.5+radius*cos(phase);
                b=.5+radius*sin(phase);
            }
            // Primary throughput and density are constants. Use the free
            // space for a full precision camera direction at silhouettes.
            // Keep lens, light and BSDF random dimensions tied to the base pixel.
            if(filmShift()) {
                if((options&256u)!=0u) a+=1.0;
                if((options&512u)!=0u) b+=1.0;
            }
            V eyePos=wfEye(), rayDir=wfCamera(i,a,b);
#ifdef WF_PAN
            eyePos.x+=0.015625*(float(sampleNo/2u)-float(samples/2u-1u));
#endif
            if(studio) {
                F settings=wfLoad(studioBase);
                // Pixel-shifted R2 sequence covers the aperture even at low spp.
                uint lensSeed = wfSeed(cameraPixel)^0x69e224afu;
                // Opposite samples at equal radius cancel the pair centroid for
                // circular and even-bladed apertures. Keep odd polygons uniform.
                float radial=wfRand(lensSeed)+float(cameraSample/2u)*.754877666;
                float sector=wfRand(lensSeed)+float(cameraSample/2u)*.569840296+.5*float(cameraSample%2u);
                if((options&524288u)!=0u) {
                    // Six equal-area annuli, six antipodal axes. Rotate the
                    // whole pattern per pixel and per twelve-sample block.
                    uint pairId=(sampleNo/2u)%6u;
                    uint jitter=wfSeed(i)^0x69e224afu^(sampleNo/12u)*0x85ebca6bu;
                    radial=wfRand(jitter)+float((pairId*5u)%6u)/6.0;
                    sector=wfRand(jitter)+float((pairId*2u+pairId/3u)%6u)/12.0+.5*float(sampleNo%2u);
                }
                float radius=settings.y*sqrt(radial-floor(radial));
                sector-=floor(sector);
                float phi=6.28318530718*sector;
                float x=1.0, y=0.0;
                F aperture=wfLoad(studioBase+2u);
                float blades=aperture.w;
                if(blades>=3.0) {
                    // Uniform triangle fan, including the radial Jacobian above.
                    float edge=sector*blades;
                    float halfAngle=3.14159265359/blades;
                    x=cos(halfAngle); y=(2.0*(edge-floor(edge))-1.0)*sin(halfAngle);
                    phi=(2.0*floor(edge)+1.0)*halfAngle+wfLoad(studioBase+3u).w;
                }
                float cp=radius*cos(phi), sp=radius*sin(phi);
                V offset=wfLensOffset(cp*x-sp*y,sp*x+cp*y);
                eyePos+=offset;
                rayDir=normalize(rayDir*(settings.z/max(.0001,dot(rayDir,wfForward())))-offset);
            }
            wfStore(wfRaySlot(size,i,0u),F(eyePos,1));
            wfStore(wfRaySlot(size,i,1u),F(rayDir,1));
        }
        // Reuse the live test load unless the local queue changes pixel IDs.
        F inputOrigin=F(0,0,0,0);
        if(live) {
            inputOrigin=wfLoad(wfRaySlot(size,i,0u));
            live=inputOrigin.w>0.0;
        }
        if(live && bounce==1u && (wfResearch()&229376u)!=0u) {
            uint j=wfHistory(size,i);
            F proposal=wfLoad(j+2u*size);
            if(proposal.w>0.0) {
                wfStore(j+2u*size,F(proposal.xyz,0));
                if((wfResearch()&2097152u)!=0u && sampleNo>=5u && sampleNo%2u!=0u) {
                    bool strictReuse=(options&262144u)!=0u;
                    bool wide=(options&32768u)!=0u && !strictReuse;
                    bool mutual=(options&65536u)!=0u && (wfResearch()&1572864u)==0u;
                    for(uint attempt=0u;live && attempt<(wide ? 4u : 1u);++attempt) {
                        uint neighbor=i^1u;
                        if(mutual) {
                            // Four disjoint matchings. Each valid edge is reciprocal
                            // and each donor can be requested by at most one pixel.
                            WF_DIM dim=wfDimensions();
                            uint x=i%dim.x, y=i/dim.x;
                            uint phasePair=((sampleNo-5u)/2u)&3u;
                            uint shift=phasePair>>1u;
                            if((phasePair&1u)==0u) x=((x+shift)^1u)-shift;
                            else y=((y+shift)^1u)-shift;
                            if(x>=dim.x || y>=dim.y) continue;
                            neighbor=y*dim.x+x;
                        } else if(wide) {
                            WF_DIM dim=wfDimensions();
                            uint k=(wfSeed(i)+sampleNo/2u+attempt*3u)&7u;
                            int offset=int(k)+(k>=4u ? 1 : 0);
                            int col=int(i%dim.x)+offset%3-1, row=int(i/dim.x)+offset/3-1;
                            if(col<0 || col>=int(dim.x) || row<0 || row>=int(dim.y)) continue;
                            neighbor=uint(row)*dim.x+uint(col);
                        }
                        if(neighbor<size) {
                            uint r=wfHistory(size,neighbor);
                            F selected=wfLoad(r+8u*size), reservoir=wfLoad(r+4u*size);
                            F x=wfLoad(j+13u*size), y=wfLoad(r+15u*size), z=wfLoad(r+16u*size);
                            V nx=wfNormal(bits(x.w)), ny=wfNormal(bits(y.w));
                            if(selected.w>3.0 && reservoir.w>0.0 && bits(z.w)!=0u &&
                               bits(wfLoad(j+6u*size).w)==bits(wfLoad(r+6u*size).w) &&
                               distance(x.xyz,y.xyz)<.015 && dot(nx,ny)>.995) {
                                V toZ=z.xyz-x.xyz, oldZ=z.xyz-y.xyz, nz=wfNormal(bits(z.w));
                                float dx=length(toZ), dy=length(oldZ);
                                if(dx>.05 && dy>.05) {
                                    V wi=toZ/dx, oldWi=oldZ/dy;
                                    // Compare the two cosine PDFs in the same area measure.
                                    float qx=max(0.0,dot(nx,wi))*max(0.0,-dot(nz,wi))/(dx*dx);
                                    float qy=max(0.0,dot(ny,oldWi))*max(0.0,-dot(nz,oldWi))/(dy*dy);
                                    uint pick = wfSeed(i)^sampleNo*0xd1b54a35u^attempt*0x85ebca6bu;
                                    float balance=qy/max(qx+qy,1e-20);
                                    if(qx>.8*qy && qx<1.25*qy &&
                                       (!strictReuse || (abs(qx-qy)<.05*qy && dot(wi,oldWi)>.9995 &&
                                                         dot(nx,ny)>.999 && distance(x.xyz,y.xyz)<.006)) &&
                                       wfRand(pick)<balance) {
                                        V tau; F knots;
                                        studioTick(size,i,V(0,0,1));
                                        if(wfVisible(x.xyz+nx*1e-5,wi,dx-4e-5,studioBase,-1.0,tau,knots) &&
                                           min(tau.x,min(tau.y,tau.z))>.999) {
                                            studioTick(size,i,V(0,0,4096));
                                            wfAdd(size,i,selected.xyz*(reservoir.w*qx/(qy*selected.w*wfNorm)),bounce,0.0);
                                            wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
                                            live=false;
                                        }
                                    }
                                }
                            }
                        }
                    }
                } else if((wfResearch()&2162688u)==65536u && sampleNo%2u!=0u) {
                    F selected=wfLoad(j+8u*size);
                    F reservoir=wfLoad(j+4u*size);
                    if(selected.w>3.0 && reservoir.w>0.0) {
                        wfAdd(size,i,selected.xyz*(reservoir.w/(selected.w*wfNorm)),bounce,0.0);
                        wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
                        live=false;
                    }
                }
                if(live && (wfResearch()&131072u)!=0u && !studioCold(size,i,1u)) {
                    studioTick(size,i,V(0,1,0));
                    uint model=j;
                    if((wfResearch()&1048576u)!=0u) {
                        F anchor=wfLoad(j+11u*size);
                        uint owner=studioFind(size,studioCell(anchor.xyz,32.0,bits(anchor.w),size),1u);
                        if(owner>0u) {
                            uint other=wfHistory(size,owner-1u);
                            F q=wfLoad(other+11u*size);
                            F a=wfLoad(j+12u*size), b=wfLoad(other+12u*size);
                            if(bits(q.w)==bits(anchor.w) && distance(q.xyz,anchor.xyz)<.025 &&
                               dot(wfNormal(bits(a.x)),wfNormal(bits(b.x)))>.99 && abs(a.w-b.w)<.025 &&
                               studioBias(wfLoad(other+5u*size)).w>=6.0) model=other;
                        }
                    }
                    F params16=wfLoad(model+5u*size), bias=studioBias(params16), slope=studioSlope(params16);
                    if(bias.w>=6.0 && slope.w<.0001 && sampleNo%4u!=0u) {
                        F weights=F(0,0,0,0);
                        if((wfResearch()&1048576u)!=0u) weights=wfLoad(model+12u*size);
                        V prediction=max(V(0,0,0),bias.xyz+studioHidden(proposal.xyz,weights)*slope.xyz);
                        studioTick(size,i,V(0,4096,0));
                        wfAdd(size,i,prediction/wfNorm,bounce,0.0);
                        wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
                        live=false;
                    }
                }
                if(live) wfStore(j+3u*size,F(wfLoad(i).xyz,1));
            }
        }
#if !defined(WF_DX) || WF_ROUTE==11 || WF_ROUTE==12
        if((WF_ROUTE==11 || WF_ROUTE==12) && bounce>0u && !worldQueue) {
            // Keep the pixel ID (including its RNG state) attached to the ray.
            // Route 12 accounts for the cost of compaction without binning.
            uint quadrant=0u, prior=0u;
            if(WF_ROUTE==11 && live) {
                V ray=wfDirection(size,i).xyz;
                quadrant=(ray.x<0.0 ? 1u : 0u)|(ray.z<0.0 ? 2u : 0u);
            }
            if(lane==0u) wfCounts=0u;
            WF_SYNC;
            uint shift=8u*quadrant;
            if(live) { WF_ADD(wfCounts,1u<<shift,prior); }
            WF_SYNC;
            uint cumulative=wfCounts*0x01010101u;
            if(live) {
                uint slot=((prior>>shift)&255u)+(((cumulative<<8u)>>shift)&255u);
                wfSecondary[slot]=i;
            }
            WF_SYNC;
            live=lane<(cumulative>>24u);
            if(live) i=wfSecondary[lane];
        }
#endif
#ifdef WF_SM
        wfRecordSM(0u,live);
#endif
        F o=F(0,0,0,0), d=F(0,0,0,0), hit=F(0,0,0,0), attr=F(0,0,0,0);
        if(live) {
            o=((WF_ROUTE==11 || WF_ROUTE==12) && bounce>0u && !worldQueue)
                ? wfLoad(wfRaySlot(size,i,0u)) : inputOrigin;
            d=(bounce==0u ? wfLoad(wfRaySlot(size,i,1u)) : wfDirection(size,i));
            if(bounce>=2u && (options&4194304u)!=0u) {
                uint a=earBase(size,i);
                if(compactEar()) {
                    F st=wfLoad(a);
                    if(bounce==2u) st.w=signalY(wfLoad(i).xyz);
                    st.z+=256.0;
                    wfStore(a,st);
                } else {
                    F obs=wfLoad(a+size);
                    if(bounce==2u) obs=F(wfLoad(i).xyz,0.0);
                    obs.w+=1.0;
                    wfStore(a+size,obs);
                }
            }
#ifdef WF_SKIP_GI
#ifdef WF_TILE_GI
            if(bounce==1u || bounce==2u) {
#else
            if(bounce==1u) {
#endif
#ifdef WF_THIN_GI
                capturePrefix(i,samples);
#else
                uint a=reuseBase(size,i)+2u*size;
                if(wfLoad(a).w==-float(sampleNo+1u))
                    wfStore(a,F(wfLoad(i).xyz,float(sampleNo+1u)));
#endif
            }
#endif
            wfCountRay(size,i,bounce==0u ? V(1,0,0) : V(0,1,0));
            live=wfIntersect(o.xyz,d.xyz,hit,attr,bin);
            if(studio) live=wfPassEmitters(live,o.xyz,d.xyz,bounce,hit,attr,bin);
#ifdef WF_REFLECT_CLEAR
            if(studio && bounce>0u && (d.w==0.0 || d.w==2.0)) {
                for(uint layer=0u;live && bin==3u && layer<8u;++layer) {
#ifdef WF_DX
                    Material pane=materials[bits(attr.z)];
                    if(pane.kind!=2u || pane.alpha>=0.0) break;
#else
                    MaterialData pane=sceneMaterial(bits(attr.z));
                    if(pane.kind!=4u || pane.emission.w>=0.0) break;
#endif
                    float advance=hit.w+1e-5;
                    live=wfIntersect(o.xyz+advance*d.xyz,d.xyz,hit,attr,bin);
                    if(live) hit.w+=advance;
                }
            }
#endif
            if(WF_ROUTE==36) {
                F h2,a2; uint k2;
                bool other=wfNativeMasked(2u,o.xyz,d.xyz,1e30,false,0.0,-1.0,h2,a2,k2);
                if(live!=other || (live && (bits(attr.w)!=bits(a2.w) || hit.w!=h2.w)))
                    wfCompare(size,i,sampleNo,bounce,0u,live ? float(bits(attr.w)) : -1.0,other ? float(bits(a2.w)) : -1.0);
            }
#ifdef WF_SPATIAL_GI
        }
        if(bounce==1u)
            giResample(size,lane,i,sampleNo,studioBase,live && bin==0u,o,d,hit,attr);
        if(o.w>0.0) {
#endif
            if(live) {
                if(adaptive && step==0u && sampleNo==0u) wfStore((wfBasePlanes()+2u)*size+i,hit);
#ifdef WF_DELTA_PATH
                if(bin==3u && wfDeltaPath(size,i,bounce,sampleNo,last,o,d,hit,attr)) live=false;
                else
#endif
                {
                    if(compressed && bounce!=0u) hit.xyz=V(floats(wfOct(hit.xyz)),0,0);
                    wfStore(4u*size+i,hit);
                    wfStore(5u*size+i,attr);
                }
            } else {
                wfAdd(size,i,(bounce==0u ? F(1,1,1,0) : wfThroughput(size,i)).xyz*wfSky(i,d.xyz)/wfNorm,bounce,0.0);
                wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
            }
        }
    } else {
#ifdef WF_TEST_SPLIT
        // Read immutable per-pixel class tags. Each material PSO owns
        // disjoint pixels, even when the previous one wrote a shadow ray.
        if(live) live=wfIndex(6u*size+i,phase==2u ? 1u : 0u)==
            (uint(WF_PHASE)==3u ? 2u : 1u);
#else
        if(!worldQueue) {
            // Shadow workers can consume half a queue or two independent queues.
            uint tile=phase==2u ? i&~63u : base;
            if(tile>=size) return;
            if(words) {
                uint src=phase-1u;
                if(i>=size) {
                    if(phase==2u) return;
                    live=false;
                } else {
                    uint word=wfIndex(6u*size+i,src);
                    live=wfCompactWord(uint(WF_ROUTE),src) ? (i-tile)<(wfIndex(6u*size+tile,src)>>6u) : word!=0u;
                    if(live) i=tile+(word&63u);
                }
            } else {
            uint queued=bits(wfLoad(6u*size+tile).y);
            if(WF_ROUTE==53 && queued==0u && i<size && phase==1u) wfEnqueue(size,i,3u,0u);
            if(queued==0u) return;
            live=(i-tile)<queued;
            if(live && queued!=65u) i=bits(wfLoad(6u*size+i).x);
            }
        }
#endif
#ifdef WF_SM
        wfRecordSM(phase,live);
#endif
        if(phase==2u) {
            if(live) {
                F o=wfLoad(4u*size+i);
#ifdef WF_EARLY_WEIGHT
                // Independent float4 load. The compiler may still sink it past traversal.
                F earlyWeight=wfLoad(weightSlot+i);
#endif
                V attenuation;
                V direction=wfLoad(5u*size+i).xyz;
                if(visMode>=5u && studio) {
                    F flux=wfLoad(weightSlot+i);
                    float ticket=wfLoad(5u*size+i).w;
                    V tr=wfNativeShadow(o.xyz,direction,o.w,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                    V lit=wfLimitStudio(tr*flux.xyz,studioBase,studio,bounce,wfNorm,true);
                    if(bounce==0u && temporalLamp(visMode)) {
                        // A decaying per-pixel champion. Feedback is from a
                        // completed shadow query, never the current proposal.
                        uint addr=wfHistory(size,i)+size;
                        F old=wfLoad(addr);
                        float score=dot(lit,V(.2126,.7152,.0722))*wfNorm;
                        float retained=old.y*(ticket==old.x ? .5 : .875);
                        bool replaceLamp=score>retained;
                        F nextLamp=replaceLamp ? F(ticket,score,0,0) : F(old.x,retained,0,0);
                        if(visMode==9u || visMode>=12u) {
                            // Decayed visible and tested counts stay with the lamp.
                            if(nextLamp.x==old.x) nextLamp.zw=.9375*old.zw;
                            if(ticket==nextLamp.x) {
                                nextLamp.z+=max(tr.x,max(tr.y,tr.z))>0.0 ? 1.0 : 0.0;
                                nextLamp.w+=1.0;
                            }
                        }
                        wfStore(addr,nextLamp);
                    }
                    if(max(tr.x,max(tr.y,tr.z))>0.0)
                        wfAdd(size,i,ticket<0.0 ? (fastTicket(visMode)?4.0:2.0)*lit : flux.w*lit,bounce,0.0);
                    return;
                }
                if(visMode!=0u && studio) {
                    // Pixel-private within a static sample batch. No quantized
                    // key ever certifies visibility. Signed limit encodes a
                    // fully clear prefix (+) or a blocked suffix (-).
                    uint row=wfHistory(size,i)+size;
                    bool exact=(visMode&1u)!=0u;
                    bool count=(studioRawWord()&8388608u)!=0u;
                    uint counter=row+(exact?2u:1u)*size;
                    F prev=wfLoad(row), flux=wfLoad(weightSlot+i);
                    if(count) wfAcc(counter,V(1,0,0));
                    if(exact && prev.w!=0.0 && bits(prev.x)==bits(o.x) && bits(prev.y)==bits(o.y) && bits(prev.z)==bits(o.z)) {
                        V old=wfLoad(row+size).xyz;
                        if(bits(old.x)==bits(direction.x) && bits(old.y)==bits(direction.y) && bits(old.z)==bits(direction.z) &&
                           (prev.w>0.0 ? o.w<=prev.w : o.w>=-prev.w)) {
                            if(count) wfAcc(counter,V(0,1,0));
                            if(prev.w>0.0) wfAdd(size,i,wfLimitStudio(flux.xyz,studioBase,studio,bounce,wfNorm,true),bounce,flux.w);
                            return;
                        }
                    }
                    float inv=1.0;
                    V estimate=V(0,0,0);
                    if((visMode&2u)!=0u && prev.w!=0.0 && bounce>0u &&
                       max(flux.x,max(flux.y,flux.z))*wfNorm<.04) {
                        // Restrict positive predictions to similar directions.
                        // The previous segment is a proposal, not a proof.
                        V prior=exact ? wfLoad(row+size).xyz : prev.xyz;
                        bool predictClear=prev.w>0.0 && dot(prior,direction)>.95 && o.w<=prev.w;
                        if(predictClear || prev.w<0.0) {
                            if(predictClear) estimate=wfLimitStudio(flux.xyz,studioBase,studio,bounce,wfNorm,true);
                            uint coin=wfSeed(i)^sampleNo*0xe643a473u^bounce*0x1b873593u^0x83d2e39bu;
                            if(wfRand(coin)<.5) {
                                if(count) wfAcc(counter,V(0,0,1));
                                if(predictClear) wfAdd(size,i,estimate,bounce,flux.w);
                                return;
                            }
                            inv=2.0;
                        }
                    }
                    F bounds;
                    bool clearRay=wfVisible(o.xyz,direction,o.w,studioBase,wfFiberThreshold(i,sampleNo,bounce),attenuation,bounds);
                    bool full=attenuation.x==1.0 && attenuation.y==1.0 && attenuation.z==1.0;
                    wfStore(row,F(exact ? o.xyz : direction,clearRay ? (full?o.w:0.0) : -o.w));
                    if(exact) wfStore(row+size,F(direction,0));
                    // Signed residual after the original nonlinear limiter.
                    if(clearRay || inv!=1.0) {
                        V actual=clearRay ? wfLimitStudio(attenuation*flux.xyz,studioBase,studio,bounce,wfNorm,true) : V(0,0,0);
                        wfAdd(size,i,inv*actual-estimate,bounce,flux.w);
                    }
                    return;
                }
                #ifdef WF_DX
                if(WF_ROUTE>=19 && WF_ROUTE<=55) {
#else
                if(WF_ROUTE>=19 && WF_ROUTE<=50) {
#endif
                    F flux=wfLoad(weightSlot+i);
                    V tr=V(1,1,1);
                    bool reused=false;
                    uint row=wfHistory(size,i)+size;
                    V emitter=o.xyz+direction*o.w;
                    if(WF_ROUTE==19 || WF_ROUTE==20) {
                        F anchor=wfLoad(row);
                        if(anchor.w>0.0) {
                            F ray=wfLoad(row+size);
                            if(WF_ROUTE==19) {
                                // Only identical segments, never a quantized visibility decision.
                                reused=anchor.w==o.w && anchor.x==o.x && anchor.y==o.y && anchor.z==o.z && ray.x==direction.x && ray.y==direction.y && ray.z==direction.z;
                                if(reused) tr=V(ray.w,ray.w,ray.w);
                            } else {
                                F z=wfLoad(row+2u*size);
                                // Sparse two-knot light-space map, private per path lane.
                                // No extrapolation beyond the tested receiver or through the bundle.
                                reused=o.w<=anchor.w && distance(emitter,anchor.xyz)<.002 &&
                                    distance(direction,ray.xyz)*o.w<.001 && (o.w<z.x-.001 || o.w>z.y+.001);
                                if(reused && o.w>z.y) tr=V(ray.w,ray.w,ray.w);
                            }
                        }
                    }
                    bool sharedHair=WF_ROUTE==25 || WF_ROUTE==26 || WF_ROUTE==29 || (WF_ROUTE>=31 && WF_ROUTE<=33);
                    bool directCell=WF_ROUTE==31 || WF_ROUTE==33;
                    if(sharedHair && bounce>0u) {
                        float probes=0.0;
                        for(uint level=directCell ? 1u : 0u;level<(WF_ROUTE==25 ? 1u : 2u);++level) {
                            probes+=1.0;
                            uint owner=fiberOwner(size,fiberCell(emitter,direction,size,level),level);
                            if(owner==0u) continue;
                            uint entry=wfHistory(size,owner-1u)+size;
                            F lightPoint=wfLoad(entry), beam=wfLoad(entry+size);
                            float radius=level==0u ? .001 : .002;
                            if(o.w>lightPoint.w || distance(lightPoint.xyz,emitter)>radius ||
                               distance(beam.xyz,direction)*o.w>radius) continue;
                            F knots=wfLoad(entry+2u*size);
                            if(o.w<knots.x-radius) tr=V(1,1,1);
                            else if(o.w>knots.y+radius) tr=V(beam.w,beam.w,beam.w);
                            else if(WF_ROUTE!=25 && knots.y-knots.x>4.0*radius) {
                                // Beer attenuation inside the estimated uniform bundle.
                                float t=exp(-knots.z*clamp(o.w-knots.x,0.0,knots.y-knots.x));
                                tr=V(t,t,t);
                            } else continue;
                            reused=true;
                            break;
                        }
                        if(WF_ROUTE==32 || WF_ROUTE==33)
                            wfAcc(wfHistory(size,i)+5u*size,V(1.0,probes,reused ? 1.0 : 0.0));
                    }
                    if(!reused) {
                        F nearHit,farHit; uint slot;
                        float commonT=(wfFlags()&4096u)!=0u ? .909*wfLoad(studioBase+1023u).y : 0.0;
                        // T=exp(-tau). Only stop for a known contractive achromatic medium.
                        float cutoff=WF_ROUTE==21 || WF_ROUTE==23 ? 1.0/65536.0 : WF_ROUTE==22 ? 1.0/1024.0 : -1.0;
                        if(WF_ROUTE==27 || WF_ROUTE==28 || WF_ROUTE==29 || WF_ROUTE==34 || WF_ROUTE==38 || WF_ROUTE==41 || WF_ROUTE==45 || WF_ROUTE==49 || WF_ROUTE>=51) {
                            // Budget per channel of the pre-filter sample. wfAdd receives
                            // normalized energy; Welford multiplies by samples at retirement.
                            V energy=abs(flux.xyz);
                            float peak=max(energy.x,max(energy.y,energy.z));
                            cutoff=min(.001,1e-6/(max(peak,1e-20)*float(samples)*float(wfDepth())));
                        }
                        if(WF_ROUTE==24 || WF_ROUTE==28 || WF_ROUTE==29 || WF_ROUTE==34 || WF_ROUTE==38 || WF_ROUTE==41 || WF_ROUTE==45 || WF_ROUTE==49 || WF_ROUTE>=51) {
                            // Limit the omitted addend to < 1/4 ULP of both FP32 sums.
                            // A zero channel forces traversal down to zero transmittance.
                            V budget=abs(wfLoad(i).xyz);
                            if(bounce>0u) budget=min(budget,abs(wfLoad(wfHistory(size,i)).xyz));
                            V bound=(budget*(1.0/67108864.0))/max(abs(flux.xyz),V(1e-20,1e-20,1e-20));
                            float rounded=min(.001,min(bound.x,min(bound.y,bound.z)));
                            if(WF_ROUTE==24) cutoff=rounded;
                            else {
                                F prior=wfLoad(wfBasePlanes()*size+i);
                                F moment=wfLoad((wfBasePlanes()+1u)*size+i);
                                // Protect the first variance estimate and both quiet checks,
                                // including the approach to the 0.18 convergence threshold.
                                float lim=.18*max(.02,length(prior.xyz));
                                float boundary=prior.w*(prior.w-1.0)*lim*lim;
                                if(sampleNo==0u || prior.w<5.0 || moment.w>0.0 ||
                                   dot(moment.xyz,V(1,1,1))<=1.5*boundary)
                                    cutoff=min(cutoff,rounded);
                            }
                        }
                        // Interval for remaining RGB is [0, abs(flux)*T]. Refine at
                        // unstable samples instead of interpolating across visibility jumps.
                        if(WF_ROUTE==43 || WF_ROUTE==44 || WF_ROUTE==47 || WF_ROUTE==48) {
                            V energy=abs(flux.xyz);
                            float peak=max(energy.x,max(energy.y,energy.z));
                            F prior=wfLoad(wfBasePlanes()*size+i);
                            F moment=wfLoad((wfBasePlanes()+1u)*size+i);
                            float lim=.18*max(.02,length(prior.xyz));
                            float boundary=prior.w*(prior.w-1.0)*lim*lim;
                            bool refine=prior.w<5.0 || moment.w>0.0 ||
                                dot(moment.xyz,V(1,1,1))<=1.5*boundary;
                            float eps=WF_ROUTE>=47 ? .0001 : .000001;
                            cutoff=eps/(max(peak,1e-20)*float(samples)*float(wfDepth()));
                            if(refine) {
                                V sums=abs(wfLoad(i).xyz);
                                if(bounce>0u) sums=min(sums,abs(wfLoad(wfHistory(size,i)).xyz));
                                V cap=sums*(1.0/67108864.0)/max(energy,V(1e-20,1e-20,1e-20));
                                cutoff=min(cutoff,min(cap.x,min(cap.y,cap.z)));
                            }
                            if(cutoff>=1.0 && commonT>0.0 && commonT<1.0) {
                                if(WF_ROUTE==44 || WF_ROUTE==48) wfAcc(wfHistory(size,i)+5u*size,V(0,0,1));
                                return;
                            }
                        }
                        if(commonT<=0.0 || commonT>=1.0) cutoff=-1.0;
                        bool blocked=wfNative(o.xyz,direction,o.w,true,commonT,cutoff,nearHit,farHit,slot);
                        if(WF_ROUTE==44 || WF_ROUTE==45 || WF_ROUTE==46 || WF_ROUTE==48)
                            wfAcc(wfHistory(size,i)+5u*size,V(farHit.x,1,0));
                        if((WF_ROUTE==39 || WF_ROUTE==42)) wfAcc(wfHistory(size,i)+5u*size,farHit.xyz);
                        if(WF_ROUTE==36) {
                            F h2,a2; uint k2;
                            bool other=wfNativeMasked(2u,o.xyz,direction,o.w,true,commonT,cutoff,h2,a2,k2);
                            if(blocked!=other || (!blocked && (slot!=k2 || farHit.x!=a2.x)))
                                wfCompare(size,i,sampleNo,bounce,blocked!=other ? 3u : (slot!=k2 && farHit.x==a2.x ? 2u : 1u),farHit.x,a2.x);
                        }
                        if(blocked) return;
                        tr=nearHit.xyz;
                        if(sharedHair && bounce==0u && tr.x>0.0 && tr.x<1.0 && tr.x==tr.y && tr.x==tr.z) {
                            float span=farHit.w-nearHit.w;
                            float density=WF_ROUTE==25 ? 0.0 : -log(tr.x)/max(span,1e-7);
                            wfStore(row,F(emitter,o.w));
                            wfStore(row+size,F(direction,tr.x));
                            wfStore(row+2u*size,F(o.w-farHit.w,o.w-nearHit.w,density,0));
                            if(!directCell) fiberPublish(size,fiberCell(emitter,direction,size,0u),0u,i);
                            if(WF_ROUTE!=25) fiberPublish(size,fiberCell(emitter,direction,size,1u),1u,i);
                        }
                        if((WF_ROUTE==19 || WF_ROUTE==20) && tr.x<1.0 && tr.x==tr.y && tr.x==tr.z) {
                            wfStore(row,F(WF_ROUTE==19 ? o.xyz : emitter,o.w));
                            wfStore(row+size,F(direction,tr.x));
                            if(WF_ROUTE==20) wfStore(row+2u*size,F(o.w-farHit.w,o.w-nearHit.w,0,0));
                        }
                    }
                    wfAdd(size,i,tr*flux.xyz,bounce,flux.w);
                    return;
                }
                if(WF_ROUTE>=6 && WF_ROUTE<=8) {
                    F energy=wfLoad(weightSlot+i);
                    V tr=wfNativeShadow(o.xyz,direction,o.w,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                    if(max(tr.x,max(tr.y,tr.z))>0.0) wfAdd(size,i,tr*energy.xyz,bounce,energy.w);
                    return;
                }
                bool lightMap=(wfResearch()&524288u)!=0u;
                bool stopped=lightMap && studioCold(size,i,0u);
                bool deep=!stopped && (wfResearch()&16384u)!=0u && bounce==0u;
                V source=o.xyz+direction*o.w;
                uint key=0u;
                if(lightMap && !stopped) key=studioCell(source,250.0,wfOct(-direction)&0xff80ff80u,size);
                uint j=wfHistory(size,i);
                bool visible=false;
                // Sparse receiver-side deep shadow sample. Reuse only a
                // translucent segment with close endpoints, never a black occluder.
                if(lightMap && !stopped && bounce>0u) {
                    studioTick(size,i,V(1,0,0));
                    uint owner=studioFind(size,key,0u);
                    if(owner!=0u) {
                        uint row=wfHistory(size,owner-1u);
                        F emitter=wfLoad(row), segment=wfLoad(row+size), knots=wfLoad(row+7u*size);
                        // Depth measured from sampled emitter. Reject the interior
                        // of the bundle and the unobserved far side of the receiver.
                        if(distance(emitter.xyz,source)<.002 && distance(segment.xyz,direction)*o.w<.001 &&
                           o.w<=knots.z && (o.w<knots.x-.001 || o.w>knots.y+.001)) {
                            studioTick(size,i,V(4096,0,0));
                            float tr=o.w<knots.x ? 1.0 : segment.w;
                            attenuation=V(tr,tr,tr);
                            visible=true;
                        }
                    }
                }
                if(deep && !lightMap) {
                    F origin=wfLoad(j);
                    if(origin.w>0.0 && distance(origin.xyz,o.xyz)<.001) {
                        F segment=wfLoad(j+size);
                        F depths=wfLoad(j+7u*size);
                        // Two depth knots. Never interpolate inside the hair bundle.
                        visible=o.w<=depths.z && distance(segment.xyz,direction)*o.w<.001 &&
                            (o.w<depths.x-.001 || o.w>depths.y+.001);
                        float tau=o.w<depths.x ? 1.0 : segment.w;
                        attenuation=V(tau,tau,tau);
                    }
                }
                if(!visible) {
                    wfCountRay(size,i,V(0,0,1));
#ifdef WF_DI_COUNT
                    wfAcc(i,V(0,1,0));
#endif
                    F knots;
#ifdef WF_SHADOW_AUDIT
#ifdef WF_S8_ALL
                    {
#else
                    if(bounce==0u) {
#endif
#ifdef WF_S8_QUEUE
                        if(splitShadow) {
                            bool hit=false;
                            if(auxRay) hit=wfBlocker8(size,samples,o.xyz,direction,o.w);
                            wfAcc(i,V(1.0,auxRay?1.0:0.0,hit?1.0:0.0));
                        } else {
                            bool hit=wfRegionalBlocker(size,samples,sampleNo,i,o.xyz,direction,o.w);
                            wfAcc(i,V(1.0,0.0,hit?1.0:0.0));
                        }
#elif defined(WF_S8_REGION)
                        bool blocked=wfRegionalBlocker(size,samples,sampleNo,i,o.xyz,direction,o.w);
                        wfAcc(i,V(1.0,0.0,blocked?1.0:0.0));
#else
                        bool blocked=wfBlocker8(size,samples,o.xyz,direction,o.w);
                        bool wrong=blocked && wfProxyVisible(o.xyz,direction,o.w);
                        wfAcc(i,V(1.0,blocked?1.0:0.0,wrong?1.0:0.0));
#endif
                    }
                    return;
#elif defined(WF_SHADOW8)
#ifdef WF_S8_QUEUE
                    bool auxBlocked=false;
                    if(bounce==0u) {
                        if(!splitShadow) auxBlocked=wfRegionalBlocker(size,samples,sampleNo,i,o.xyz,direction,o.w);
                        else if(auxRay) auxBlocked=wfBlocker8(size,samples,o.xyz,direction,o.w);
                    }
                    if(auxBlocked) {
#elif defined(WF_S8_REGION)
                    if(bounce==0u && wfRegionalBlocker(size,samples,sampleNo,i,o.xyz,direction,o.w)) {
#else
#ifdef WF_S8_ALL
                    if(wfBlocker8(size,samples,o.xyz,direction,o.w)) {
#else
                    if(bounce==0u && wfBlocker8(size,samples,o.xyz,direction,o.w)) {
#endif
#endif
                        visible=false; attenuation=V(0,0,0); knots=F(0,0,0,0);
                    } else
#endif
                    visible=wfVisible(o.xyz,direction,o.w,studioBase,wfFiberThreshold(i,sampleNo,bounce),attenuation,knots);
                    if(deep && visible && attenuation.x<1.0 && attenuation.x==attenuation.y && attenuation.x==attenuation.z) {
                        if(lightMap) {
                            knots.xy=V(o.w,o.w,0).xy-knots.yx;
                            studioPublish(size,key,0u,i);
                        }
                        wfStore(j,F(lightMap ? source : o.xyz,1));
                        wfStore(j+size,F(direction,attenuation.x));
                        wfStore(j+7u*size,knots);
                    }
                }
#ifdef WF_MOVING_SHADE
#ifdef WF_FRAME_PAIR
                float flagFrame=float(sampleNo/2u);
#else
#ifdef WF_FLAG_PREVIOUS
                float flagFrame=8.0;
#else
                float flagFrame=9.0;
#endif
#endif
                bool flagNow=wfFlagHit(o.xyz,direction,o.w,flagFrame);
                visible=visible && !flagNow;
#endif
#ifdef WF_SHADOW_FILTER
                if(bounce==0u) {
#ifdef WF_FLAG_REJECT
                    // Reject changed visibility even when receiver depth stays constant.
                    bool changed=flagNow!=wfFlagHit(o.xyz,direction,o.w,flagFrame-1.0);
                    if(changed) {
                        if(visible) wfAdd(size,i,wfLoad(weightSlot+i).xyz,bounce,0.0);
                        return;
                    }
#endif
#ifdef WF_FLAG_FLOW
#ifdef WF_FLAG_CONFIDENCE
                    // Do not leak prior light through a current opaque flag hit.
                    if(flagNow) return;
#endif
                    float previousX=0.0;
                    if(flagNow || wfFlagHit(o.xyz,direction,o.w,flagFrame-1.0)) {
                        // Project blocker displacement away from the sampled light
                        // onto the local receiver plane parallel to X.
                        float fraction=(1.55-o.y)/(direction.y*o.w);
                        uint axis=(uint(wfLoad(5u*size+i).w)>>1u)&3u;
                        if(axis==0u || fraction>=0.95) {
                            if(visible) wfAdd(size,i,wfLoad(weightSlot+i).xyz,bounce,0.0);
                            return;
                        }
                        previousX=-0.09/(1.0-fraction);
                    }
#endif
                    float visibility=wfShadowHistory(size,samples,sampleNo,i,o.xyz,uint(wfLoad(5u*size+i).w),visible ? 1.0 : 0.0
#ifdef WF_FLAG_FLOW
                        ,previousX
#endif
                    );
                    wfAdd(size,i,visibility*wfLoad(weightSlot+i).xyz,bounce,0.0);
                    return;
                }
#endif
                if(visible) {
#ifdef WF_LIGHT_LAYERS
                    wfLayerAdd(size,i,uint(wfLoad(weightSlot+i).w),bounce,wfLimitStudio(attenuation*wfLoad(weightSlot+i).xyz,studioBase,studio,bounce,wfNorm,true));
#endif
#ifdef WF_EARLY_WEIGHT
                    wfAdd(size,i,wfLimitStudio(attenuation*earlyWeight.xyz,studioBase,studio,bounce,wfNorm,true),bounce,earlyWeight.w);
#else
                    wfAdd(size,i,wfLimitStudio(attenuation*wfLoad(weightSlot+i).xyz,studioBase,studio,bounce,wfNorm,true),bounce,wfLoad(weightSlot+i).w);
#endif
                }
            }
            return;
        }
#if !defined(WF_DX) || WF_ROUTE==1 || WF_ROUTE==9 || WF_ROUTE==10
        if((WF_ROUTE==1 || WF_ROUTE==9 || WF_ROUTE==10) && studio) {
            F header=wfLoad(studioBase);
            if(header.w>0.0 && lane<min(uint(WF_TOP_WORDS),6u*(uint(header.x)-1u)))
                wfTop[lane]=wfLoad(studioBase+1u+4u*uint(header.x)+lane);
            WF_SYNC;
        }
#endif
#ifdef WF_TEST_CDF
        if(lane==0u && studio) {
            float count=wfLoad(studioBase).x;
            float sun=count>=7.0 ? wfLoad(studioBase+26u).w : 0.0;
            wfGlossPmf=F(sun,.875+.125*count,.875,count);
        }
        WF_SYNC;
#endif
        // Local queues overwrite their input. Global streams use disjoint words.
        if(!stream && !words) {
#ifdef WF_DX
        AllMemoryBarrierWithGroupSync();
#else
        memoryBarrierBuffer(); barrier();
#endif
        }
        if(live) {
            F d=(bounce==0u ? wfLoad(wfRaySlot(size,i,1u)) : wfDirection(size,i));
            F hit=wfLoad(4u*size+i),attr=wfLoad(5u*size+i);
            if(compressed && bounce!=0u) hit.xyz=wfNormal(bits(hit.x));
            V p=V(0,0,0),beta=V(0,0,0);
            if(WF_ROUTE!=16) {
                p=wfLoad(wfRaySlot(size,i,0u)).xyz+hit.w*d.xyz;
                beta=(bounce==0u ? F(1,1,1,0) : wfThroughput(size,i)).xyz;
            }
            V n=dot(hit.xyz,d.xyz)<0.0 ? hit.xyz : -hit.xyz;
#ifdef WF_DI_RETRY
            uint seed=wfSeed(i)+randomDI*0x9e3779b9u+bounce*0x85ebca6bu+0x31415926u;
#else
            uint seed=wfSeed(i)+sampleNo*0x9e3779b9u+bounce*0x85ebca6bu+0x31415926u;
#ifdef WF_DI_HOLDOUT
            seed+=4096u*0x9e3779b9u;
#endif
#endif
            uint kind;
            float ior;
            V axis;
            uint finish;
            float rough;
            V glow,transmission;
            float skin,metal;
#if WF_LANES==4
            matVisits=float2(1,WaveGetLaneIndex()==wfLeader(WaveMatch(bits(attr.z))) ? 1 : 0);
#endif
            V geometric=n;
            V tint=wfSurface(attr,d.xyz,n,axis,finish,rough,kind,ior,glow,skin,metal,transmission);
#ifdef WF_TEST_SPLIT
            // Native surface bins 0..2 all use the non-delta BSDF.
            if(uint(WF_PHASE)==1u) kind=0u;
#endif
#ifndef WF_EMISSION_NO_HISTORY
            if(studio && bounce==1u && wfResearch()==0u)
                wfEmissionFeedback(studioBase,size,i,sampleNo,d.xyz,hit.w,glow);
#endif
#ifdef WF_LIGHT_LAYERS
            // First camera hit. Misses retain the clear value from wfUpdate.
            if(bounce==0u && sampleNo==0u) {
                uint guide=wfHistory(size,i)+(wfLayerCount(size)+2u)*size;
                wfStore(guide,F(clamp(tint,V(0,0,0),V(1,1,1)),0));
                wfStore(guide+size,F(n,0));
            }
#endif
#ifdef WF_ALBEDO_GUIDE
            // Follow mirror and glass segments to the first textured surface.
            // Keep the flag outside RGB so transport and the random stream
            // remain unchanged, even on black albedo.
            if(kind==0u && (studioWord()&1048576u)!=0u) {
                F sampleValue=wfLoad(i);
                if(sampleValue.w==0.0) {
                    sampleValue.w=1.0+clamp(dot(tint,V(.2126,.7152,.0722)),0.0,1.0);
                    wfStore(i,sampleValue);
                }
            }
#endif
            if(WF_ROUTE==16) {
                // Neither the hit position nor throughput is needed by wfSurface.
                p=wfLoad(wfRaySlot(size,i,0u)).xyz+hit.w*d.xyz;
                beta=(bounce==0u ? F(1,1,1,0) : wfThroughput(size,i)).xyz;
            }
#ifdef WF_JUNKSHOP
            // Painted markings on the scale are diffuse. Use a soft fill
            // on the recessed dial to retain the original printed texture.
            if(kind==0u && abs(p.y+1.0552)<.0005 && abs(p.x+.13)<.55 && abs(p.z-1.43)<.42) {
                metal=0.0;
                tint=clamp((tint-V(.36,.36,.36))*3.6+V(.30,.30,.30),V(0,0,0),V(1,1,1));
                glow+=tint*V(.40,.35,.31);
            }
            // Polish the meter cover only, retaining the authored Fresnel IOR.
            if(kind==2u && abs(p.y+1.132)<.02 && abs(p.x+.13)<.65 && abs(p.z-1.43)<.5) {
                rough=min(rough,.045);
                axis=n;
            }
#endif
#ifdef WF_PATH_RESERVOIR
            if(bounce==1u && kind==0u && finish==0u && metal<=0.0 && skin<=0.0) {
                uint j=pathRecord(size,i);
                F stored=wfLoad(j+size);
                if(stored.w==-float(sampleNo+1u)) {
                    wfStore(j+size,F(stored.xyz,-stored.w));
                    wfStore(j+2u*size,F(p,floats(wfOct(n))));
                }
            }
#endif
            if(bounce==1u && (wfResearch()&2097152u)!=0u && kind==0u && finish==0u && metal<=0.0 && skin==0.0)
                wfStore(wfHistory(size,i)+14u*size,F(p,floats(wfOct(n))));
            if(finish==4u) {
                if((wfFlags()&3072u)==0u) wfCylinder(bits(attr.w),p,d.xyz,n,axis);
                else {
#ifdef WF_DX
                    axis=normalize(quads[bits(attr.w)].v);
#else
                    TriangleData tube=triangles[bits(attr.w)];
                    axis=normalize(tube.c.xyz-tube.a.xyz);
#endif
                }
            }
            // Choose one lobe with its mixture weight, preserving partial metallic maps.
            V offsetNormal=n;
            if(studio && kind==0u && finish!=4u && bits(attr.w)!=0xffffffffu) {
#ifdef WF_DX
                Quad faceGeom=quads[bits(attr.w)];
                geometric=normalize(cross(faceGeom.u,faceGeom.v));
                if(dot(geometric,d.xyz)>0.0) geometric=-geometric;
                if(!(dot(n,geometric)>0.0)) n=geometric;
#endif
                offsetNormal=geometric;
            }
            float dielectricWeight=1.0, interfaceF=0.0;
            V baseTint=tint;
            if(finish==6u) {
                if(dot(axis,-d.xyz)>.01 && dot(axis,n)>0.0) n=axis;
            } else if(metal>=0.0) {
                uint lobeSeed=seed^0x829e8a45u;
#ifdef WF_TEST_SPECIAL
                // The lobe seed is private and wfRand is strictly below one.
                if(metal==0.0) finish=0u;
                else if(metal==1.0) finish=3u;
                else
#endif
                {
                    float draw;
                    // Random cyclic shift of an odd-stride 256-stratum sequence.
                    // Keep the original mixture probability and throughput.
                    float glossyProbability=metal;
                    if(transmission.z>=1.0 && transmission.x<=-5.0 && metal<.125) {
                        if(transmission.z>=2.0 && metal>0.0)
                            glossyProbability=min(.25,(transmission.z==4.0 ? 16.0 : transmission.z==3.0 ? 8.0 : 4.0)*metal);
                        uint scramble=wfSeed(i)^bounce*0xb5297a4du^(sampleNo>>8u)*0x68e31da4u^0x9216d5d9u;
                        draw=wfRand(scramble)+float((sampleNo*159u)&255u)*(1.0/256.0);
                        draw-=floor(draw);
                    } else draw=wfRand(lobeSeed);
                    finish=draw<glossyProbability ? 3u : 0u;
                    if(glossyProbability!=metal)
                        dielectricWeight=finish==3u ? metal/glossyProbability : (1.0-metal)/(1.0-glossyProbability);
                }
                if(finish==3u) skin=0.0;
                if(transmission.x<=-1.0) {
                    // The lobe probability already accounts for the Mix factor.
                    // A plain Glossy closure has constant color, not metal F0.
                    if(finish==3u) {
                        if(transmission.x<=-5.0) {
                            finish=6u;
                            tint=V(1,1,1)*(-5.0-transmission.x);
                        } else {
                            bool multiGloss=transmission.x<=-3.0;
                            float rho=(multiGloss ? -3.0 : -1.0)-transmission.x;
#ifdef WF_CORRELATED_OPAQUE
                            // Constant-albedo multiscatter approximation. Keep
                            // ordinary GGX and Beckmann closures single-scatter.
                            if(multiGloss)
                                rho/=1.0-rho*wfSmithLoss(rough,sfClamp(dot(n,-d.xyz)));
#endif
                            tint=V(1,1,1)*rho;
                        }
                        metal=-1.0;
                    }
                    transmission.x=0.0;
                }
                if(dot(axis,-d.xyz)>.01 && dot(axis,n)>.0) n=axis;
#ifdef WF_STUDIO_TRANSMISSION
                // Sample transmission only on the non-metallic branch.
                // The glass code squares perceptual roughness itself.
                if(studio && finish==0u && transmission.y>0.0 && wfRand(lobeSeed)<transmission.y) {
                    kind=2u;
                    rough=sqrt(rough);
                    skin=0.0;
                } else
#endif
                if(finish==0u && transmission.x>0.0) {
                    // Split the dielectric base and interface using view Fresnel.
                    // Diffuse attenuation cancels its selection probability.
                    float x=1.0-sfClamp(dot(n,-d.xyz));
                    float f0=transmission.x;
                    // At grazing incidence rough microfacets do not all see the
                    // grazing macro angle. Limit the diffuse attenuation by gloss.
                    float prob=f0+max(0.0,1.0-rough-f0)*x*x*x*x*x;
#ifdef WF_DIRECTIONAL_ALBEDO
                    prob=wfSmithAttenuation(rough,1.0-x,f0);
#endif
                    interfaceF=prob;
#ifdef WF_LOBE_IMPORTANCE
                    // Reprice only the continuation draw. Preserve both lobes
                    // and leave SSS (which can change the hit) untouched.
                    if(skin==0.0 && prob<1.0) {
                        float amplitude=max(tint.x,max(tint.y,tint.z));
                        prob=min(.9,prob/(prob+(1.0-prob)*max(.05,amplitude)));
                    }
#endif
                    if(wfRand(lobeSeed)<prob) {
                        finish=3u;
                        tint=V(f0,f0,f0);
                        dielectricWeight=1.0/prob;
#ifdef WF_LOBE_IMPORTANCE
                    } else if(prob!=interfaceF) {
                        dielectricWeight=(1.0-interfaceF)/(1.0-prob);
#endif
                    }
                }
            }
            if(studio && max(glow.x,max(glow.y,glow.z))>0.0) {
                V emitted=wfLimitStudio(beta*glow,studioBase,studio,max(1u,bounce)-1u,1.0,false)/wfNorm;
                wfAdd(size,i,emitted,bounce,0.0);
#ifdef WF_LIGHT_LAYERS
                wfRecordEmission(size,i,bounce,emitted,d.w);
#endif
            }
            beta*=dielectricWeight;
            if(skin>0.0 && wfRand(seed)<skin) {
                // Local diffusion approximation: reconnect to the same material
                // at a nearby point, rejecting silhouette and back-face crossings.
                // Normalized diffusion: 1/4 short and 3/4 long radial exponential.
                // Reweight the shared proposal by channel-specific diffusion profiles.
                float scale=wfRand(seed)<.25 ? .0012 : .0036;
                float radius=-scale*log(max(1e-6,wfRand(seed)));
                float phi=6.28318530718*wfRand(seed);
                V tangent=normalize(cross(n,abs(n.z)<.99 ? V(0,0,1) : V(0,1,0)));
                V probe=p+n*.015+radius*(tangent*cos(phi)+cross(n,tangent)*sin(phi));
                F h2,a2;
                uint b2;
                if(radius<=.012) wfCountRay(size,i,V(0,1,0));
                if(radius<=.012 && wfIntersect(probe,-n,h2,a2,b2) && bits(a2.z)==bits(attr.z) &&
                   abs(h2.w-.015)<.006 && dot(h2.xyz,n)>.8) {
                    V invD=V(625.0,1.0/.0011,1.0/.0009);
                    V profile=invD*(exp(-radius*invD)+exp((-radius/3.0)*invD));
                    float proposal=(exp(-radius/.0012)+exp(-radius/.0036))/.0012;
                    tint*=profile/proposal;
                    p=probe-n*h2.w;
                    n=h2.xyz;
                }
            }
            bool primarySplit=wfSplit() && bounce==0u;
            bool specular=kind==1u || kind==2u || finish==3u || finish==6u;
            if(primarySplit) {
                uint addr=wfAlbedo(size,i);
                F prior=wfLoad(addr);
                float width=kind!=0u ? 0.0 : finish==0u ? 1.0 : clamp(rough,0.02,1.0);
                F surface=F(clamp(tint,V(.04,.04,.04),V(1,1,1)),width);
                wfStore(addr,prior+(surface-prior)/float(sampleNo+1u));
            }
            live=false;
            // Origin.w is positive while a path is live. Store one plus
            // its diffuse depth only on the dedicated Studio window route.
            float diffuseDepth=0.0, diffuseLimit=-1.0;
#if !defined(WF_SPATIAL_GI) && !defined(WF_RECEIVER_GUIDE)
            if(studio && wfLoad(studioBase).x>=8.0) {
                if(wfLoad(studioBase+10u).w==-1831.0 && wfLoad(studioBase+30u).w==-1832.0) {
                    diffuseLimit=wfLoad(studioBase+31u).w;
                    if(bounce!=0u) diffuseDepth=wfLoad(wfRaySlot(size,i,0u)).w-1.0;
                }
            }
#endif
            // Only terminated paths need to clear the live tag. Survivors
            // publish their origin and diffuse depth in one store below.
#ifdef WF_RECEIVER_GUIDE
            float emitterTag=1.0;
#endif
#ifdef WF_MESH_NEE
            float meshWeight=0.0;
#endif
#if defined(WF_TERMINAL_SELECT) && WF_TERMINAL_SELECT >= 2
            if(studio && last && kind<3u) {
                // Emission has already been accumulated. Leave this lane
                // inactive but participate in the queue barriers below.
            } else
#endif
            if(diffuseLimit>=0.0 && diffuseDepth>diffuseLimit && kind<3u) {
                // A final BSDF connection can hit an emissive mesh, but
                // must not begin a new scattering event or lamp draw.
            } else if(kind>=3u) {
                if(kind==4u) {
                    V meshValue=beta*tint;
#ifdef WF_MESH_NEE
                    // Negative tags encode minus the light weight. Only the
                    // endpoint emission competes, never subsequent scattering.
                    if(bounce==1u && d.w<0.0) meshValue*=1.0+d.w;
#endif
                    V emitted=wfLimitStudio(meshValue,studioBase,studio,max(1u,bounce)-1u,1.0,false);
                    wfAdd(size,i,emitted/wfNorm,bounce,0.0);
#ifdef WF_LIGHT_LAYERS
                    wfRecordEmission(size,i,bounce,emitted/wfNorm,d.w);
#endif
                }
                else if(dot(hit.xyz,d.xyz)<0.0) {
                    float projected;
                    V le=wfEmitter(attr,-d.xyz,projected);
                    float ratio=(bounce==0u ? F(1,1,1,0) : wfThroughput(size,i)).w*float(wfLights())*projected/max(hit.w*hit.w,1e-16);
                    float w=d.w>0.0 ? 1.0 : 1.0-1.0/(1.0+ratio*ratio);
#ifdef WF_DI_GLINT
                    wfAddFrame(size,i,beta*le*(w/wfNorm),bounce,0.0,frameDI,d.w>0.0);
#else
                    wfAdd(size,i,beta*le*(w/wfNorm),bounce,0.0);
#endif
                }
            } else {
                V nextDir, nextSpec=V(0,0,0), nextResponse=V(1,1,1);
                float pdf=0.0;
                V incoming=beta;
                beta*=tint;
                if(kind==0u) {
                    float a=wfRand(seed);
                    float b=wfRand(seed);
                    // Stratify the first indirect direction independently from the lens.
                    if(studio && bounce==0u) {
                        uint giSeed = wfSeed(i)^0x164a28c5u;
                        a=wfRand(giSeed)+float(sampleNo)*.414213562;
                        b=wfRand(giSeed)+float(sampleNo)*.732050808;
                        a-=floor(a); b-=floor(b);
                    }
                    float guide=wfGuide(n,-d.xyz,tint,rough,finish);
                    if(finish==6u) {
                        float tail=max(1e-8,1.0-a);
                        float slope2=-rough*rough*log(tail);
                        V h=wfCosine(n,slope2/(1.0+slope2),b);
                        float vh=dot(-d.xyz,h);
                        // exp(-tan^2/alpha^2) is the sampled tail. Reuse
                        // it rather than reconstructing the half vector.
                        float nh=max(1e-8,dot(n,h));
                        pdf=vh>0.0 ? tail/(12.5663706144*rough*rough*nh*nh*nh*vh) : 0.0;
                        nextDir=reflect(d.xyz,h);
                        float nl=sfClamp(dot(n,nextDir));
                        float nv=sfClamp(dot(n,-d.xyz));
                        beta*=max(0.0,vh)*nl*wfBeckmannMask(nv,rough)*wfBeckmannMask(nl,rough)/max(1e-8,dot(n,h));
                    } else if(finish==3u) {
                        float areaRatio;
                        nextDir=wfGloss(n,-d.xyz,rough,a,b,areaRatio);
                        float nl=sfClamp(dot(n,nextDir));
                        // Separate diagnostic: proposed, below-horizon, valid.
                        if(!last && (wfResearch()&8192u)!=0u && !studioStats() && (options&32768u)!=0u)
                            wfAcc(wfHistory(size,i),nl>0.0 ? V(1,0,1) : V(1,1,0));
                        if(metal>=0.0) beta=incoming*wfMetal(tint,-d.xyz,nextDir,rough,n);
#ifdef WF_CORRELATED_OPAQUE
                        beta*=areaRatio*2.0*nl/wfSmithDenominator(rough,sfClamp(dot(n,-d.xyz)),nl);
#else
                        beta*=areaRatio*2.0*nl/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl));
#endif
                    } else if(finish==1u && (wfFlags()&8u)!=0u) {
                        nextDir=a<guide ? wfCoatSample(n,axis,-d.xyz,wfCoatAlpha(tint,rough),a/guide,b)
                                       : wfCosine(n,(a-guide)/(1.0-guide),b);
                        float pMix=wfMixturePdf(n,axis,-d.xyz,nextDir,tint,finish,rough,guide);
#ifdef WF_TEST_SPECIAL
                        pdf=pMix;
#endif
                        nextResponse=wfResponse(tint,n,axis,-d.xyz,nextDir,finish,rough,transmission,studioBase,nextSpec);
                        beta=incoming*nextResponse
                            *(max(0.0,dot(n,nextDir))/(3.14159265*max(pMix,1e-12)));
                    } else {
                        if(finish==4u)
                            nextDir=a<.7 ? wfCosine(n,a/.7,b) : wfCosine(-n,(a-.7)/.3,b);
                        else nextDir=wfCosine(n,a,b);
                        V albedo=finish==4u ? (a>=.7 ? transmission : tint+.075*transmission*(1.0-tint)) : tint;
                        nextResponse=wfResponse(albedo,n,axis,-d.xyz,nextDir,finish,rough,transmission,studioBase,nextSpec);
                        beta=incoming*nextResponse;
                        if(finish==4u) beta/=a<.7 ? .7 : .3;
                    }
#ifdef WF_TEST_SPECIAL
                    if(finish==0u) pdf=sfClamp(dot(n,nextDir))/3.14159265;
                    else if(finish!=6u && !(finish==1u && (wfFlags()&8u)!=0u))
                        pdf=wfMixturePdf(n,axis,-d.xyz,nextDir,tint,finish,rough,guide);
#else
                    if(finish!=6u) pdf=wfMixturePdf(n,axis,-d.xyz,nextDir,tint,finish,rough,guide);
#endif
#ifdef WF_RECEIVER_GUIDE
                    if(studio && bounce==0u && !last && wfResearch()==0u &&
                       (studioWord()&1048576u)!=0u && wfLoad(studioBase).x>=5.0 &&
                       wfLoad(studioBase+6u).w==-1705.0) {
                        wfReceiverGuide(studioBase,size,i,sampleNo,p,n,-d.xyz,tint,finish,rough,
                            metal,a,b,incoming,nextDir,beta,pdf,emitterTag);
                    } else
#endif
                    if(studio && !last && finish==0u && wfResearch()==0u)
                        wfEmissionGuide(studioBase,uint(wfLoad(studioBase).x),
                            wfSeed(i)^sampleNo*0xa8f13c91u^bounce*0x53dd792bu^0xc32a74e1u,
                            p,n,a,b,bounce==0u ? wfHistory(size,i) : 0u,tint,bounce==0u,false,nextDir,beta,pdf);
#if defined(WF_MESH_NEE) && !defined(WF_REFLECT_CLEAR)
                    if(studio && bounce==0u && !last && finish==0u && wfResearch()==0u &&
                       wfLoad(studioBase).w<0.0 && (wfFlags()&4u)==0u && (sampleNo&3u)==0u) {
                        uint nm=uint(-wfLoad(studioBase).w);
                        uint rng=wfSeed(i)^sampleNo*0xfaf13c91u^0x73346b13u;
                        float ra=wfRand(rng),rb=wfRand(rng);
                        uint tri=wfPickTriangle(studioBase,nm,rng);
                        V delta=wfMeshDraw(tri,p,ra,rb);
                        uint nl=uint(wfLoad(studioBase).x);
                        bool masked=nl>=7u && wfLoad(studioBase+10u).w==-1831.0 &&
                            wfLoad(studioBase+27u).w<=-1048576.0 && wfLoad(studioBase+27u).w>-2097152.0;
                        // Balance against the actual masked continuation PDF.
                        // Other guides use a cosine partition on both sides.
                        float cb=masked ? pdf : max(0.0,dot(n,nextDir))*.318309886;
                        float pm=wfMeshDensity(tri,p,nextDir);
                        meshWeight=pm/max(1e-20,pm+cb);
                        if(dot(n,delta)>0.0) {
                            V wi=normalize(delta);
                            V origin=p+offsetNormal*(dot(offsetNormal,wi)<0.0 ? -1e-5 : 1e-5);
                            F mh,ma;
                            uint mb;
                            wfCountRay(size,i,V(0,0,1));
                            bool found=wfIntersect(origin,wi,mh,ma,mb);
                            if(wfPassEmitters(found,origin,wi,1u,mh,ma,mb) && mb==3u) {
                                V mn=dot(mh.xyz,wi)<0.0 ? mh.xyz : -mh.xyz;
                                V ax,gl,tr;
                                uint finishM,kindM;
                                float roughM,iorM,skinM,metalM;
                                V le=wfSurface(ma,wi,mn,ax,finishM,roughM,kindM,iorM,gl,skinM,metalM,tr);
                                if(kindM==4u) {
                                    float pl=wfMeshDensity(tri,p,wi);
                                    float c=max(0.0,dot(n,wi))*.318309886;
                                    if(pl>0.0) {
                                        float other=c;
                                        if(masked) {
                                            V probe=wi,unused=V(1,1,1);
                                            wfEmissionGuide(studioBase,nl,0u,p,n,0.0,0.0,0u,tint,true,true,probe,unused,other);
                                        }
                                        V light=wfLimitStudio(incoming*tint*le*(c/(pl+other)),studioBase,true,0u,1.0,false)/wfNorm;
                                        wfAdd(size,i,light,1u,0.0);
#ifdef WF_LIGHT_LAYERS
                                        wfRecordEmission(size,i,1u,light,0.0);
#endif
                                    }
                                }
                            }
                        }
                    }
#endif
                    if(bounce==0u && !last && finish==0u && skin==0.0 && (wfResearch()&229376u)!=0u &&
                       ((wfResearch()&4194304u)==0u || (metal<=0.0 && abs(hit.w-wfLoad(studioBase).z)*wfLoad(studioBase).y<.002*hit.w))) {
                        uint j=wfHistory(size,i);
                        F prior=wfLoad(j+4u*size);
                        if((wfResearch()&1048576u)!=0u && !studioCold(size,i,1u)) {
                            F old=wfLoad(j+11u*size), frame=wfLoad(j+12u*size);
                            float rho=dot(tint,V(.2126,.7152,.0722));
                            if(bits(old.w)!=bits(attr.z) || distance(old.xyz,p)>.025 ||
                               dot(wfNormal(bits(frame.x)),n)<.99 || abs(frame.w-rho)>.025) {
                                frame=F(0,0,0,0);
                                wfStore(j+5u*size,F(0,0,0,0));
                            }
                            wfStore(j+11u*size,F(p,attr.z));
                            wfStore(j+12u*size,F(floats(wfOct(n)),frame.yz,rho));
                            studioPublish(size,studioCell(p,32.0,bits(attr.z),size),1u,i);
                        }
                        if((wfResearch()&2097152u)!=0u) {
                            wfStore(j+13u*size,F(p,floats(wfOct(n))));
                            wfStore(j+14u*size,F(0,0,0,0));
                            wfStore(j+6u*size,F(p,attr.z));
                        }
                        if((wfResearch()&65536u)!=0u) {
                            // Identity path shift is approximate inside a small static receiver footprint.
                            F anchor=wfLoad(j+9u*size);
                            if(bits(anchor.w)!=bits(attr.w) || distance(anchor.xyz,p)>.004 || dot(n,prior.xyz)<=0.0) {
                                prior=F(0,0,0,0);
                                wfStore(j+4u*size,prior);
                                wfStore(j+8u*size,prior);
                                wfStore(j+9u*size,F(p,attr.w));
                            }
                        }
                        if(directionalFit()) {
                            float mass=dot(prior,F(1,1,1,1));
                            if(mass>1e-6) {
                                uint drawSeed=seed^0xe594b3adu;
                                float choice=wfRand(drawSeed);
                                if(choice<.2) {
                                    float t=choice*5.0*mass;
                                    uint k=t<prior.x ? 0u : t<prior.x+prior.y ? 1u :
                                           t<prior.x+prior.y+prior.z ? 2u : 3u;
                                    nextDir=wfCosine(guideAxis(k),a,b);
                                }
                                float cosine=max(0.0,dot(n,nextDir));
                                float density=.8*cosine+.2*dot(guideFeatures(nextDir),prior)/mass;
                                beta*=cosine/max(1e-10,density);
                                pdf=density/3.14159265;
                            }
                        } else if((wfResearch()&98304u)==32768u && prior.w>0.0) prior.xyz/=prior.w;
                        if(!directionalFit() && prior.w>0.0 && dot(n,prior.xyz)>.25 && (wfResearch()&98304u)!=0u && (wfResearch()&2097152u)==0u) {
                            // Full-support mixture. A sample below the receiver has zero weight.
                            uint mixSeed=seed^0xe594b3adu;
                            if(wfRand(mixSeed)<.2) nextDir=wfCosine(prior.xyz,a,b);
                            float cosine=max(0.0,dot(n,nextDir));
                            float density=.8*cosine+.2*max(0.0,dot(prior.xyz,nextDir));
                            beta*=cosine/max(1e-10,density);
                            pdf=density/3.14159265;
                        }
                        wfStore(j+2u*size,F(nextDir,1));
                    }
                    uint lightCount=studio ? uint(wfLoad(studioBase).x) : wfLights();
#ifndef WF_DX
                    if(studio && wfDaylightCount>0u) lightCount=wfDaylightCount;
#endif
#ifdef WF_TERMINAL_EMISSION
                    // The final trace is only for emitter hits. Supply one
                    // extra vertex, retaining the original NEE depth.
                    if(studio && last) lightCount=0u;
#endif
                    // Analytic rectangles are absent from the geometry BVH.
                    // For a narrow primary reflection use the sampled BSDF
                    // direction exclusively for these lights (no NEE overlap).
                    bool panelRay=(wfFlags()&2560u)==2560u && bounce==0u && finish==6u &&
                                  rough<.02 && lightCount-1u<32u;
                    if(panelRay && pdf>0.0 && dot(n,nextDir)>0.0) {
                        V origin=p+offsetNormal*1e-5;
                        for(uint lampId=0u;lampId<lightCount;++lampId) {
                            uint rec=studioBase+1u+4u*lampId;
                            F lamp=wfLoad(rec);
                            if(lamp.w!=0.0 && lamp.w!=4.0) continue;
                            V uEdge=wfLoad(rec+1u).xyz,vEdge=wfLoad(rec+2u).xyz;
                            V area=cross(uEdge,vEdge),delta=lamp.xyz-origin;
                            float proj=-dot(area,nextDir);
                            if(proj<=0.0) continue;
                            V q=cross(delta,nextDir);
                            if(max(abs(dot(q,uEdge)),abs(dot(q,vEdge)))>.5*proj) continue;
                            float t=-dot(area,delta)/proj;
                            if(t<=3e-5) continue;
                            F power=wfLoad(rec+3u);
                            V radiance=beta*power.xyz;
                            if(power.w<0.0) radiance*=t*t/(t*t-power.w);
                            if(lamp.w==0.0)
                                radiance*=wfNativeShadow(origin,nextDir,t-2e-5,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                            V reflected=wfLimitStudio(radiance,studioBase,studio,bounce,1.0,false)/wfNorm;
                            wfAdd(size,i,reflected,bounce,primarySplit ? 16777215.0 : 0.0);
#ifdef WF_LIGHT_LAYERS
                            wfLayerAdd(size,i,lampId,bounce,reflected);
#endif
                        }
                    }
#ifdef WF_TEST_BOUND
                    // Only a zero upper bound is safe for arbitrary emitter power.
                    // No epsilon or underflowed product. A black base may still
                    // have an interface reflection, transmission or a coat.
                    if(studio && finish==0u && interfaceF==0.0 && wfResearch()==0u &&
                       (incoming.x==0.0 || tint.x==0.0) &&
                       (incoming.y==0.0 || tint.y==0.0) &&
                       (incoming.z==0.0 || tint.z==0.0)) lightCount=0u;
#endif
#ifdef WF_TEST_NOEYE
                    // Diagnostic only. Retain BSDF continuation without explicit NEE.
                    if(studio) lightCount=0u;
#endif
                    if(lightCount>0u) {
                        float lightDraw=wfRand(seed);
                        float temporalWeight=1.0;
                        uint k=min(uint(lightDraw*float(lightCount)),lightCount-1u);
                        float u=wfRand(seed);
                        float v=wfRand(seed);
#ifdef WF_AREA_RANK
                        // Six index bits cover a 64-sample batch. Derive the
                        // two dimension scrambles procedurally, without a LUT.
                        uint scramble=wfSeed(i)^((bounce+1u)*0xd1b54a35u);
                        uint rankIndex=sampleNo^uint(wfRand(scramble)*64.0);
                        uint su=uint(wfRand(scramble)*16777216.0);
                        uint sv=uint(wfRand(scramble)*16777216.0);
                        uint dy=1u<<23u;
                        for(uint bit=0u;bit<6u;++bit) {
                            if((rankIndex&(1u<<bit))!=0u) {
                                su^=1u<<(23u-bit);
                                sv^=dy;
                            }
                            dy^=dy>>1u;
                        }
                        u=float(su)/16777216.0;
                        v=float(sv)/16777216.0;
#elif defined(WF_AREA_PAIR)
                        // Two-point toroidal Poisson pattern on the emitter.
                        // A common digital shift preserves uniform marginals.
                        uint areaState=wfSeed(i)^((sampleNo>>1u)*0x9e3779b9u)^((bounce+1u)*0x85ebca6bu);
                        uint flip=((sampleNo^areaState)&1u)<<23u;
                        u=float(uint(wfRand(areaState)*16777216.0)^flip)/16777216.0;
                        v=float(uint(wfRand(areaState)*16777216.0)^flip)/16777216.0;
#endif
                        V org=p+offsetNormal*1e-5;
#ifdef WF_DI_RES
                        WF_DIM dimDI=wfDimensions();
                        uint tileDI=256u+32u*((i/dimDI.x)*18u/dimDI.y)+(i%dimDI.x)*32u/dimDI.x;
                        uint bankDI=(sampleNo/2u)&1u;
                        uint historyDI=0u;
                        if(last && sampleNo>=2u) historyDI=WF_AUX(tileDI+576u*(1u-bankDI));
#endif
#ifdef WF_DI_RR
                        // Draw independently after consuming the three ordinary light dimensions.
                        float keepDI=1.0;
                        uint rngDI=(i*0x9e3779b9u)^(sampleNo*0x85ebca6bu)^(bounce*0x7feb352du)^0xb5297a4du;
#ifdef WF_DI_GUARD
                        V diffuseDI=incoming*tint;
                        bool lowDI=finish==0u && max(diffuseDI.x,max(diffuseDI.y,diffuseDI.z))<0.08;
#else
                        bool lowDI=finish==0u;
#endif
#if defined(WF_DI_FLUX) && !defined(WF_DI_PAIR)
                        bool priorDI=false;
                        if(last && lowDI && !studio) {
                            float scaleDI=max(diffuseDI.x,max(diffuseDI.y,diffuseDI.z))*float(lightCount);
                            float riskDI=scaleDI*wfIncidentProxy(k,org,n);
                            lowDI=riskDI<0.03;
#ifdef WF_DI_RES
                            if(historyDI!=0u && ((i^sampleNo)&1u)!=0u) {
                                float signalDI=scaleDI*wfIncidentProxy(historyDI&127u,org,n);
                                priorDI=signalDI>0.0 && signalDI<0.03;
                            }
#endif
                        }
#endif
                        if(last && lowDI && !studio) {
                            float throughputDI=max(incoming.x,max(incoming.y,incoming.z));
                            keepDI=clamp(0.55+throughputDI*1.5,0.55,1.0);
#ifdef WF_DI_RES
                            if(historyDI!=0u) keepDI=max(keepDI,0.85);
#endif
                        }
                        if(wfRand(rngDI)<keepDI) {
#endif
#ifdef WF_DI_COUNT
                        wfAcc(i,V(1,0,0));
#endif
#ifdef WF_GRID
                        float gridCorrection=1.0;
                        // Final NEE only: no competing BSDF continuation.
                        if(last && worldQueue && !studio && lightCount>1u && lightCount<=128u &&
#ifdef WF_FREQUENCY
                           size>=1024u && abs(p.x)<8.0 && abs(p.z)<8.0 && p.y>=-1.0 && p.y<3.0) {
#else
                           max(abs(p.x),max(abs(p.y),abs(p.z)))<16.0) {
#endif
#ifdef WF_DI_PAIR
                            uint candidate=wfCellLight(size,samples,sampleNo,p,lightCount,i);
                            uint priorID=historyDI&127u;
                            float priorProb=0.0;
                            if(historyDI!=0u && priorID!=candidate && finish==0u &&
                               max(diffuseDI.x,max(diffuseDI.y,diffuseDI.z))<0.08) {
                                float a=wfSolidScore(candidate,org,n);
                                float b=wfSolidScore(priorID,org,n);
                                if(a+b>0.0) priorProb=b/(a+b);
                            }
                            // Resample the two IDs and marginalize the choice in the PDF.
                            // The uniform component protects lights absent from both streams.
                            float keyDI=lightDraw*float(lightCount)-float(k);
                            if(keyDI<0.0625) k=keyDI<0.0625*priorProb ? priorID : candidate;
                            float pDI=(k==candidate ? 1.0-priorProb : 0.0)+(k==priorID ? priorProb : 0.0);
                            gridCorrection=1.0/(0.9375+0.0625*pDI*float(lightCount));
#else
#if defined(WF_DI_FLUX) && defined(WF_DI_RES)
                            uint candidate=historyDI&127u;
                            if(!priorDI) candidate=wfCellLight(size,samples,sampleNo,p,lightCount,i);
#else
                            uint candidate=wfCellLight(size,samples,sampleNo,p,lightCount,i);
#ifdef WF_DI_RES
                            // Reuse only the emitter ID. Conditional on this proposal the
                            // uniform mixture below still has full support, even after motion.
#ifdef WF_DI_GUARD
                            if(lowDI && historyDI!=0u && ((i^sampleNo)&1u)!=0u) candidate=historyDI&127u;
#else
                            if(historyDI!=0u && ((i^sampleNo)&1u)!=0u) candidate=historyDI&127u;
#endif
#endif
#endif
                            // Split each uniform light interval separately so the
                            // baseline sample survives on 15/16 of the interval.
                            if(lightDraw*float(lightCount)-float(k)<0.0625) k=candidate;
                            gridCorrection=1.0/(0.9375+(k==candidate ? 0.0625*float(lightCount) : 0.0));
#endif
                        }
#endif
                        V dir;
                        float dist;
                        float projected;
                        V w;
                        bool ignoreShadow=false;
                        if(studio) {
                            // Analytic sources are not in the BVH. No BSDF competitor.
                            // Streaming discrete importance sampling at every bounce.
                            // Give every emitter positive support even at grazing angles.
                            float treeMode=wfLoad(studioBase).w;
                            bool daylight=lightCount>=6u && wfLoad(studioBase+10u).w==-1831.0;
#ifndef WF_DX
                            // Eliminate the generic Light Tree and streaming
                            // loops at pipeline creation, before register allocation.
                            if(wfDaylightCount>0u) daylight=true;
#endif
                            bool tree=treeMode>0.0 && !daylight;
                            uint trials=!daylight && treeMode==1.0 && samples<=8u ? 2u : 1u;
                            uint misLamp=0xffffffffu;
                            uint selectedLight=0u;
                            V selectedW=V(0,0,0), selectedDir=V(0,0,0);
                            float selectedDist=0.0, selectedScore=0.0, sumScore=0.0;
                            for(uint candidate=0u;candidate<trials;++candidate) {
                                if(candidate!=0u) { u=wfRand(seed); v=wfRand(seed); }
                                if((options&131072u)!=0u) {
                                    uint uvSeed=wfSeed(i)^(bounce*0x9e3779b9u)^(candidate*0x94d049bbu)^0x62a9d9edu;
                                    u=wfRand(uvSeed)+float(sampleNo)*.618033989;
                                    v=wfRand(uvSeed)+float(sampleNo)*.324717957;
                                    u-=floor(u); v-=floor(v);
                                }
#ifdef WF_TEST_UNIFORM
                                // Match PICK's diagnostic film traffic with a uniform draw.
                                wfAcc(i,V(float(k),1.0,float(lightCount)));
                                continue;
#endif
                                float total=0.0, chosen=0.0;
                                if(tree) {
                                    uint root=studioBase+1u+4u*lightCount;
                                    // One shifted radical inverse sequence, remapped within each
                                    // chosen interval. Keep the full probability for normalization.
                                    uint pickSeed=wfSeed(i)^((bounce+1u)*0xd1b54a35u);
                                    uint ordinal=sampleNo;
                                    if((options&131072u)!=0u) {
                                        // A fixed digital shift still ties every opposite lens
                                        // pair to a half-turn in light CDF space. Randomize the
                                        // bijection within each quartet, preserving its strata.
                                        uint scramble=pickSeed^0xb5297a4du^((sampleNo>>2u)*0x85ebca6bu);
                                        uint pairing=1u+uint(3.0*wfRand(scramble));
                                        uint other=pairing==1u ? 2u : 1u;
                                        ordinal=(sampleNo&~3u) ^ (sampleNo&1u)*pairing ^
                                            ((sampleNo>>1u)&1u)*other ^ uint(4.0*wfRand(scramble));
                                    }
#ifdef WF_DX
                                    uint reversed=reversebits(ordinal);
#else
                                    uint reversed=bitfieldReverse(ordinal);
#endif
                                    float pick=wfRand(pickSeed)+float(reversed>>8u)/16777216.0;
                                    // Interleave the second lattice between the first eight strata.
                                    if(candidate!=0u) pick+=.5625;
                                    pick-=floor(pick);
                                    int link=1;
                                    uint prefixBin=0u, prefixBit=2u;
                                    total=1.0; chosen=1.0;
                                    while(link>0) {
                                        uint node=root+6u*uint(link-1);
                                        float leftId,rightId;
                                        float left=wfTreeScore(node,root,org,n,leftId);
                                        float right=wfTreeScore(node+3u,root,org,n,rightId);
                                        float prob=clamp(left/max(1e-30,left+right),.025,.975);
                                        bool first=pick<prob;
                                        if(WF_ROUTE==5) {
                                            if(!first) prefixBin|=prefixBit;
                                            prefixBit>>=1u;
                                        }
                                        float mass=first ? prob : 1.0-prob;
                                        pick=min(.99999994,(first ? pick : pick-prob)/mass);
                                        chosen*=mass;
                                        link=int(WF_LINK!=0 ? (first ? leftId : rightId) : wfLoad(node+(first ? 1u : 4u)).w);
                                    }
                                    k=uint(-link-1);
                                    if(WF_ROUTE==5 && trials==1u) bin=prefixBin;
                                } else if(daylight) {
                                    uint lampSeed=wfSeed(i)^(bounce*0x41641bu)^0x7d9171a1u;
                                    float phase=wfRand(lampSeed)+float(sampleNo)*.618033989;
                                    float pick=phase-floor(phase);
#ifdef WF_TEST_CDF
                                    F priorPmf=wfGlossPmf;
                                    // The secondary non-Lambertian proposal has a fixed
                                    // 1/8 point mass plus a uniform tail. Keep the original
                                    // interval order, including a second interval for sun.
                                    if(bounce>0u && finish!=0u && priorPmf.x>=1.0 && priorPmf.x<=priorPmf.w) {
                                        uint sunId=uint(priorPmf.x-1.0);
                                        k=pick<.125 ? sunId : min(lightCount-1u,uint((pick-.125)*priorPmf.w/priorPmf.z));
                                        total=priorPmf.w;
                                        chosen=k==sunId ? priorPmf.y : priorPmf.z;
                                    } else {
#endif
                                    // Favor directional sources on surfaces near an opening.
                                    // Projected size affects the proposal only, not visibility.
                                    V extent=V(wfLoad(studioBase+18u).w,wfLoad(studioBase+19u).w,wfLoad(studioBase+22u).w);
                                    V apertureCenter=V(wfLoad(studioBase+11u).w,wfLoad(studioBase+14u).w,wfLoad(studioBase+15u).w);
                                    V delta=max(abs(apertureCenter-org)-extent,V(0,0,0));
                                    float r2=dot(extent,extent.yzx);
                                    float nearWindow=r2/max(1e-8,r2+dot(delta,delta));
                                    // Half ID reserves the bonus for indirect draws, quarter ID tempers it.
                                    float sun=lightCount>=7u ? wfLoad(studioBase+26u).w : 0.0;
#ifndef WF_DX
                                    if(wfFixedFlags!=0xffffffffu) sun=lightCount>=7u ? wfFixedSun : 0.0;
#endif
                                    // Optional projected-area proposal on primary receivers.
                                    bool projectedSun=sun*8.0-floor(sun*8.0)==.5;
                                    if(projectedSun) sun-=.0625;
                                    bool matchSun=sun*4.0-floor(sun*4.0)==.5;
                                    if(matchSun) sun-=.125;
                                    bool preferSun=lightCount>=7u && (bounce>0u || (nearWindow>.96 && sun>0.0 && sun-floor(sun)!=.5));
                                    float slot=bounce==0u ? wfLoad(studioBase+23u).w : 0.0;
#ifndef WF_DX
                                    if(wfFixedFlags!=0xffffffffu) slot=bounce==0u ? wfFixedPanel : 0.0;
#endif
                                    // Negative exact 24-bit payload: dominant, local,
                                    // two loss leaders, two 1/64 probability budgets.
                                    uint plan=uint(clamp(-slot,0.0,16777215.0));
                                    if(plan!=0u) slot=float(plan&15u)+float((plan>>4u)&15u)/256.0;
                                    uint dominant=uint(max(0.0,slot-1.0));
                                    float mass=0.0;
                                    if(!preferSun && bounce==0u && slot>0.0 && dominant<lightCount) {
                                        uint leader=studioBase+1u+4u*dominant;
                                        F lamp=wfLoad(leader);
                                        V toLamp=lamp.xyz-org;
                                        // Test the side before normalizing or evaluating the BSDF.
                                        if(lamp.w!=4.0 || dot(cross(wfLoad(leader+1u).xyz,wfLoad(leader+2u).xyz),toLamp)>=0.0) {
                                            V wi=toLamp/sqrt(max(dot(toLamp,toLamp),1e-12));
                                            float facing=finish==0u ? dot(n,wi) : 3.14159265*wfMixturePdf(n,axis,-d.xyz,wi,tint,finish,rough,guide);
                                            mass=.09375+.25*clamp(facing,0.0,1.0);
                                        }
                                    }
                                    if(preferSun) {
                                        dominant=uint(max(0.0,sun-1.0));
                                        mass=0.0;
                                        if(sun>0.0 && dominant<lightCount) {
                                            V sunDir=wfLoad(studioBase+1u+4u*dominant).xyz;
                                            // Prefer sun-facing diffuse vertices, with a uniform tail.
                                            float cosine=max(0.0,dot(n,sunDir));
                                            mass=finish==0u ? (.0625+.875*nearWindow*nearWindow)*sqrt(cosine) : .125;
                                            if(bounce>0u && finish==0u && wfLoad(studioBase+27u).w<=-1048576.0)
                                                mass*=nearWindow;
                                            if(bounce==0u) mass=.6875*(projectedSun ? cosine : sqrt(cosine));
                                            else if(sun-floor(sun)==.25) mass*=.875;
                                            else if(sun-floor(sun)==.75) mass=min(.9375,mass*1.125);
                                        }
                                    }
                                    // Distance to the rectangle, not its centroid. Narrow
                                    // strips can subtend a large angle near either end.
                                    uint localId=uint((slot-floor(slot))*256.0);
                                    if(localId>0u && localId<=lightCount && finish==0u) {
                                        uint nearAddr=studioBase+1u+4u*(localId-1u);
                                        V deltaP=wfLoad(nearAddr).xyz-org;
                                        V duP=wfLoad(nearAddr+1u).xyz,dvP=wfLoad(nearAddr+2u).xyz;
                                        float u2=dot(duP,duP),v2=dot(dvP,dvP);
                                        V closest=deltaP-duP*clamp(dot(deltaP,duP)/max(u2,1e-12),-.5,.5)
                                                        -dvP*clamp(dot(deltaP,dvP)/max(v2,1e-12),-.5,.5);
                                        float reach=4.0*min(u2,v2);
                                        float proximity=1.0-dot(closest,closest)/max(reach,1e-12);
                                        if(proximity>0.0 && dot(cross(duP,dvP),deltaP)<0.0 &&
                                           dot(n,deltaP)+.5*(abs(dot(n,duP))+abs(dot(n,dvP)))>0.0) {
                                            dominant=localId-1u;
                                            mass=.875*proximity;
                                        }
                                    }
                                    // Temporal light feedback is mixed with the
                                    // existing daylight proposal. Keep both PMFs
                                    // even when their preferred lamps coincide.
                                    float adapt=0.0;
                                    uint learned=0u;
                                    if(temporalLamp(visMode) && bounce==0u) {
                                        uint peer=i;
                                        if(visMode>=8u) {
                                            // One common donor per 8x8 tile. Odd stride
                                            // visits all 64 slots; read before shadow writes.
                                            uint width=wfDimensions().x;
                                            uint x=(i%width)&~7u,y=(i/width)&~7u;
                                            uint slotId=(sampleNo*37u+(x>>3u)*13u+(y>>3u)*7u)&63u;
                                            uint px=x+(slotId&7u),py=y+(slotId>>3u);
                                            if(px<width && py<wfDimensions().y) peer=py*width+px;
                                        }
                                        F prior=wfLoad(wfHistory(size,peer)+size);
                                        if(prior.x>=1.0 && prior.x<=float(lightCount) && prior.y>0.0) {
                                            learned=uint(prior.x)-1u;
                                            adapt=.25*prior.y/(prior.y+.05);
                                            if(visMode==9u || visMode>=12u)
                                                adapt*=(prior.z+1.0)/(prior.w+2.0);
                                            uint coin=wfSeed(i)^sampleNo*0xeb44accbu^0x59867f49u;
                                            pick=wfRand(coin);
                                        }
                                    }
                                    float basePick=max(0.0,pick-adapt)/(1.0-adapt);
                                    if(plan!=0u && mass<.5 && adapt==0.0 && finish==0u) {
                                        uint idA=clamp((plan>>8u)&15u,1u,lightCount);
                                        uint idB=clamp((plan>>12u)&15u,1u,lightCount);
                                        float pa=float((plan>>16u)&15u)/64.0;
                                        float pb=float((plan>>20u)&15u)/64.0;
                                        float rest=1.0-mass-pa-pb;
                                        float t=basePick-mass;
                                        k=t<0.0 ? dominant : t<pa ? idA-1u : t<pa+pb ? idB-1u :
                                            min(lightCount-1u,uint(max(0.0,t-pa-pb)*float(lightCount)/rest));
                                        total=float(lightCount);
                                        chosen=rest+total*((k==dominant ? mass : 0.0)+(k+1u==idA ? pa : 0.0)+(k+1u==idB ? pb : 0.0));
                                    } else {
                                        k=pick<adapt ? learned : basePick<mass ? dominant : min(lightCount-1u,uint(max(0.0,basePick-mass)*float(lightCount)/(1.0-mass)));
                                        total=float(lightCount);
                                        chosen=1.0-mass+(k==dominant ? mass*total : 0.0);
                                    }
#ifndef WF_SUN_NEE_ONLY
                                    // One light draw and one BSDF draw per eligible vertex.
                                    // The class clamp is not a sampling probability.
                                    if(matchSun && sun>=1.0 && floor(sun)<=float(lightCount) &&
                                       plan==0u && adapt==0.0 && interfaceF==0.0 &&
                                       (finish==0u || finish==3u || finish==6u)) {
                                        uint sid=uint(sun)-1u;
                                        uint rec=studioBase+1u+4u*sid;
                                        F solar=wfLoad(rec);
                                        F power=wfLoad(rec+3u);
                                        float s2=power.w*power.w;
                                        if((solar.w==2.0 || solar.w==6.0) && s2>1e-12 && s2<=1.0) {
                                            misLamp=sid;
                                            // Diffuse continuation may be portal guided. Reconstruct
                                            // the original cosine draw with its own matching PDF.
                                            V bs=finish==0u ? wfCosine(n,a,b) : nextDir;
                                            float nl=dot(n,bs);
                                            float cosine=dot(bs,solar.xyz);
                                            if(nl>0.0 && cosine>0.0 && dot(cross(bs,solar.xyz),cross(bs,solar.xyz))<=s2) {
                                                float prob=(1.0-mass)/float(lightCount)+(sid==dominant ? mass : 0.0);
                                                float omegaSun=6.28318530718*s2/(1.0+sqrt(1.0-s2));
                                                float scaled=(finish==0u ? nl*.31830988618 : pdf)*omegaSun;
                                                float wb=scaled*scaled/(scaled*scaled+prob*prob);
                                                V tr=solar.w==6.0 ? V(1,1,1) : wfNativeShadow(org,bs,1e30,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                                                V value=(finish==0u ? incoming*tint : beta)*tr*power.xyz*(wb/(3.14159265359*s2));
                                                V lit=wfLimitStudio(value,studioBase,studio,bounce,1.0,false)/wfNorm;
                                                wfAdd(size,i,lit,bounce,primarySplit && finish!=0u ? 16777215.0 : 0.0);
#ifdef WF_LIGHT_LAYERS
                                                wfLayerAdd(size,i,sid,bounce,lit);
#ifndef WF_EMISSION_AUDIT
                                                if(lightCount>=10u) wfSolarEnergy(size,i,bounce,2u,lit);
#endif
#endif
                                            }
                                        }
                                    }
#endif
                                    // Evaluate the original estimator through its
                                    // nonlinear limiter before applying p_base / p_mix.
                                    if(adapt>0.0)
                                        temporalWeight=chosen/(chosen*(1.0-adapt)+(k==learned ? adapt*total : 0.0));
#ifdef WF_TEST_CDF
                                    }
#endif
#ifdef WF_LIGHT_LAYERS
                                    // Daylight needs >=6 lamps. Alpha 1..3 belongs to camera emission.
                                    // Record the primary proposal before visibility or throughput tests.
                                    if(bounce==0u) {
                                        uint record=wfHistory(size,i)+4u*size;
                                        F draws=wfLoad(record);
                                        F bonus=wfLoad(record+size);
                                        F picks=wfLoad(record+2u*size);
                                        draws.w+=1.0;
                                        // Follow a fixed light even when the local proposal switches.
                                        uint targetId=uint(max(1.0,floor(slot)))-1u;
                                        float pmf=(1.0-mass)/float(lightCount)+(targetId==dominant ? mass : 0.0);
                                        if(plan!=0u && mass<.5 && adapt==0.0 && finish==0u) {
                                            float pa=float((plan>>16u)&15u)/64.0;
                                            float pb=float((plan>>20u)&15u)/64.0;
                                            pmf-=(pa+pb)/float(lightCount);
                                            if(targetId+1u==clamp((plan>>8u)&15u,1u,lightCount)) pmf+=pa;
                                            if(targetId+1u==clamp((plan>>12u)&15u,1u,lightCount)) pmf+=pb;
                                        }
                                        bonus.w+=pmf*(1.0-adapt)+(targetId==learned ? adapt : 0.0);
                                        picks.w+=k==targetId ? 1.0 : 0.0;
                                        wfStore(record,draws);
                                        wfStore(record+size,bonus);
                                        wfStore(record+2u*size,picks);
                                    }
#endif
                                } else for(uint l=0u;l<lightCount;++l) {
                                    uint q=studioBase+1u+4u*l;
                                    F pos=wfLoad(q);
                                    if(pos.w>=4.0) pos.w-=4.0;
                                    V delta=pos.xyz-org;
                                    float d2=max(dot(delta,delta),1e-8);
                                    V wi=delta/sqrt(d2);
                                    V areaN=V(0,0,0);
                                    if(pos.w==0.0) areaN=cross(wfLoad(q+1u).xyz,wfLoad(q+2u).xyz);
                                    float area=length(areaN);
                                    float geom=pos.w>0.0 ? 1.0 : max(.04*area,dot(areaN,-wi));
                                    F emission=wfLoad(q+3u);
                                    float energy=dot(emission.xyz,V(.25,.55,.20));
                                    float score=max(1e-8,energy*geom*max(.05,dot(n,wi))/(d2+.25*area+emission.w*emission.w));
                                    if(pos.w==2.0) score=max(1e-8,energy*max(.05,dot(n,pos.xyz)));
                                    total+=score;
                                    if(l==0u || wfRand(seed)*total<score) { k=l; chosen=score; }
                                }
#ifdef WF_TEST_PICK
                                // Consume the chosen ID and its probability before emitter sampling.
                                wfAcc(i,V(float(k),chosen,total));
                                continue;
#endif
                                uint j=studioBase+1u+4u*k;
                                F center=wfLoad(j);
                                bool clearLamp=center.w>=4.0;
                                if(clearLamp) center.w-=4.0;
                                if(panelRay && center.w==0.0) continue;
                                V Uaxis=wfLoad(j+1u).xyz,Vaxis=wfLoad(j+2u).xyz;
                                // A one-sided panel seen from behind contributes zero for
                                // every point on it. Leave the single-draw accumulator empty.
                                if(daylight && center.w==0.0 && dot(cross(Uaxis,Vaxis),center.xyz-org)>1e-5)
                                    continue;
                                // For a one-sided diffuse receiver the dot product
                                // attains its maximum at a rectangle corner. Use a
                                // scale-dependent guard around the horizon.
                                if(daylight && center.w==0.0 && finish==0u) {
                                    V offsetP=center.xyz-org;
                                    float upper=dot(n,offsetP)+.5*(abs(dot(n,Uaxis))+abs(dot(n,Vaxis)));
                                    V extentP=abs(center.xyz)+abs(org)+abs(Uaxis)+abs(Vaxis);
                                    if(upper < -2e-6*dot(abs(n),extentP)) continue;
                                }
                                float smoothing=center.w==1.0 ? Uaxis.x : 0.0;
                                if(center.w==1.0) Uaxis=V(0,0,0);
                                float areaDensity=1.0;
                                float omega=0.0;
#ifdef WF_SOLID_RECT
                                bool useSolid=WF_ROUTE!=17;
#else
                                bool useSolid=daylight && finish==0u && WF_ROUTE!=17;
#endif
                                if(useSolid && center.w==0.0)
                                    omega=wfSolidRect(center.xyz-org,Uaxis,Vaxis,u,v);
                                if(WF_ROUTE==17 && center.w==0.0 && finish==0u)
                                    areaDensity=wfProjectedQuad(center.xyz-org,Uaxis,Vaxis,n,u,v);
                                F flux=wfLoad(j+3u);
                                float attenuation;
                                if(center.w==2.0) {
                                    // Uniform solid angle, normalized for unit irradiance at normal
                                    // incidence. sin^2/(1+cos) avoids cancellation for small disks.
                                    float s2=flux.w*flux.w;
                                    float inv=1.0/(1.0+sqrt(max(0.0,1.0-s2)));
                                    float t=u*s2*inv;
                                    dir=wfCosine(center.xyz,t*(2.0-t),v);
                                    attenuation=2.0*inv;
                                    if(k==misLamp) {
                                        float q=wfMixturePdf(n,axis,-d.xyz,dir,tint,finish,rough,guide);
                                        float ratio=q*(6.28318530718*s2*inv)*(total/chosen);
                                        attenuation/=1.0+ratio*ratio;
                                    }
                                    dist=1e30;
                                } else {
                                    dir=center.xyz+(u-.5)*Uaxis+(v-.5)*Vaxis-org;
                                    dist=max(1e-6,length(dir)); dir/=dist;
                                    float factor=center.w>0. ? 1. : max(0.,dot(cross(Uaxis,Vaxis),-dir));
                                    attenuation=factor/(dist*dist)/areaDensity;
                                    // Cosine and inverse square cancel against the
                                    // area density. The tree probability stays separate.
                                    if(omega>0.0) attenuation=omega;
                                    if(center.w>0.0 && flux.w>0.0) {
                                        // Receiver-facing disk, sampled in projected solid angle.
                                        // p(direction)=cos(theta)/(pi*sin(thetaMax)^2).
                                        float range2=dist*dist+flux.w*flux.w;
                                        float sin2=u*flux.w*flux.w/range2;
                                        float cs=sqrt(max(1e-12,1.0-sin2));
                                        dir=wfCosine(dir,sin2,v);
                                        dist/=cs;
                                        attenuation=1.0/(range2*cs);
                                    }
                                    if(center.w==0.0) smoothing=max(0.0,-flux.w);
                                    if(smoothing>0.0) attenuation*=dist*dist/(dist*dist+smoothing);
                                }
                                w=flux.xyz*attenuation*(total/(chosen*float(lightCount)));
                                // Resample the two unshadowed estimates, not visibility.
                                // w already contains the reciprocal discrete proposal.
                                float score=trials==1u ? 0.0 : max(dot(w,V(.25,.55,.20))*(finish==4u ? abs(dot(n,dir)) : max(0.0,dot(n,dir))),0.0);
                                sumScore+=score;
                                if(candidate==0u || wfRand(seed)*sumScore<score) {
                                    selectedW=w; selectedDir=dir;
                                    selectedLight=k;
                                    ignoreShadow=clearLamp;
                                    if(WF_ROUTE==3 || WF_ROUTE==23) bin=k&3u;
                                    if(WF_ROUTE==13) bin=(4u*k)/lightCount;
                                    selectedDist=dist; selectedScore=score;
                                }
                            }
                            dir=selectedDir;
                            // Layer attribution, shadow routing and reuse must all
                            // refer to the winner, even if proposal two lost.
                            k=selectedLight;
                            dist=selectedDist;
                            w=selectedW;
                            if(trials>1u && selectedScore>0.0)
                                w*=sumScore/(float(trials)*selectedScore);
                            projected=0.;
                        } else w=wfLight(k,org,u,v,dir,dist,projected);
#ifdef WF_DIGITS
#ifdef WF_OCTANT
                        // X selects the global end. Y/Z order the local children.
                        sortTag=((dir.y<0.0 ? 2u : 0u)|(dir.z<0.0 ? 1u : 0u))<<22u;
#else
                        sortTag=((k&3u)<<22u)|((bits(attr.z)&3u)<<24u);
#endif
#endif
#ifdef WF_GRID
                        w*=gridCorrection;
#endif
                        if(!studio && !last) {
                            float ratio=wfMixturePdf(n,axis,-d.xyz,dir,tint,finish,rough,guide)*float(wfLights())*projected/max(dist*dist,1e-16);
                            w/=1.0+ratio*ratio;
                        }
                        if(finish==4u && dot(dir,n)<0.0) org=p-n*1e-5;
                        w*=finish==4u ? abs(dot(dir,n)) : max(dot(dir,n),0.0);
                        if(dist>3e-5 && max(w.x,max(w.y,w.z))>0.0) {
                            if(!fusedShadow && !ignoreShadow && visMode<5u) {
                                wfStore(4u*size+i,F(org,dist-2e-5));
#ifdef WF_SHADOW_FILTER
                                V an=abs(n);
                                uint axisN=an.x>max(an.y,an.z)?0u:an.y>an.z?1u:2u;
                                wfStore(5u*size+i,F(dir,float(k*8u+axisN*2u+(n[axisN]<0.0?1u:0u))));
#else
                                wfStore(5u*size+i,F(dir,0));
#endif
                            }
                            // Approximate spatial key for the known unoccluded shadow endpoint.
                            // Only reorder work, never alter the sampled ray or its weight.
                            if(WF_ROUTE==4 && studio && wfLoad(studioBase).w>0.0) {
                                uint root=studioBase+1u+4u*lightCount;
                                V pivot=.5*(wfLoad(root).xyz+wfLoad(root+3u).xyz);
                                V endDelta=org+dir*dist-pivot;
                                bin=(endDelta.x<0.0 ? 1u : 0u)|(endDelta.z<0.0 ? 2u : 0u);
                            }
                            if(WF_ROUTE==2) bin=(dir.x<0.0 ? 1u : 0u)|(dir.z<0.0 ? 2u : 0u);
                            V directSpec;
                            V response;
                            // Analytically average the two direct responses for an
                            // explicit Studio light. Only continuation needs a lobe draw.
                            if(interfaceF>0.0 && studio) {
                                V f0=V(transmission.x,transmission.x,transmission.x);
                                V fresnel=wfMetal(f0,-d.xyz,dir,rough,n);
                                V unusedSpec;
                                directSpec=wfResponse(fresnel,n,axis,-d.xyz,dir,3u,rough,transmission,studioBase,unusedSpec);
                                response=(baseTint*(1.0-interfaceF)+directSpec)/dielectricWeight;
                                directSpec/=dielectricWeight;
                            } else {
                                V reflectance=metal>=0.0 && finish==3u ? wfMetal(tint,-d.xyz,dir,rough,n) : tint;
                                if(finish==4u) reflectance=dot(n,dir)<0.0 ? transmission : reflectance+.075*transmission*(1.0-reflectance);
                                response=wfResponse(reflectance,n,axis,-d.xyz,dir,finish,rough,transmission,studioBase,directSpec);
                            }
                            float share=primarySplit ? (specular ? 16777215.0 : wfShare(directSpec,response)) : 0.0;
                            V energy=incoming*response*w*(float(lightCount)/(3.14159265*wfNorm));
#ifdef WF_DI_RR
                            energy/=keepDI;
#endif
#ifdef WF_DI_RES
                            if(last && lightCount<=128u) {
                                // Exponential race over nonnegative importance weights.
                                uint race=(i*0x27d4eb2du)^(sampleNo*0x165667b1u)^0xa511e9b3u;
                                float target=dot(energy,V(.2126,.7152,.0722));
                                float priority=target/max(1e-7,-log(max(1e-7,wfRand(race))));
                                uint vote=(bits(priority)&0xffffff80u)|k;
                                if(target>0.0) {
#ifdef WF_DX
                                    uint ignored;
                                    InterlockedMax(WF_AUX(tileDI+576u*bankDI),vote,ignored);
#else
                                    atomicMax(WF_AUX(tileDI+576u*bankDI),vote);
#endif
                                }
                            }
#endif
                            live=true;
#ifdef WF_SEGMENT_COST
                            // Relative length is a traversal proxy, not a visibility bound.
                            // Protect glossy receivers and large unoccluded contributions.
                            if(!fusedShadow && finish==0u && metal<=0.0 && skin<=0.0 && dist>hit.w*.5) {
                                float peakEnergy=max(energy.x,max(energy.y,energy.z))*wfNorm;
                                float q=clamp(peakEnergy*(dist>hit.w*2.0 ? 256.0 : 512.0),.25,1.0);
                                uint coin=wfSeed(i)^sampleNo*0x9e3779b9u^bounce*0x85ebca6bu^0x65baf137u;
                                live=wfRand(coin)<q;
                                if(live) energy/=q;
                                else wfStore(4u*size+i,F(0,0,0,0));
                            }
#endif
                            if((wfResearch()&262144u)!=0u) {
                                // Independent Bernoulli draw on the unoccluded estimator.
                                float bound=max(energy.r,max(energy.g,energy.b))*wfNorm;
                                float survival=clamp(sqrt(bound*256.0),.125,1.0);
                                if((wfResearch()&4194304u)!=0u) {
                                    // Preserve sharp lobes, primary highlights and defocused regions.
                                    float coc=abs(hit.w-wfLoad(studioBase).z)/max(hit.w,.001)*wfLoad(studioBase).y;
                                    if(finish!=0u || skin>0.0 || metal>0.0 || (bounce==0u && coc>.002))
                                        survival=1.0;
                                    else survival=max(survival,bounce==0u ? .75 : .25);
                                }
                                uint rr=seed^0x2ae4693bu;
                                live=wfRand(rr)<survival;
                                energy/=survival;
                            }
                            // Very narrow Beckmann lobes often round to zero.
                            // Test the computed RGB, without a radiance threshold.
                            if(finish==6u && energy.x==0.0 && energy.y==0.0 && energy.z==0.0) {
                                if(!fusedShadow) wfStore(4u*size+i,F(0,0,0,0));
                                live=false;
                            } else if(ignoreShadow) {
                                if(!fusedShadow) wfStore(4u*size+i,F(0,0,0,0));
                                if(live) {
                                    V rawDirect=energy;
                                    energy=wfLimitStudio(energy,studioBase,studio,bounce,wfNorm,true);
                                    // Restore only part of a clipped, unoccluded sample.
                                    // Never exceed twice its limited value.
                                    if(bounce==0u && lightCount>=10u) {
                                        uint tag=uint(clamp(wfLoad(studioBase+38u).w,0.0,8388608.0));
                                        if((tag>>16u)==64u+k) {
                                            WF_DIM extent=wfDimensions();
                                            uint cell=4u*(i%extent.x)/extent.x+4u*(4u*(i/extent.x)/extent.y);
                                            if((tag&(1u<<cell))!=0u)
                                                energy+=min(max(rawDirect-energy,V(0,0,0))*.015625,energy);
                                        }
                                    }
                                    if(visMode>=6u) energy*=temporalWeight;
                                    wfAdd(size,i,energy,bounce,share);
#ifdef WF_LIGHT_LAYERS
                                    wfLayerAdd(size,i,k,bounce,energy);
#endif
                                }
                                live=false;
                            } else if(visMode>=5u && !fusedShadow) {
                                // No payload writes or queue reservation for
                                // rejected lanes. Correct after limiting in phase 2.
                                float ticket=float(k+1u);
                                bool diagnostic=(studioRawWord()&8388608u)!=0u;
                                if((visMode==5u || visMode==7u || visMode>=10u) && bounce>0u &&
                                   max(energy.x,max(energy.y,energy.z))*wfNorm<.04) {
                                    uint coin=wfSeed(i)^sampleNo*0xe643a473u^bounce*0x1b873593u^0x83d2e39bu;
                                    live=wfRand(coin)>=(fastTicket(visMode)?.75:.5);
                                    ticket=-ticket;
                                }
                                if(diagnostic) wfAcc(wfHistory(size,i)+2u*size,V(1,0,live?0.0:1.0));
                                if(live) {
                                    wfStore(4u*size+i,F(org,dist-2e-5));
                                    wfStore(5u*size+i,F(dir,ticket));
                                    // These exclusive modes have no split AOV.
                                    wfStore(weightSlot+i,F(energy,temporalWeight));
                                }
                            } else if(fusedShadow) {
                                V tr=wfNativeShadow(org,dir,dist-2e-5,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                                if(max(tr.x,max(tr.y,tr.z))>0.0) wfAdd(size,i,wfLimitStudio(tr*energy,studioBase,studio,bounce,wfNorm,true),bounce,share);
#ifdef WF_LIGHT_LAYERS
                                if(max(tr.x,max(tr.y,tr.z))>0.0) wfLayerAdd(size,i,k,bounce,wfLimitStudio(tr*energy,studioBase,studio,bounce,wfNorm,true));
                            } else wfStore(weightSlot+i,F(energy,float(k)));
#else
                            } else wfStore(weightSlot+i,F(energy,share));
#endif
                        }
#ifdef WF_DI_RR
                        }
#endif
                    }
                } else {
#ifdef WF_CLEAR_SHADOW
                    if(kind==2u) {
                        // Sample the visible GGX normal over the full cap. Fresnel
                        // selects reflection vs transmission, leaving G2/G1(view)
                        // for separable Smith and eta^2 in radiance transport.
                        V ns=dot(axis,d.xyz)<-1e-5 ? axis : n;
                        float eta=dot(hit.xyz,d.xyz)<0.0 ? 1.0/ior : ior;
                        float alphaG=rough*rough;
#ifdef WF_GLASS_TINT
                        // A pair of transmitting interfaces applies base color
                        // once. Reflection and authored volume extinction differ.
                        bool mappedTint=studio && metal>=0.0 && transmission.y>0.0;
                        V glassTint=sqrt(clamp(tint,V(0,0,0),V(1,1,1)));
#endif
#ifdef WF_GLASS_NEE
                        // Studio lamps have no intersectable geometry. Evaluate
                        // their continuous GGX reflection and transmission here.
                        uint lamps=studio && !last ? uint(wfLoad(studioBase).x) : 0u;
                        if(lamps>0u && alphaG>.01 && abs(eta-1.0)>1e-4) {
                            uint rng=seed^0xad7315b9u;
                            V chosenValue=V(0,0,0),chosenDir=n;
                            float chosenDist=0.0,chosenScore=0.0,sumScores=0.0;
                            uint chosenLight=0u;
                            for(uint candidate=0u;candidate<4u;++candidate) {
                                uint light=min(uint((float(candidate)+wfRand(rng))*.25*float(lamps)),lamps-1u);
                                uint addr=studioBase+1u+4u*light;
                                F center=wfLoad(addr),flux=wfLoad(addr+3u);
                                if(center.w>=4.0) center.w-=4.0;
                                V du=wfLoad(addr+1u).xyz,dv=wfLoad(addr+2u).xyz;
                                float smoothD=center.w==1.0 ? du.x : max(0.0,-flux.w);
                                if(center.w==1.0) du=V(0,0,0);
                                float u=wfRand(rng);
                                float v=wfRand(rng);
                                V wi=center.xyz+(u-.5)*du+(v-.5)*dv-p;
                                float dist=max(1e-6,length(wi));
                                wi/=dist;
                                float geom=max(0.0,dot(cross(du,dv),-wi))/(dist*dist);
                                if(center.w==2.0) {
                                    float sin2=u*flux.w*flux.w;
                                    wi=wfCosine(center.xyz,sin2,v);
                                    geom=1.0/sqrt(max(1e-12,1.0-sin2));
                                    dist=1e30;
                                } else if(center.w>0.0) {
#ifdef WF_GLASS_DISK
                                    float d2=dist*dist;
                                    float r2=d2+u*flux.w*flux.w;
                                    if(flux.w>0.0) wi=wfCosine(wi,u*flux.w*flux.w/r2,v);
                                    geom=dist/(r2*sqrt(r2));
                                    dist=sqrt(r2);
#else
                                    float r2=dist*dist+flux.w*flux.w;
                                    float s2=u*flux.w*flux.w/r2;
                                    float cs=sqrt(max(1e-12,1.0-s2));
                                    if(flux.w>0.0) wi=wfCosine(wi,s2,v);
                                    dist/=cs;
                                    geom=1.0/(r2*cs);
#endif
                                }
                                float nv=-dot(ns,d.xyz), nl=dot(ns,wi);
                                bool refr=nl<0.0;
                                V halfVec=(refr ? eta : 1.0)*(-d.xyz)+wi;
                                float norm2=dot(halfVec,halfVec);
                                if(geom>0.0 && dist>3e-5 && nl*dot(offsetNormal,wi)>0.0 && norm2>1e-12) {
                                    V h=halfVec*sign(dot(halfVec,ns))/sqrt(norm2);
                                    float vh=-dot(d.xyz,h),lh=dot(wi,h);
                                    if(vh>0.0 && lh*nl>0.0) {
                                        float ct=sqrt(max(0.0,1.0-eta*eta*(1.0-vh*vh)));
                                        float rs=(eta*vh-ct)/(eta*vh+ct);
                                        float rp=(vh-eta*ct)/(vh+eta*ct);
                                        float fr=.5*(rs*rs+rp*rp);
                                        float a2=alphaG*alphaG;
                                        float D=a2/sfSquare(1.0+(a2-1.0)*sfSquare(sfClamp(dot(ns,h))));
                                        float G=2.0*abs(nl)/(abs(nl)*sqrt(a2+(1.0-a2)*nv*nv)+nv*sqrt(a2+(1.0-a2)*nl*nl));
                                        float factor=refr ? (1.0-fr)*vh*abs(lh)/norm2 : .25*fr;
                                        // Suppress unresolved caustics when the light
                                        // proposal undersamples the visible-normal PDF.
                                        // This is a biased filter: lamps lack a matching
                                        // BSDF-hit estimator in the Studio accelerator.
                                        float pdfRatio=geom*D*factor*2.0/
                                            (3.14159265*(nv+sqrt(a2+(1.0-a2)*nv*nv)));
#ifdef WF_GLASS_MIS
                                        // Four stratified light draws vs one BSDF draw.
                                        // A zero-radius point has no directional support.
                                        if(center.w>0.0) pdfRatio*=3.14159265*flux.w*flux.w;
                                        pdfRatio*=float(lamps);
#endif
                                        V val=beta*flux.xyz*(float(lamps)*geom*D*G*factor/
                                            (3.14159265*wfNorm*(4.0+pdfRatio)));
#ifdef WF_GLASS_TINT
                                        if(mappedTint) val=incoming*(refr ? glassTint : V(1,1,1))*flux.xyz*
                                            (float(lamps)*geom*D*G*factor/(3.14159265*wfNorm*(4.0+pdfRatio)));
#endif
                                        if(smoothD>0.0) val*=dist*dist/(dist*dist+smoothD);
                                        float score=signalY(val);
                                        sumScores+=score;
                                        if(score>0.0 && wfRand(rng)*sumScores<score) {
                                            chosenValue=val;
                                            chosenDir=wi;
                                            chosenDist=dist;
                                            chosenLight=light;
                                            chosenScore=score;
                                        }
                                    }
                                }
                            }
                            if(chosenScore>0.0) {
                                V org=p+sign(dot(offsetNormal,chosenDir))*offsetNormal*1e-5;
                                V val=chosenValue*(sumScores/chosenScore);
                                if(wfLoad(studioBase+1u+4u*chosenLight).w<4.0)
                                    val*=wfNativeShadow(org,chosenDir,chosenDist-2e-5,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                                wfAdd(size,i,val,bounce,1.0);
#ifdef WF_LIGHT_LAYERS
                                wfLayerAdd(size,i,chosenLight,bounce,val);
#endif
                            }
                        }
#endif
                        V g=ns;
                        if(alphaG>0.0) {
                            V v=-d.xyz;
                            V vh=normalize(alphaG*v+(1.0-alphaG)*dot(ns,v)*ns);
                            V tg=normalize(cross(ns,abs(ns.z)<.99 ? V(0,0,1) : V(0,1,0)));
                            float z=1.0-wfRand(seed)*(1.0+dot(ns,vh));
                            float phi=6.28318530718*wfRand(seed);
                            V h=vh+z*ns+sqrt(max(0.0,1.0-z*z))*(cos(phi)*tg+sin(phi)*cross(ns,tg));
                            V m=alphaG*h+(1.0-alphaG)*dot(h,ns)*ns;
                            if(dot(m,m)>1e-20) g=normalize(m);
                        }
                        float ci=sfClamp(-dot(d.xyz,g));
                        float ct2=1.0-eta*eta*(1.0-ci*ci);
                        float ct=sqrt(max(0.0,ct2));
                        float rs=(eta*ci-ct)/max(1e-8,eta*ci+ct);
                        float rp=(ci-eta*ct)/max(1e-8,ci+eta*ct);
                        bool transmit=ct2>0.0 && wfRand(seed)>=.5*(rs*rs+rp*rp);
#ifdef WF_GLASS_TINT
                        if(mappedTint) beta=incoming*(transmit ? glassTint : V(1,1,1));
#endif
                        nextDir=transmit ? eta*d.xyz+(eta*ci-ct)*g : reflect(d.xyz,g);
                        float side=transmit ? -1.0 : 1.0;
                        float co=side*dot(ns,nextDir);
                        if(co<=0.0 || side*dot(n,nextDir)<=0.0 || ci<=0.0) beta=V(0,0,0);
#ifdef WF_CYCLES_GLASS
                        else if(studio) {
#else
                        else if(diffuseLimit>=0.0) {
#endif
                            // Height-correlated Smith G2/G1. In the Cycles
                            // convention the refraction Jacobian cancels
                            // between evaluation and the sampled direction PDF.
                            float cv=max(1e-6,-dot(ns,d.xyz));
                            float a2=alphaG*alphaG;
                            float iv=cv+sqrt(cv*cv+a2*max(0.0,1.0-cv*cv));
                            float lo=sqrt(co*co+a2*max(0.0,1.0-co*co))-co;
                            beta*=(iv*co)/(iv*co+cv*lo);
#ifdef WF_GLASS_MIS
                            if(lamps>0u && alphaG>.01 && abs(eta-1.0)>1e-4) {
                                float fr=.5*(rs*rs+rp*rp);
                                float D=a2/sfSquare(1.0+(a2-1.0)*sfSquare(sfClamp(dot(ns,g))));
                                float jac=transmit ? ci*ct/max(1e-20,sfSquare(eta*ci-ct)) : .25;
                                float pdfB=2.0*D*jac*(transmit ? 1.0-fr : fr)/(3.14159265*iv);
#ifdef WF_GLASS_BVH
                                bool tree=lamps>1u && lamps<=32u && wfLoad(studioBase).w>0.0;
                                uint mask=tree ? wfLampMask(studioBase+1u+4u*lamps,p,nextDir,lamps) : 0u;
                                for(uint idx=0u;tree ? mask!=0u : idx<lamps;++idx) {
                                    uint k=tree ? wfLowBit(mask) : idx;
                                    mask&=mask-1u;
#else
                                for(uint k=0u;k<lamps;++k) {
#endif
                                    uint j=studioBase+1u+4u*k;
                                    F pos=wfLoad(j),flux=wfLoad(j+3u);
                                    bool clearLamp=pos.w>=4.0;
                                    if(clearLamp) pos.w-=4.0;
                                    V delta=pos.xyz-p;
                                    float dist,invPdf,scale=1.0;
                                    if(pos.w==2.0) {
                                        float cs=dot(pos.xyz,nextDir),r2=flux.w*flux.w;
                                        if(r2<=0.0 || cs<=0.0 || 1.0-cs*cs>r2) continue;
                                        scale=1.0/(3.14159265*r2);
                                        invPdf=1.0/(cs*scale);
                                        dist=1e30;
                                    } else if(pos.w>0.0) {
                                        float r2=flux.w*flux.w,d2=dot(delta,delta);
                                        float z=dot(delta,nextDir);
                                        if(r2<=0.0 || z<=0.0 || z*z*(d2+r2)<d2*d2) continue;
                                        dist=d2/z;
                                        scale=1.0/(3.14159265*r2);
#ifdef WF_GLASS_DISK
                                        invPdf=sqrt(d2)/(dist*dist*dist*scale);
#else
                                        invPdf=dist/(sqrt(d2)*(d2+r2)*scale);
#endif
                                    } else {
                                        V u=wfLoad(j+1u).xyz,v=wfLoad(j+2u).xyz;
                                        V area=cross(u,v);
                                        float projected=-dot(area,nextDir);
                                        if(projected<=0.0) continue;
                                        dist=-dot(area,delta)/projected;
                                        V q=cross(delta,nextDir);
                                        if(max(abs(dot(q,u)),abs(dot(q,v)))>.5*projected) continue;
                                        invPdf=projected/max(1e-16,dist*dist);
                                    }
                                    if(dist<=3e-5) continue;
                                    float ratio=float(lamps)*pdfB*invPdf;
                                    V amount=beta*flux.xyz*(scale*ratio/((4.0+ratio)*wfNorm));
                                    V origin=p+side*offsetNormal*1e-5;
                                    float smoothD=pos.w==1.0 ? wfLoad(j+1u).x : max(0.0,-flux.w);
                                    if(smoothD>0.0) amount*=dist*dist/(dist*dist+smoothD);
                                    if(!clearLamp)
                                        amount*=wfNativeShadow(origin,nextDir,dist-2e-5,studioBase,wfFiberThreshold(i,sampleNo,bounce));
                                    wfAdd(size,i,amount,bounce,1.0);
#ifdef WF_LIGHT_LAYERS
                                    wfLayerAdd(size,i,k,bounce,amount);
#endif
                                }
                            }
#endif
                        }
                        else beta*=(transmit ? eta*eta : 1.0)*(2.0*co)/
                            (co+sqrt(co*co+alphaG*alphaG*max(0.0,1.0-co*co)));
                    } else nextDir=reflect(d.xyz,n);
#else
                    nextDir=reflect(d.xyz,n);
                    if(kind==2u) {
                        float eta=dot(hit.xyz,d.xyz)<0.0 ? 1.0/ior : ior;
                        V t=refract(d.xyz,n,eta);
                        float r=(1.0-eta)/(1.0+eta);
                        float fr=r*r+(1.0-r*r)*pow(max(0.0,1.0+dot(n,d.xyz)),5.0);
                        if(dot(t,t)>0.0 && wfRand(seed)>=fr) {
                            nextDir=t;
                            beta*=eta*eta;
                        }
                    }
#endif
                }
                // Lower weight window at one diffuse continuation. The root
                // children approximate source importance without a light scan.
                if(weightWindow() && !last && bounce==1u && kind==0u && finish==0u &&
                   skin==0.0 && metal<=0.0 && wfLoad(studioBase).w>0.0) {
                    uint root=studioBase+1u+4u*uint(wfLoad(studioBase).x);
                    float leftId,rightId;
                    float source=wfTreeScore(root,root,p,n,leftId)+wfTreeScore(root+3u,root,p,n,rightId);
                    float importance=max(beta.x,max(beta.y,beta.z))*(.5+source/(1.0+source));
                    float prob=ceil(clamp(importance*8.0,.5,1.0)*256.0)/256.0;
                    uint draw=wfSeed(i)^sampleNo*0xd1b54a35u^0x159a55e5u;
                    bool keep=wfRand(draw)<prob;
                    if(windowStats()) wfAcc(wfHistory(size,i)+size,V(1,prob<1.0 ? 1.0 : 0.0,keep ? 0.0 : 1.0));
                    beta=keep ? beta/prob : V(0,0,0);
                }
                if(surfaceCache() && !last && bounce==0u && kind==0u && finish==0u &&
                   skin==0.0 && metal<=0.0 && min(tint.x,min(tint.y,tint.z))>.015 &&
                   bits(attr.w)!=0xffffffffu) {
                    V estimate;
                    if(surfaceQuery(size,i,sampleNo,p,n,bits(attr.w),tint,estimate)) {
                        wfAdd(size,i,estimate/wfNorm,1u,0.0);
                        beta=V(0,0,0);
                    }
                }
                if(!last && bounce==1u && (options&4194304u)!=0u) {
                    uint e=earBase(size,i);
                    F stats=wfLoad(e);
                    float survival=1.0;
                    float count=compactEar() ? floor(stats.z/65536.0) : stats.z;
                    if(kind==0u && count>=3.0 && stats.y>0.0) {
                        float budget=.02+.15*signalY(queueMean(i).xyz);
                        float factor=sqrt((stats.x+budget*budget)/(stats.y+1.0))/budget;
                        survival=clamp(factor,.55,1.0);
                    }
                    if(compactEar()) {
                        float q=ceil(survival*256.0);
                        survival=q/256.0;
                        stats.z=(count+1.0)*65536.0+(q-1.0);
                    } else {
                        stats.z+=1.0;
                        stats.w=survival;
                    }
                    wfStore(e,stats);
                    uint rr=wfSeed(i)^sampleNo*0xab7c31du^0x23d119adu;
                    beta=wfRand(rr)<survival ? beta/survival : V(0,0,0);
                }
#ifdef WF_SKIP_GI
                if(!last &&
#ifdef WF_AUTO_GI
                   bounce<=1u &&
#else
                   bounce==0u &&
#endif
                   kind==0u && finish==0u && skin<=0.0 && metal<=0.0 &&
                   max(beta.x,max(beta.y,beta.z))>0.0) {
                    V estimate;
                    if(reuseDiffuse(size,i,sampleNo,bits(attr.w),p,n,hit.w,estimate
#ifdef WF_TILE_GI
                        ,bounce
#endif
                    )) {
                        float scale=0.0;
#ifdef WF_RESIDUAL_GI
                        // C + B/q (X-C). Only scale future transport, never pending NEE.
                        uint coin=wfSeed(i)^sampleNo*0xb5297a4du^0x81db1243u;
                        float q=bounce==0u ? .625 : .875;
                        if(wfRand(coin)<q) scale=1.0/q;
#endif
                        wfAdd(size,i,estimate*((1.0-scale)/wfNorm),bounce+1u,0.0);
                        beta*=scale;
                    }
                }
#endif
#ifdef WF_SUFFIX_COST
                // A diffuse continuation can spawn both intersection and NEE work.
                // Use remaining depth and grazing direction before queue insertion.
                if(!last && bounce>0u && kind==0u && finish==0u && metal<=0.0 && skin<=0.0) {
                    float cost=float(wfDepth()-bounce-1u)+(abs(dot(n,nextDir))<.4 ? 1.0 : 0.0);
                    float peakBeta=max(beta.x,max(beta.y,beta.z));
                    float q=clamp(peakBeta*32.0/sqrt(cost),.5,1.0);
                    uint coin=wfSeed(i)^sampleNo*0xa24baed5u^bounce*0xc2b2ae35u^0x512bb63bu;
                    beta=wfRand(coin)<q ? beta/q : V(0,0,0);
                }
#endif
                // After NEE, thin low-throughput Studio continuations. The independent
                // draw does not perturb the emitter, lens or BSDF dimensions.
                if(studio && !last && kind==0u && finish!=4u && WF_ROUTE!=55 && wfResearch()==0u) {
                    float peak=max(beta.x,max(beta.y,beta.z));
                    float keep=clamp(peak*5.0,bounce==0u ? .625 : .25,1.0);
#if defined(WF_COST0) && defined(WF_COST1)
                    // Use completed samples only. The profile gives the
                    // dispatch fraction still pending after this vertex.
                    float floorKeep=bounce==0u ? .7 : .55;
                    // A min with a value bounded below by floorKeep cannot
                    // change these paths. Avoid gathering their RGB moments.
                    if(adaptive && bounce<2u && sampleNo>=4u && finish==0u &&
                       skin==0.0 && peak<.5 && keep>floorKeep) {
                        V m2=queueMoments(i,size).xyz;
                        float variance=max(0.0,signalY(m2))/float(sampleNo-1u);
                        float cost=float(bounce==0u ? WF_COST0 : WF_COST1)*.001;
                        // Luminance-weighted channel variance protects noisy pixels. Keep a
                        // floor even if rare transport has never been seen.
                        float target=max(2.0*peak,1.0-cost+variance*300.0);
                        keep=min(keep,max(target,floorKeep));
                    }
#endif
                    uint coin=wfSeed(i)^sampleNo*0xa24baed5u^bounce*0xc2b2ae35u^0x512bb63bu;
                    beta=wfRand(coin)<keep ? beta/keep : V(0,0,0);
                }
                // Thin only diffuse suffixes, after direct lighting. Independent
                // coin leaves the BSDF and light dimensions unchanged.
                if(WF_ROUTE==55 && !last && kind==0u && finish==0u && metal<=0.0 && skin<=0.0 && !specular) {
                    float peak=max(beta.x,max(beta.y,beta.z));
                    float reflectance=max(tint.x,max(tint.y,tint.z));
                    float keep=clamp(max(peak*5.0,reflectance*1.5),bounce==0u ? .75 : .5,1.0);
                    if(keep<1.0 && peak>0.0) {
                        uint toss=wfSeed(i)^sampleNo*0x9368e53du^bounce*0x91e10da5u^0xd8a7512bu;
                        beta=wfRand(toss)<keep ? beta/keep : V(0,0,0);
                    }
                }
#ifdef WF_TERMINAL_AUDIT
                if(studio && (studioWord()&1048576u)!=0u && bounce+2u==wfDepth() &&
                   max(beta.x,max(beta.y,beta.z))>0.0)
                    wfAcc(wfHistory(size,i),V(1,0,0));
#endif
#if defined(WF_TERMINAL_EMISSION) && defined(WF_TERMINAL_SELECT)
                // Only the last continuation is affected. NEE weights above
                // already belong to the current vertex. Proxy misses retain
                // support since centroid clusters do not bound geometry.
                if(studio && bounce+2u==wfDepth() && kind==0u &&
                   max(beta.x,max(beta.y,beta.z))>0.0 && wfLoad(studioBase).x>=5.0 &&
                   wfLoad(studioBase+6u).w==-1705.0) {
                    uint groups=min(min(8u,(uint(wfLoad(studioBase).x)-2u)/3u),uint(wfLoad(studioBase+7u).w));
                    float peak=max(beta.x,max(beta.y,beta.z));
                    float keep=clamp(peak*2.0,.25,1.0);
#if WF_TERMINAL_SELECT >= 2
                    keep=clamp(peak,.125,1.0);
#endif
                    for(uint g=0u;g<groups && keep<1.0;++g) {
                        uint j=studioBase+10u+12u*g;
                        V delta=V(wfLoad(j).w,wfLoad(j+1u).w,wfLoad(j+4u).w)-p;
                        float r=wfLoad(j+5u).w;
                        float axial=max(0.0,dot(delta,nextDir));
#if WF_TERMINAL_SELECT >= 2
                        if(dot(delta,delta)-axial*axial<=r*r) keep=1.0;
#else
                        if(dot(delta,delta)-axial*axial<=2.25*r*r) keep=1.0;
#endif
                    }
                    uint coin=wfSeed(i)^sampleNo*0x73a4c75du^0x8642b19fu;
#ifdef WF_TERMINAL_AUDIT
                    if(keep<1.0 && (studioWord()&1048576u)!=0u)
                        wfAcc(wfHistory(size,i),V(0,1,0));
#endif
                    beta=wfRand(coin)<keep ? beta/keep : V(0,0,0);
                }
#endif
                // Preserve local emission and next event estimation at the limit.
                // A perturbed diffuse normal cannot send reflection through
                // the opposite side of the original surface.
                if(studio && kind==0u && finish!=4u && skin==0.0 && dot(nextDir,offsetNormal)<=0.0)
                    beta=V(0,0,0);
                if(diffuseLimit>=0.0 && kind==0u && finish==0u) diffuseDepth+=1.0;
                if(!last && max(beta.x,max(beta.y,beta.z))>0.0) {
#ifdef WF_TERMINAL_AUDIT
                    if(studio && (studioWord()&1048576u)!=0u && bounce+2u==wfDepth())
                        wfAcc(wfHistory(size,i),V(0,0,1));
#endif
                    if(primarySplit) {
                        uint addr=wfSpec(size,i);
                        float share=specular ? 16777215.0 : wfShare(nextSpec,nextResponse);
                        wfStore(addr,F(wfLoad(addr).xyz,share));
                    }
                    float rayTag=kind!=0u ? 1.0 : 0.0;
#ifdef WF_MESH_NEE
                    if(meshWeight>0.0) rayTag=-meshWeight;
#endif
#if defined(WF_GLASS_PATH_TYPE) || (defined(WF_EMISSION_AUDIT) && !defined(WF_REFLECT_CLEAR))
                    // Both delta tags retain the emitter MIS bypass. A glass
                    // reflection, including TIR, is still a Blender reflection.
                    if(studio && kind!=0u && dot(offsetNormal,nextDir)>0.0) rayTag=2.0;
#endif
                    wfSaveTaggedRay(size,i,p+offsetNormal*(dot(offsetNormal,nextDir)<0.0 ? -1e-5 : 1e-5),
                        normalize(nextDir),beta,pdf,rayTag,diffuseLimit>=0.0 ? 1.0+diffuseDepth : 1.0);
#ifdef WF_RECEIVER_GUIDE
                    if(emitterTag>1.0) {
                        uint originSlot=wfRaySlot(size,i,0u);
                        wfStore(originSlot,F(wfLoad(originSlot).xyz,emitterTag));
                    }
#endif
#ifdef WF_PATH_RESERVOIR
                    if(bounce==0u && kind==0u && finish==0u && metal<=0.0 && skin<=0.0 &&
                       min(beta.x,min(beta.y,beta.z))>.02) {
                        uint j=pathRecord(size,i);
                        wfStore(j,F(p,floats(wfOct(n))));
                        wfStore(j+size,F(beta,-float(sampleNo+1u)));
                        wfStore(j+3u*size,F(0,0,0,0));
                    }
#endif
#ifdef WF_SPATIAL_GI
                    if(bounce==0u && kind==0u && finish==0u && metal<=0.0 && skin<=0.0) {
                        uint octN=wfOct(n);
                        uint tag=((octN>>4u)&4095u)|((octN>>20u)<<12u);
                        F originTag=wfLoad(wfRaySlot(size,i,0u));
                        originTag.w=float(min(tag,16777214u)+2u);
                        wfStore(wfRaySlot(size,i,0u),originTag);
                    }
#endif
                    continuing=true;
                }
            }
            if(!continuing) wfStore(wfRaySlot(size,i,0u),F(0,0,0,0));
        }
    }
#ifdef WF_TEST_SPLIT
    if(phase==0u && i<size) wfStore(6u*size+i,floats(U(live ? (bin==3u ? 2u : 1u) : 0u,0u,0u,0u)));
    if(phase==1u && live) wfEnqueue(size,i,1u,1u);
    return;
#endif
    if(fusedShadow && phase==1u) return;
    if(!worldQueue && WF_ROUTE==53) {
        if(base+lane<size) wfEnqueue(size,base+lane,3u,live ? 256u|(bin<<6u)|(i&63u) : 0u);
        return;
    }
    if(!worldQueue && words) {
        if(!wfCompactWord(uint(WF_ROUTE),phase)) {
            if(base+lane<size) wfEnqueue(size,base+lane,phase,live ? 64u|(i&63u) : 0u);
            return;
        }
        if(lane==0u) wfCounts=0u;
        WF_SYNC;
        uint old=0u;
        if(live) { WF_ADD(wfCounts,1u<<(8u*bin),old); }
        WF_SYNC;
        uint prefix=wfCounts*0x01010101u;
        uint count=prefix>>24u;
        if(live) {
            uint shift=8u*bin;
            uint slot=((old>>shift)&255u)+(((prefix<<8u)>>shift)&255u);
            wfEnqueue(size,base+slot,phase,(count<<6u)|(i&63u));
        } else if(count==0u && lane==0u && base<size) wfEnqueue(size,base,phase,0u);
        return;
    }
    if(stream && phase==1u) {
        // One packed reservation for shadow and continuation. Each byte
        // counts at most 64 lanes, so the low byte cannot carry.
        if(lane==0u) wfCounts=0u;
        WF_SYNC;
        uint addend=(live ? 1u : 0u)+(continuing ? 256u : 0u), pos=0u;
#ifdef WF_PAIR_BALLOT
        // Keep shadow and continuation independent even when both bits are set.
        uvec4 shadowMask=subgroupBallot(live);
        uvec4 nextMask=subgroupBallot(continuing);
        uint pairCount=subgroupBallotBitCount(shadowMask) |
                       (subgroupBallotBitCount(nextMask)<<8u);
        uint pairPrior=0u;
        if(WF_FIRST && pairCount!=0u) { WF_ADD(wfCounts,pairCount,pairPrior); }
        pos=WF_READ(pairPrior)+(subgroupBallotExclusiveBitCount(shadowMask) |
                               (subgroupBallotExclusiveBitCount(nextMask)<<8u));
#else
        WF_RESERVE(wfCounts,addend,pos)
#endif
        WF_SYNC;
        if(lane==0u && (wfCounts&255u)!=0u)
            wfStart=wfReserve(wfHeader(size,record),wfCounts&255u);
        if(lane==1u && (wfCounts>>8u)!=0u)
            wfNext=wfReserve(wfHeader(size,record+1u),wfCounts>>8u);
        WF_SYNC;
        if(live) wfEnqueue(size,wfStart+(pos&255u),1u,i);
        if(continuing) wfEnqueue(size,wfNext+(pos>>8u),2u,i);
        return;
    }
    if(worldQueue && phase==1u && !last) {
        if(lane==0u) wfNext=0u;
        WF_SYNC;
        uint pos=0u;
        WF_RESERVE(wfNext,continuing ? 1u : 0u,pos)
        WF_SYNC;
        if(lane==0u && wfNext>0u) wfStart=wfReserve(wfHeader(size,record+1u),wfNext);
        WF_SYNC;
        if(continuing) wfEnqueue(size,wfStart+pos,2u,i);
        WF_SYNC;
    }
    if(lane==0u) wfCounts=0u;
    WF_SYNC;
#if defined(WF_RADIX) || defined(WF_S8_QUEUE)
    // One binary digit, unordered within a bin. Independent cursors grow
    // inward so neither a histogram dispatch nor a spinning look-back is needed.
#ifdef WF_S8_QUEUE
    if(splitShadow && phase==1u) {
        bool back=false;
        if(live) back=!wfSelectedRegion(size,samples,i);
#else
    if(worldQueue && phase==1u) {
        bool back=false;
        if(live) back=wfLoad(5u*size+i).x<0.0;
#endif
        uint prior=0u;
        WF_RESERVE(wfCounts,live ? (back ? 256u : 1u) : 0u,prior)
        WF_SYNC;
#ifdef WF_S8_LOCAL
        // One global reservation for two adjacent group-local ranges.
        uint front=wfCounts&255u;
        uint lengthBoth=front+(wfCounts>>8u);
        if(lane==0u && lengthBoth!=0u) wfStart=wfReserve(wfHeader(size,record),lengthBoth);
        WF_SYNC;
        if(live) {
            uint offset=back ? front+(prior>>8u) : (prior&255u);
            wfEnqueue(size,wfStart+offset,1u,back ? i : (i|0x80000000u));
        }
#else
        if(lane==0u) {
#ifdef WF_S8_QUEUE
            uint addr=2u*sampleNo;
#else
            uint addr=2u*(record/3u);
#endif
            uint a=wfCounts&255u,b=wfCounts>>8u;
            uint left=0u,right=0u;
            if(a>0u) { WF_ADD(WF_AUX(addr),a,left); }
            if(b>0u) { WF_ADD(WF_AUX(addr+1u),b,right); }
            wfStart=left; wfNext=right;
            if(a+b>0u) wfReserve(wfHeader(size,record),a+b);
        }
        WF_SYNC;
#ifdef WF_DIGITS
        i|=sortTag;
#endif
        if(live) wfEnqueue(size,back ? size-1u-wfNext-(prior>>8u) : wfStart+(prior&255u),1u,i);
#endif
        return;
    }
#endif
    uint rank=0u;
#if defined(WF_PAIR_BALLOT)
    uint total=0u, prior=0u;
    for(uint b=0u;b<4u;++b) {
        uvec4 mask=subgroupBallot(live && bin==b);
        total|=subgroupBallotBitCount(mask)<<(8u*b);
        rank|=subgroupBallotExclusiveBitCount(mask)<<(8u*b);
    }
    if(WF_FIRST && total!=0u) { WF_ADD(wfCounts,total,prior); }
    rank+=WF_READ(prior);
#elif WF_LANES==1 || WF_LANES==3
    // Packed totals still need only one atomic per nonempty wave.
    uint total=WaveActiveSum(live ? 1u<<(8u*bin) : 0u), prior=0u;
    if(WaveIsFirstLane() && total!=0u) InterlockedAdd(wfCounts,total,prior);
    prior=WaveReadLaneFirst(prior);
#if WF_LANES==1
    // Execute the ballots in converged control flow, including holes.
    [unroll] for(uint b=0;b<4;++b)
        rank|=WavePrefixCountBits(live && bin==b)<<(8u*b);
#else
    uint4 partition=WaveMatch(bin);
    rank=WaveMultiPrefixCountBits(live,partition)<<(8u*bin);
#endif
    rank+=prior;
#else
#if WF_LANES==4
    // Index by physical lane, not by the reordered logical pixel.
    if(base+lane<size) {
        uint address=wfHistory(size,base+lane)+size;
        float4 oldCounts=record==0u ? float4(0,0,0,0) : wfLoad(address);
        uint firstLive=wfLeader(WaveActiveBallot(live));
        wfStore(address,oldCounts+float4(live ? 1 : 0,live && WaveGetLaneIndex()==firstLive ? 1 : 0,matVisits));
    }
#endif
    WF_RESERVE(wfCounts,live ? 1u<<(8u*bin) : 0u,rank)
#endif
    WF_SYNC;
    uint prefix=wfCounts*0x01010101u;
    uint count=prefix>>24u;
    uint peak=max(max(wfCounts&255u,(wfCounts>>8u)&255u),max((wfCounts>>16u)&255u,wfCounts>>24u));
    // Bypass sorting for dense, nearly homogeneous blocks. Partial blocks
    // must still compact holes, including the last block of the film.
    bool identity=!forceSort && count==64u && peak>=60u;
    if(worldQueue) {
        if(lane==0u && count>0u) wfStart=wfReserve(wfHeader(size,record),count);
        WF_SYNC;
        if(live) {
            uint shift=8u*bin;
            uint slot=identity ? lane : ((rank>>shift)&255u)+(((prefix<<8u)>>shift)&255u);
            wfEnqueue(size,wfStart+slot,phase,i);
        }
    } else if(identity || count==0u) {
        if(lane==0u) wfStore(6u*size+base,floats(U(0u,identity ? 65u : 0u,0u,0u)));
    } else if(live) {
        uint shift=8u*bin;
        uint slot=((rank>>shift)&255u)+(((prefix<<8u)>>shift)&255u);
        wfStore(6u*size+base+slot,floats(U(i,count,0u,0u)));
    }
}
