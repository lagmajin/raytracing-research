#include "rt.hpp"
#include <embree4/rtcore.h>
#include <stdexcept>
#include <utility>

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
    std::array<std::vector<int>,4> original;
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

void Scene::buildEmbree(bool refine,bool robust,EmitterPolicy policy) {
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
    if(policy!=EmitterPolicy::All && !rtcGetDeviceProperty(e.device,RTC_DEVICE_PROPERTY_RAY_MASK_SUPPORTED))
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
    for(unsigned id=0;id<4;id++) {
        const auto& ids=e.original[id];
        if(ids.empty()) continue;
        const bool quad=id==1 || id==3;
        const unsigned n=id==0?1:quad?4:3;
        const auto kind=id==0?RTC_GEOMETRY_TYPE_SPHERE_POINT:
                        quad?RTC_GEOMETRY_TYPE_QUAD:RTC_GEOMETRY_TYPE_TRIANGLE;
        Geometry g{rtcNewGeometry(e.device,kind)};
        if(!g.handle) throw std::runtime_error("cannot create Embree geometry");
        auto vertices=static_cast<Vertex*>(rtcSetNewGeometryBuffer(g.handle,
            RTC_BUFFER_TYPE_VERTEX,0,id?RTC_FORMAT_FLOAT3:RTC_FORMAT_FLOAT4,sizeof(Vertex),n*ids.size()));
        unsigned* idx=nullptr;
        if(id) idx=static_cast<unsigned*>(rtcSetNewGeometryBuffer(g.handle,
            RTC_BUFFER_TYPE_INDEX,0,quad?RTC_FORMAT_UINT4:RTC_FORMAT_UINT3,n*sizeof(unsigned),ids.size()));
        if(!vertices || (id && !idx)) throw std::runtime_error("cannot allocate Embree geometry");
        for(size_t i=0;i<ids.size();++i) {
            const auto& p=primitives[ids[i]];
            auto v=vertices+i*n;
            v[0]=vertex(p.p,p.radius);
            if(!id) continue;
            v[1]=vertex(p.p+p.u);
            if(quad) v[2]=vertex(p.p+p.u+p.v);
            v[n-1]=vertex(p.p+p.v);
            for(unsigned j=0;j<n;j++) idx[n*i+j]=unsigned(n*i+j);
        }
        if(id==3) rtcSetGeometryMask(g.handle,2u);
        rtcCommitGeometry(g.handle);
        rtcAttachGeometryByID(e.scene,g.handle,id);
        e.check();
    }
    rtcCommitScene(e.scene);
    e.check();
    embree=std::move(state);
}

bool Scene::intersectEmbree(const Ray& r,Hit& h,Stats& stats,bool any,bool toLight) const {
    h.t=r.hi; h.primitive=-1;
    if(r.hi<r.lo) return false;
    if(any) {
        RTCRay ray=convert(r);
        if(toLight) ray.mask=embree->shadowMask;
        rtcOccluded1(embree->scene,&ray);
        return ray.tfar<0;
    }
    RTCRayHit query{};
    query.ray=convert(r);
    query.hit.geomID=RTC_INVALID_GEOMETRY_ID;
    rtcIntersect1(embree->scene,&query);
    if(query.hit.geomID==RTC_INVALID_GEOMETRY_ID) return false;
    int id=embree->original[query.hit.geomID][query.hit.primID];
    if(embree->refine) {
        ++stats.primitiveTests;
        // Recheck only the selected candidate. A complete FP32 miss is
        // still a miss, and a nearer object may have been missed.
        if(!primitives[id].intersect(r,h.t,h.n)) return intersect(r,h,stats,true,false);
    } else {
        h.t=query.ray.tfar;
        h.n=unit({query.hit.Ng_x,query.hit.Ng_y,query.hit.Ng_z});
    }
    h.primitive=id;
    h.p=r.o+r.d*h.t;
    return true;
}
} // namespace rt
