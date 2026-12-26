#include "rt.hpp"
#include <embree4/rtcore.h>
#include <stdexcept>
#include <type_traits>

namespace rt {
namespace {
struct Vertex { float x,y,z,w; };
Vertex vertex(Vec p,double w=0) {
    Vertex v{float(p.x),float(p.y),float(p.z),float(w)};
    if(!std::isfinite(v.x)||!std::isfinite(v.y)||!std::isfinite(v.z)||!std::isfinite(v.w))
        throw std::runtime_error("geometry exceeds Embree FP32 range");
    return v;
}
struct Geometry {
    RTCGeometry handle;
    ~Geometry() { if(handle) rtcReleaseGeometry(handle); }
};
RTCRay convert(const Ray& r) {
    RTCRay out{};
    out.org_x=float(r.o.x); out.org_y=float(r.o.y); out.org_z=float(r.o.z);
    out.dir_x=float(r.d.x); out.dir_y=float(r.d.y); out.dir_z=float(r.d.z);
    out.tnear=float(r.lo); out.tfar=float(r.hi); out.mask=~0u;
    return out;
}
}

struct EmbreeScene {
    RTCDevice device=nullptr;
    RTCScene scene=nullptr;
    std::array<std::vector<int>,5> original;
    // Optional FP64 sphere-only hierarchy. No shared ownership back to us.
    std::unique_ptr<Scene> spheres;
    unsigned closestMask=~0u,anyMask=~0u;
    unsigned shadowMask=~0u;
    bool refine=false;
    EmbreeScene()=default;
    EmbreeScene(const EmbreeScene&)=delete;
    EmbreeScene& operator=(const EmbreeScene&)=delete;
    ~EmbreeScene() {
        if(scene) rtcReleaseScene(scene);
        if(device) rtcReleaseDevice(device);
    }
    void check() const {
        auto err=rtcGetDeviceError(device);
        if(err!=RTC_ERROR_NONE)
            throw std::runtime_error("Embree error "+std::to_string(int(err)));
    }
};

void Scene::buildEmbree(bool refine,bool robust,EmitterPolicy policy,bool sphereBvh,double spherePad) {
    if(!std::isfinite(spherePad) || spherePad<0 || (spherePad>0 && sphereBvh) ||
       ((sphereBvh || spherePad>0) && !refine))
        throw std::runtime_error("choose one sphere correction with refine");
    if(policy==EmitterPolicy::Plane) {
        if(lights.empty()) throw std::runtime_error("no light plane");
        double y=primitives[lights.front()].p.y;
        for(const auto& p:primitives) {
            if(materials[p.material].kind!=Kind::Light) continue;
            if(p.shape!=Shape::Quad || p.p.y!=y || p.u.y!=0 || p.v.y!=0)
                throw std::runtime_error("plane mask requires exactly coplanar horizontal emitters");
        }
    }
    auto state=std::make_shared<EmbreeScene>();
    auto& e=*state;
    e.refine=refine;
    e.device=rtcNewDevice(nullptr);
    if(!e.device) throw std::runtime_error("cannot create Embree device");
    if((policy!=EmitterPolicy::All || spherePad>0) && !rtcGetDeviceProperty(e.device,RTC_DEVICE_PROPERTY_RAY_MASK_SUPPORTED))
        throw std::runtime_error("Embree ray masks unavailable");
    if(policy==EmitterPolicy::Plane) e.shadowMask=1u;
    e.scene=rtcNewScene(e.device);
    if(!e.scene) throw std::runtime_error("cannot create Embree scene");
    if(robust) rtcSetSceneFlags(e.scene,RTC_SCENE_FLAG_ROBUST);
    for(size_t i=0;i<primitives.size();++i) {
        auto shape=primitives[i].shape;
        bool separate=policy!=EmitterPolicy::All && materials[primitives[i].material].kind==Kind::Light;
        e.original[separate?3:shape==Shape::Sphere?0:shape==Shape::Quad?1:2].push_back(int(i));
    }
    if(sphereBvh && !e.original[0].empty()) {
        e.spheres=std::make_unique<Scene>();
        auto& b=*e.spheres;
        for(int i:e.original[0]) b.primitives.push_back(primitives[i]);
        b.sah=b.eight=b.compact=b.adaptive=b.avx=b.reciprocal=true;
        b.sphereMode=2; b.minLanes=3;
        b.build();
    }
    if(spherePad>0) {
        // Shadow rays keep the original radii. Only nearest-hit queries
        // see the expanded candidates, always rechecked in double.
        e.original[4]=e.original[0];
        e.closestMask=1u|2u|8u;
        e.anyMask=1u|2u|4u;
        e.shadowMask=policy==EmitterPolicy::Plane ? (1u|4u) : e.anyMask;
    }
    for(unsigned id=0;id<5;id++) {
        if(id==0 && e.spheres) continue;
        const auto& ids=e.original[id];
        if(ids.empty()) continue;
        const bool quad=id==1 || id==3;
        const bool sphere=id==0 || id==4;
        const unsigned n=sphere?1:quad?4:3;
        const auto kind=sphere?RTC_GEOMETRY_TYPE_SPHERE_POINT:
                        quad?RTC_GEOMETRY_TYPE_QUAD:RTC_GEOMETRY_TYPE_TRIANGLE;
        Geometry g{rtcNewGeometry(e.device,kind)};
        if(!g.handle) throw std::runtime_error("cannot create Embree geometry");
        auto vertices=static_cast<Vertex*>(rtcSetNewGeometryBuffer(g.handle,
            RTC_BUFFER_TYPE_VERTEX,0,sphere?RTC_FORMAT_FLOAT4:RTC_FORMAT_FLOAT3,sizeof(Vertex),n*ids.size()));
        unsigned* idx=nullptr;
        if(!sphere) idx=static_cast<unsigned*>(rtcSetNewGeometryBuffer(g.handle,
            RTC_BUFFER_TYPE_INDEX,0,quad?RTC_FORMAT_UINT4:RTC_FORMAT_UINT3,n*sizeof(unsigned),ids.size()));
        if(!vertices || (!sphere && !idx)) throw std::runtime_error("cannot allocate Embree geometry");
        for(size_t i=0;i<ids.size();++i) {
            const auto& p=primitives[ids[i]];
            auto v=vertices+i*n;
            v[0]=vertex(p.p,p.radius+(id==4?spherePad:0));
            if(sphere) continue;
            v[1]=vertex(p.p+p.u);
            if(quad) v[2]=vertex(p.p+p.u+p.v);
            v[n-1]=vertex(p.p+p.v);
            for(unsigned j=0;j<n;j++) idx[n*i+j]=unsigned(n*i+j);
        }
        if(spherePad>0 && sphere) rtcSetGeometryMask(g.handle,id==4?8u:4u);
        if(id==3) rtcSetGeometryMask(g.handle,2u);
        rtcCommitGeometry(g.handle);
        rtcAttachGeometryByID(e.scene,g.handle,id);
        e.check();
    }
    rtcCommitScene(e.scene);
    e.check();
    embree=std::move(state);
}

static bool finishHit(const Scene& s,const Ray& r,Hit& h,Stats& stats,
                      unsigned group,unsigned index,float distance,Vec normal) {
    int id=s.embree->original[group][index];
    if(s.embree->refine) {
        ++stats.primitiveTests;
        // Recheck only the selected candidate. A complete FP32 miss is
        // still a miss, and a nearer object may have been missed.
        if(!s.primitives[id].intersect(r,h.t,h.n)) {
            ++stats.refineFallbacks;
            return s.intersect(r,h,stats,true,false);
        }
    } else {
        h.t=distance;
        h.n=unit(normal);
    }
    h.primitive=id;
    h.p=r.o+r.d*h.t;
    h.n=s.primitives[id].shadingNormalAt(h.p,h.n);
    h.uv=s.primitives[id].texcoordAt(h.p,h.n);
    return true;
}

static bool mergeSpheres(const EmbreeScene& e,const Ray& r,Hit& h,Stats& stats,bool any) {
    Ray clipped=r;
    clipped.hi=h.t;
    Hit candidate;
    if(e.spheres->intersect(clipped,candidate,stats,false,any)) {
        h=candidate;
        h.primitive=e.original[0][candidate.primitive];
    }
    return h.primitive>=0;
}

bool Scene::intersectEmbree(const Ray& r,Hit& h,Stats& stats,bool any,bool toLight) const {
    h.t=r.hi; h.primitive=-1;
    if(r.hi<r.lo) return false;
    if(any) {
        RTCRay ray=convert(r);
        ray.mask=toLight?embree->shadowMask:embree->anyMask;
        rtcOccluded1(embree->scene,&ray);
        return ray.tfar<0 || (embree->spheres && mergeSpheres(*embree,r,h,stats,true));
    }
    RTCRayHit query{};
    query.ray=convert(r);
    query.ray.mask=embree->closestMask;
    query.hit.geomID=RTC_INVALID_GEOMETRY_ID;
    rtcIntersect1(embree->scene,&query);
    if(query.hit.geomID!=RTC_INVALID_GEOMETRY_ID)
        finishHit(*this,r,h,stats,query.hit.geomID,query.hit.primID,query.ray.tfar,
                     {query.hit.Ng_x,query.hit.Ng_y,query.hit.Ng_z});
    return embree->spheres ? mergeSpheres(*embree,r,h,stats,false) : h.primitive>=0;
}

bool Scene::nativePacket(unsigned width) const {
    if(!embree || (width!=4 && width!=8)) return false;
    return rtcGetDeviceProperty(embree->device,width==4?RTC_DEVICE_PROPERTY_NATIVE_RAY4_SUPPORTED:
                                                        RTC_DEVICE_PROPERTY_NATIVE_RAY8_SUPPORTED)!=0;
}

namespace {
template<unsigned W,bool Shadow>
void packets(const Scene& s,const Ray* rays,Hit* out,size_t count,bool coherent,Stats& stats) {
    static_assert(W==4 || W==8);
    using Packet=std::conditional_t<W==4,RTCRayHit4,RTCRayHit8>;
    const auto flags=coherent ? RTC_RAY_QUERY_FLAG_COHERENT : RTC_RAY_QUERY_FLAG_INCOHERENT;
    RTCIntersectArguments closest;
    rtcInitIntersectArguments(&closest);
    closest.flags=flags;
    RTCOccludedArguments visibility;
    rtcInitOccludedArguments(&visibility);
    visibility.flags=flags;
    for(size_t start=0;start<count;start+=W) {
        Packet packet{};
        auto& q=packet.ray;
        alignas(32) int valid[W]{};
        const auto n=std::min<size_t>(W,count-start);
        for(size_t j=0;j<n;j++) {
            const Ray& r=rays[start+j];
            valid[j]=r.hi>=r.lo ? -1 : 0;
            q.org_x[j]=float(r.o.x); q.org_y[j]=float(r.o.y); q.org_z[j]=float(r.o.z);
            q.dir_x[j]=float(r.d.x); q.dir_y[j]=float(r.d.y); q.dir_z[j]=float(r.d.z);
            q.tnear[j]=float(r.lo); q.tfar[j]=float(r.hi);
            q.mask[j]=Shadow?s.embree->shadowMask:s.embree->closestMask;
            packet.hit.geomID[j]=RTC_INVALID_GEOMETRY_ID;
        }
        if constexpr(Shadow) {
            if constexpr(W==4) rtcOccluded4(valid,s.embree->scene,&q,&visibility);
            else rtcOccluded8(valid,s.embree->scene,&q,&visibility);
        } else {
            if constexpr(W==4) rtcIntersect4(valid,s.embree->scene,&packet,&closest);
            else rtcIntersect8(valid,s.embree->scene,&packet,&closest);
        }
        for(size_t j=0;j<n;j++) {
            const auto& r=rays[start+j];
            auto& h=out[start+j];
            h.t=r.hi; h.primitive=-1;
            if(!valid[j]) continue;
            if constexpr(Shadow) {
                if(q.tfar[j]<0) h.primitive=0;
            } else if(packet.hit.geomID[j]!=RTC_INVALID_GEOMETRY_ID) {
                finishHit(s,r,h,stats,packet.hit.geomID[j],packet.hit.primID[j],q.tfar[j],
                          {packet.hit.Ng_x[j],packet.hit.Ng_y[j],packet.hit.Ng_z[j]});
            }
            if(s.embree->spheres && (!Shadow || h.primitive<0))
                mergeSpheres(*s.embree,r,h,stats,Shadow);
        }
    }
}
}

void Scene::queryBatch(const Ray* rays,Hit* out,size_t count,unsigned width,bool coherent,
                       bool toLight,Stats& stats) const {
    if(!opacityPixels.empty()) {
        for(size_t j=0;j<count;++j) intersect(rays[j],out[j],stats,true,toLight);
        return;
    }
    if(width==1) {
        for(size_t j=0;j<count;j++) {
            if(toLight) {
                bool hit=occludedToEmitter(rays[j],out[j],stats);
                out[j].primitive=hit?0:-1;
            } else intersect(rays[j],out[j],stats);
        }
        return;
    }
    if(!embree || (width!=4 && width!=8)) throw std::runtime_error("invalid Embree packet width");
    if(width==4) {
        if(toLight) packets<4,true>(*this,rays,out,count,coherent,stats);
        else packets<4,false>(*this,rays,out,count,coherent,stats);
    } else {
        if(toLight) packets<8,true>(*this,rays,out,count,coherent,stats);
        else packets<8,false>(*this,rays,out,count,coherent,stats);
    }
}

void PendingShadows::flush(const Scene& s,Stats& st) {
    if(!count) return;
    Hit result[8];
    if(scalarBelow && count<scalarBelow) {
        ++st.shadowScalarFallbackCalls;
        st.shadowScalarFallbackRays+=count;
        for(unsigned i=0;i<count;++i) {
            bool hit=s.occludedToEmitter(rays[i],result[i],st);
            result[i].primitive=hit?0:-1;
        }
    } else {
        s.queryBatch(rays,result,count,width,coherent,true,st);
        ++st.shadowPackets;
    }
    for(unsigned j=0;j<count;j++) if(result[j].primitive<0) {
        Vec& dest=sink ? *owners[j] : sum;
        dest=dest+weights[j];
    }
    count=0;
}

void PendingShadows::add(const Scene& s,Stats& st,const Ray& ray,Vec weight) {
    if(width!=4 && width!=8) throw std::runtime_error("invalid shadow packet width");
    if(sink) owners[count]=sink;
    rays[count]=ray;
    weights[count]=weight;
    ++st.shadow;
    if(++count==width) flush(s,st);
}
} // namespace rt
