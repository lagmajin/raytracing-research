vec4 wfLoad(uint i){return uintBitsToFloat(state[i]);}
void wfStore(uint i,vec4 v){state[i]=floatBitsToUint(v);}
void wfAcc(uint i,vec3 c){wfStore(i,wfLoad(i)+vec4(c,0));}
vec3 wfForward(){return params.forwardAspect.xyz;}
vec3 wfLensOffset(float x,float y){return x*params.right.xyz+y*params.up.xyz;}
vec3 wfEye(){return params.eyeScale.xyz;}
vec3 wfCamera(uint i,float a,float b) {
    uint w=uint(imageSize(outputImage).x);
    return cameraRay(vec2(i%w,i/w)+vec2(a,b),imageSize(outputImage));
}
vec3 wfSky(uint i,vec3 d){return environmentLight(i,d,vec3(1),1u,wfEye());}
uint wfLights(){return sceneLights();}
#ifdef WF_HOT_BIN
// Alias the padded tail following five vec4s per light.
#ifdef WF_VECTOR_BIN
layout(std430,set=0,binding=9) readonly buffer BinWords { uvec4 wfBinWords[]; };
uint wfHotBin(uint mid){
    uvec4 bins=wfBinWords[5u*wfLights()+(mid>>2u)];
    return bins[mid&3u];
}
#else
layout(std430,set=0,binding=9) readonly buffer BinWords { uint wfBinWords[]; };
uint wfHotBin(uint mid){return wfBinWords[20u*wfLights()+mid];}
#endif
#endif
uint wfSeed(uint i){return i;}
vec3 wfEmitter(vec4 a,vec3 outgoing,out float projected) {
    TriangleData tri=triangles[floatBitsToUint(a.w)];
    projected=tri.normal.w*max(0.,dot(normalize(tri.normal.xyz),outgoing));
    MaterialData m=sceneMaterial(tri.ids.y);
    return m.emission.rgb*(m.finishData.z!=0u ? hitScale(tri.ids.x,outgoing) : 1.0);
}
vec3 wfLight(uint k,vec3 p,float u,float v,out vec3 d,out float t,out float projected) {
    LightData l=lights[k];
    vec3 a,b,c;
#ifdef WF_SHARE_EMITTER
    if(subgroupAllEqual(k)) {
        a=b=c=vec3(0);
        if(gl_SubgroupInvocationID==subgroupBroadcastFirst(gl_SubgroupInvocationID))
            trianglePositions(l.meta.y,triangles[l.meta.y],a,b,c);
        a=subgroupBroadcastFirst(a);
        b=subgroupBroadcastFirst(b);
        c=subgroupBroadcastFirst(c);
    } else
#endif
    trianglePositions(l.meta.y,triangles[l.meta.y],a,b,c);
    d=samplePoint(l,a,b,c,vec2(u,v))-p;
    t=length(d); d/=max(t,1e-8);
    projected=l.positionArea.w*max(0.,dot(l.normal.xyz,-d));
    return profileScale(l,-d)*l.emission.rgb*projected/max(t*t,1e-16);
}
bool wfProxyVisible(vec3 o,vec3 d,float t) {
    rayQueryEXT q;
    rayQueryInitializeEXT(q,sceneAS,gl_RayFlagsOpaqueEXT|gl_RayFlagsTerminateOnFirstHitEXT,255u,o,1e-6,d,t);
    while(rayQueryProceedEXT(q)) {}
    return rayQueryGetIntersectionTypeEXT(q,true)==gl_RayQueryCommittedIntersectionNoneEXT;
}
bool wfProxyHit(vec3 o,vec3 d,float low,float high,out vec4 h,out vec4 a,out uint bin) {
    rayQueryEXT q;
    rayQueryInitializeEXT(q,sceneAS,gl_RayFlagsOpaqueEXT,255u,o,low,d,high);
    while(rayQueryProceedEXT(q)) {}
    bin=0u;
    if(rayQueryGetIntersectionTypeEXT(q,true)!=gl_RayQueryCommittedIntersectionTriangleEXT) return false;
    uint index=RT_PRIMITIVE(q,true)+rayQueryGetIntersectionInstanceCustomIndexEXT(q,true);
    uint mid=triangles[index].ids.y;
#ifdef WF_HOT_BIN
    bin=wfHotBin(mid);
#else
    uint k=materials[mid].kind;
    bin=k==5u ? (materials[mid].finishData.x==2u ? 2u : 1u) : k==0u ? 0u : 3u;
#endif
    h=vec4(normalize(triangles[index].normal.xyz),rayQueryGetIntersectionTEXT(q,true));
    a=vec4(rayQueryGetIntersectionBarycentricsEXT(q,true),uintBitsToFloat(mid),uintBitsToFloat(index));
    return true;
}
layout(constant_id=117) const uint wfFixedFlags=0xffffffffu;
layout(constant_id=118) const float wfFixedSun=0.0;
layout(constant_id=119) const float wfFixedPanel=0.0;
layout(constant_id=116) const uint wfDaylightCount=0u;
layout(constant_id=115) const bool WF_FLAT_MATERIAL=false;
layout(constant_id=114) const bool WF_WRAP_ONCE=false;
#if defined(WF_NTC) || defined(WF_RGB8)
vec3 studioTex(MaterialData m,vec2 uv) {
    ivec2 dim=ivec2(m.textureWidth,m.textureHeight);
    if(dim.x==0) return vec3(1);
    vec2 p=fract(uv*m.uvTransform.xy+m.uvTransform.zw)*vec2(dim)-.5;
    vec2 f=fract(p);
#if defined(WF_RGB8) && defined(WF_CLEAR_SHADOW)
    // Each axis has just two tap coordinates. fract puts floor(p) in
    // [-1, dim-1], so only the lower tap can underflow and only the
    // upper tap can overflow, including for one-texel dimensions.
    ivec2 lo=ivec2(floor(p)), hi=lo+1;
    lo=mix(lo,dim-1,lessThan(lo,ivec2(0)));
    hi=mix(hi,ivec2(0),greaterThanEqual(hi,dim));
    uvec4 ids=uvec4(lo.x,hi.x,lo.x,hi.x)+uvec4(lo.y,lo.y,hi.y,hi.y)*uint(dim.x);
    vec3 c[4];
    for(uint j=0u;j<4u;++j) {
        uint idx=ids[j];
#else
    vec3 c[4];
    for(uint j=0u;j<4u;++j) {
        // fract bounds either bilinear tap to [-1, dimension].
        ivec2 q=ivec2(floor(p))+ivec2(j&1u,j>>1u);
        if(WF_WRAP_ONCE) {
            q=mix(q,q+dim,lessThan(q,ivec2(0)));
            q=mix(q,q-dim,greaterThanEqual(q,dim));
        } else q=wrapTexel(q,dim);
        uint idx=uint(q.y*dim.x+q.x);
#endif
#ifdef WF_RGB8
#ifdef WF_TEST_NEIGHBOR
        // Four adjacent RGBA8 texels occupy one storage word. Broadcast
        // the packed bits, not the UV-dependent filtered value.
        uint addr=m.textureOffset+idx/4u;
        uint first=subgroupBroadcastFirst(addr);
        bool owner=subgroupBallotFindLSB(subgroupBallot(true))==gl_SubgroupInvocationID;
        uvec4 blockBits=uvec4(0);
        if(addr!=first || owner) blockBits=floatBitsToUint(readTexel(addr));
        uvec4 commonTexels=subgroupBroadcastFirst(blockBits);
        c[j]=unpackUnorm4x8((addr==first ? commonTexels : blockBits)[idx&3u]).xyz;
#else
        c[j]=unpackUnorm4x8(floatBitsToUint(readTexel(m.textureOffset+idx/4u)[idx&3u])).xyz;
#endif
#else
        uint pairBits=floatBitsToUint(readTexel(m.textureOffset+idx/8u)[(idx>>1u)&3u]);
        uint z=(pairBits>>((idx&1u)*16u))&65535u;
        if(m.emission.w < -1.5 && m.kind==4u) {
            float x=float(z&63u);
            vec2 qv=vec2(float((z>>6u)&31u),float(z>>11u))-16.0;
            vec2 slope=qv*(.0625/13.0)+max(qv-13.,vec2(0,0))*(.4375/2.-.0625/13.)
                       -max(-qv-13.,vec2(0,0))*(.4375/3.-.0625/13.);
            c[j]=vec3(x*(.25/47.)+max(0.,x-47.)*(.75/16.-.25/47.),.5+slope);
            continue;
        }
        // Inverse quantizer: channel-wise linear skip plus one fitted ReLU.
        vec3 v=vec3(z&31u,(z>>5u)&63u,z>>11u);
        vec3 h=vec3(112,116,112)/255.0;
        vec3 k=vec3(16,32,16);
        c[j]=v*(h/k)+max(v-k,vec3(0,0,0))*((1.0-h)/(k-1.0)-h/k);
#endif
    }
    return mix(mix(c[0],c[1],f.x),mix(c[2],c[3],f.x),f.y);
}
#else
vec3 studioTex(MaterialData m,vec2 uv) { return sampleAlbedo(m,uv,vec2(0)); }
#endif
#ifdef WF_CLEAR_SHADOW
// OBJ export flips Blender V, so the bitangent follows decreasing OBJ V.
vec3 glassNormal(vec3 n,vec3 e1,vec3 e2,vec2 du,vec2 dv,vec2 xy) {
    float det=du.x*dv.y-du.y*dv.x;
    if(abs(det)<1e-12) return n;
    vec3 t=(e1*dv.y-e2*du.y)*sign(det);
    t-=n*dot(t,n);
    if(dot(t,t)<1e-16) return n;
    t=normalize(t);
    vec3 b=cross(n,t);
    if(dot(b,(e1*dv.x-e2*du.x)*sign(det))<0.0) b=-b;
    return normalize(n*sqrt(max(1e-6,1.0-dot(xy,xy)))+t*xy.x+b*xy.y);
}
#endif
vec3 wfSurface(vec4 a,vec3 ray,inout vec3 ng,out vec3 axis,out uint finish,out float rough,out uint kind,out float ior,out vec3 glow,out float skin,out float metal,out vec3 transmission) {
    glow=vec3(0); skin=0.; metal=-1.0; transmission=vec3(0);
#ifdef WF_PARTITION
    // Partition only currently shading lanes. UV and geometry remain per hit.
    uint id=floatBitsToUint(a.z);
    uvec4 peers=subgroupPartitionNV(id);
    uint leader=subgroupBallotFindLSB(peers);
    MaterialData m;
    if(gl_SubgroupInvocationID==leader) m=sceneMaterial(id);
    m.diffuse=subgroupShuffle(m.diffuse,leader);
    m.emission=subgroupShuffle(m.emission,leader);
    m.uvTransform=subgroupShuffle(m.uvTransform,leader);
    m.kind=subgroupShuffle(m.kind,leader);
    m.textureOffset=subgroupShuffle(m.textureOffset,leader);
    m.textureWidth=subgroupShuffle(m.textureWidth,leader);
    m.textureHeight=subgroupShuffle(m.textureHeight,leader);
    m.coeff[0]=subgroupShuffle(m.coeff[0],leader);
    m.coeff[1]=subgroupShuffle(m.coeff[1],leader);
    m.finishData=subgroupShuffle(m.finishData,leader);
#else
    MaterialData m=sceneMaterial(floatBitsToUint(a.z));
#endif
    kind=m.kind==1u ? 3u : m.kind==2u ? 4u : m.kind==3u ? 1u : m.kind==4u ? 2u : 0u;
    ior=m.diffuse.w;
    axis=vec3(0);
    rough=m.emission.w;
    finish=m.finishData.w==0u ? 0u : m.finishData.x;
    if(m.kind==5u && m.finishData.x==0u) { finish=3u; rough=max(rough,.001); }
    if(m.finishData.x==4u) {
        TriangleData face=triangles[floatBitsToUint(a.w)];
        vec3 u=face.b.xyz-face.a.xyz, v=face.c.xyz-face.a.xyz;
        axis=sfAxis(ng,dot(u,u)>dot(v,v) ? u : v);
        finish=4u;
    } else if(finish!=0u && finish!=3u) {
        uint primitive=triangles[floatBitsToUint(a.w)].ids.x;
        axis=sfAxis(ng,readTexel(m.finishData.w-1u+primitive).xyz);
    }
    if(finish==4u) { transmission=m.coeff[0].xyz; return m.diffuse.rgb; }
    if(kind==3u) return m.emission.rgb;
    if(kind==4u && m.diffuse.w<0.0 && m.textureWidth!=0u) {
        ray=reflect(ray,ng);
        float phi=abs(ray.x)+abs(ray.z)>0.0 ? atan(ray.z,ray.x) : 0.0;
        vec2 sky=vec2(.5+phi*.159154943,clamp(acos(clamp(ray.y,-1.,1.))*.318309886,.002,.998));
        return m.diffuse.rgb*studioTex(m,sky);
    }
#if defined(WF_NTC) || defined(WF_RGB8)
    // studioTex returns white for an absent texture; no UV fetch needed.
    if(WF_FLAT_MATERIAL && m.textureWidth==0u && kind!=0u) {
        if(kind==2u) rough=0.0;
        return m.diffuse.rgb;
    }
#endif
    vec3 n;
    vec2 uv;
    triangleAttributes(floatBitsToUint(a.w),vec3(1.-a.x-a.y,a.xy),n,uv);
    if(kind==0u) {
        if(dot(n,ng)<0.0) n=-n;
        if(dot(n,ray)<0.0 && dot(n,ng)>0.0) ng=n;
    }
    if(kind==2u) {
        vec3 packedMap=m.textureWidth>0u ? studioTex(m,uv) : vec3(0);
        rough=packedMap.r;
#ifdef WF_CLEAR_SHADOW
        if(m.emission.w<0.0 && m.textureWidth>0u) {
            uint idG=floatBitsToUint(a.w);
            TriangleData face=triangles[idG];
            uint j=idG*3u*vertexStrideWords+normalWord+3u;
            vec2 p=vec2(vertexWords[j],vertexWords[j+1u]);
            j+=vertexStrideWords;
            vec2 u=vec2(vertexWords[j],vertexWords[j+1u])-p;
            j+=vertexStrideWords;
            vec2 v=vec2(vertexWords[j],vertexWords[j+1u])-p;
            axis=glassNormal(ng,face.b.xyz-face.a.xyz,face.c.xyz-face.a.xyz,u,v,packedMap.gb*2.0-1.0);
        }
#endif
        return m.diffuse.rgb;
    }
    if((uint(params.up.w)&512u)!=0u && kind==0u && m.textureWidth>0u && m.diffuse.w<0.0) {
        ior=-m.diffuse.w;
        // Keep bilinear taps inside each atlas quadrant.
        vec2 inset=1.0/vec2(m.textureWidth,m.textureHeight);
        uv=clamp(fract(uv),inset,1.0-inset)*.5;
#ifdef WF_TEST_SHARE
        vec3 props,c;
        uvec3 key=uvec3(floatBitsToUint(a.z),floatBitsToUint(uv));
        bool leader=subgroupBallotFindLSB(subgroupBallot(true))==gl_SubgroupInvocationID;
        bool reuse=all(equal(key,subgroupBroadcastFirst(key)));

        props=glow=c=vec3(0,0,0);
        if(leader || !reuse) {
            props=studioTex(m,uv+vec2(0,.5));
            glow=4.*studioTex(m,uv+vec2(.5,0));
            c=studioTex(m,uv);
        }
        props=reuse ? subgroupBroadcastFirst(props) : props;
        glow=reuse ? subgroupBroadcastFirst(glow) : glow;
        c=reuse ? subgroupBroadcastFirst(c) : c;
#else
        // Reserved Studio atlas metadata: constant roughness and Mix factor.
        vec3 props;
        if(m.diffuse.r<1.0)
            props=vec3(m.diffuse.gb,0.0);
        else props=studioTex(m,uv+vec2(0,.5));
        if(m.diffuse.r==1.0 || m.diffuse.r==0.125) glow=4.*studioTex(m,uv+vec2(.5,0));
        vec3 c=studioTex(m,uv);
#endif
        vec3 extra=studioTex(m,uv+.5);
        // Packed R carries roughness or tint. GB retain tangent slopes.
        if(m.diffuse.r==0.5) {
            props=vec3(extra.r,1.0,0.0);
            extra.r=.75;
        }
        skin=props.b;
        // Signed XY around byte 128. Restore slopes after bilinear interpolation.
        bool narrowMix=m.diffuse.r==.984375 || m.diffuse.r==.9921875;
        if(narrowMix) {
            extra.gb=.5+(extra.gb*255.0-128.0)*(m.diffuse.r==.9921875 ? 0.5/4064.0 : 0.5/254.0);
        }
        bool packedMix=narrowMix || m.diffuse.r==.375 || m.diffuse.r==.625 || m.diffuse.r==.875 || m.diffuse.r==.9375 || m.diffuse.r==.96875;
        bool painted=packedMix || (extra.r>.999 && extra.g<.001 && (abs(extra.b-.45)<.006 || abs(extra.b-.55)<.006) && skin==0.0);
        if(packedMix) {
            // Use tint and slopes in place, without a round trip via emission.
            transmission.x=-5.0-clamp(extra.r,0.0,1.0);
            transmission.z=(narrowMix || m.diffuse.r==.96875) ? 4.0 : m.diffuse.r==.9375 ? 3.0 : m.diffuse.r==.875 ? 2.0 : m.diffuse.r==.625 ? 1.0 : 0.0;
            extra.r=1.0;
            glow*=0.0;
        } else if(painted) {
            extra.gb=glow.rg*.25;
            transmission.x=(extra.b<.5 ? -5.0 : -1.0)-clamp(glow.b*.25,0.0,1.0);
            glow*=0.0;
        }
#ifdef WF_CLEAR_SHADOW
        if(skin>0.) c=mix(c,extra,skin);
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
                if((narrowMix ? abs(extra.g-.5)+abs(extra.b-.5)>1e-7 : extra.g+extra.b>0.0) && floatBitsToUint(a.w)!=0xffffffffu) {
                    uint idG=floatBitsToUint(a.w);
                    TriangleData face=triangles[idG];
                    uint j=idG*3u*vertexStrideWords+normalWord+3u;
                    vec2 p=vec2(vertexWords[j],vertexWords[j+1u]);
                    j+=vertexStrideWords;
                    vec2 u=vec2(vertexWords[j],vertexWords[j+1u])-p;
                    j+=vertexStrideWords;
                    vec2 v=vec2(vertexWords[j],vertexWords[j+1u])-p;
                    axis=glassNormal(ng,face.b.xyz-face.a.xyz,face.c.xyz-face.a.xyz,u,v,extra.gb*2.0-1.0);
                }
            }
        }
#else
        if(skin>0.0) c=mix(c,extra,skin);
#endif
        rough=clamp(props.r*props.r,(finish==6u || painted) ? .001 : .025,1.0);
        metal=clamp(props.g,0.0,1.0);
        return c;
    }
    return m.diffuse.rgb*studioTex(m,uv);
}
layout(constant_id=88) const int WF_ROUTE=0;
layout(constant_id=84) const uint WF_PHASE=0u;
layout(constant_id=85) const int WF_HAIR=0;
layout(constant_id=86) const int WF_LINK=0;
layout(constant_id=87) const int WF_BOUNCE=0;
#ifdef WF_SM
// One atomic per active subgroup. The last entry catches unexpected SM IDs.
void wfRecordSM(uint phase,bool activeLane) {
    uint count=subgroupBallotBitCount(subgroupBallot(activeLane));
    if(subgroupElect() && count!=0u)
        atomicAdd(state[uint(state.length())-257u+min(gl_SMIDNV,256u)][phase],count);
}
#endif
#include "../include/path_wave.inc"
void main() {
    uvec2 dim=uvec2(imageSize(outputImage));
    uint base=(gl_WorkGroupID.y*gl_NumWorkGroups.x+gl_WorkGroupID.x)*gl_WorkGroupSize.x*gl_WorkGroupSize.y;
    uint i=base+gl_LocalInvocationIndex;
    if(base>=dim.x*dim.y) return;
    if(params.meta.z==0xffffffffu) {
        if(i<dim.x*dim.y) imageStore(outputImage,ivec2(i%dim.x,i/dim.x),wfLoad(i));
        return;
    }
    wfRun(base,gl_LocalInvocationIndex,dim.x*dim.y,params.meta.z,uint(params.right.w),sceneSamples(),(wfFlags()&1u)!=0u,params.meta.z/3u==(scenePaths()&0x7ffffu));
}
