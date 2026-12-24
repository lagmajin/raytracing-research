#include "rt.hpp"
#include "triangle_packet_kernel.hpp"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <cmath>
#include <random>
#include <vector>

using namespace rt;
using triangle_packet::Packet;
using triangle_packet::Face;
using ProbeHit=triangle_packet::Hit;
static std::vector<Packet> pack(const std::vector<Face>& faces,
                                const std::vector<Primitive>& triangles) {
    std::vector<Packet> packets((faces.size()+3)/4);
    for(size_t i=0;i<faces.size();++i) {
        Packet& b=packets[i/4]; unsigned k=unsigned(i%4);
        const auto& p=triangles[faces[i].id]; const auto& f=faces[i].d;
        b.px[k]=p.p.x;b.py[k]=p.p.y;b.pz[k]=p.p.z;
        b.ux[k]=p.u.x;b.uy[k]=p.u.y;b.uz[k]=p.u.z;
        b.vx[k]=p.v.x;b.vy[k]=p.v.y;b.vz[k]=p.v.z;
        b.nx[k]=f.cr.x;b.ny[k]=f.cr.y;b.nz[k]=f.cr.z;
        b.uu[k]=f.uu;b.uv[k]=f.uv;b.vv[k]=f.vv;b.det[k]=f.det;
    }
    for(size_t i=faces.size();i<packets.size()*4;++i) {
        Packet& b=packets[i/4]; unsigned k=unsigned(i%4);
        b.px[k]=b.py[k]=b.pz[k]=b.ux[k]=b.uy[k]=b.uz[k]=0;
        b.vx[k]=b.vy[k]=b.vz[k]=b.nx[k]=b.ny[k]=b.nz[k]=0;
        b.uu[k]=b.uv[k]=b.vv[k]=b.det[k]=0;
    }
    return packets;
}
static bool same(const ProbeHit& x,const ProbeHit& y) {
    return x.id==y.id && (x.id<0 || (x.t==y.t && x.n.x==y.n.x && x.n.y==y.n.y && x.n.z==y.n.z));
}
static ProbeHit scalar(const Ray& ray,const std::vector<Primitive>& triangles,
                  const std::vector<Face>& faces) {
    ProbeHit hit;
    for(const Face& f:faces) {
        double t=hit.t; Vec n{};
        if(triangles[f.id].intersectFace(ray,t,n,&f.d)) hit={f.id,t,n};
    }
    return hit;
}
static ProbeHit scalarUncached(const Ray& ray,const std::vector<Primitive>& triangles,
                          const std::vector<Face>& faces) {
    ProbeHit hit;
    for(const Face& f:faces) {
        double t=hit.t; Vec n{};
        if(triangles[f.id].intersect(ray,t,n)) hit={f.id,t,n};
    }
    return hit;
}
int main(int argc,char** argv) {
    if(argc!=3) return 2;
    if(!Scene::hasAvx2()) { std::puts("{\"avx2\":false}"); return 0; }
    Scene scene; scene.load(argv[1]);
    std::vector<Face> faces;
    auto faceStart=std::chrono::steady_clock::now();
    for(size_t i=0;i<scene.primitives.size();++i) {
        const auto& p=scene.primitives[i];
        if(p.shape!=Shape::Triangle) continue;
        Vec cr=cross(p.u,p.v); double len=length(cr);
        faces.push_back({int(i),{cr,cr/len,dot(p.u,p.u),dot(p.u,p.v),dot(p.v,p.v),
                                  dot(p.u,p.u)*dot(p.v,p.v)-dot(p.u,p.v)*dot(p.u,p.v)}});
    }
    double faceBuildMs=std::chrono::duration<double,std::milli>(
        std::chrono::steady_clock::now()-faceStart).count();
    auto packStart=std::chrono::steady_clock::now();
    std::vector<Packet> packets=pack(faces,scene.primitives);
    if(!packets.empty() && reinterpret_cast<uintptr_t>(packets.data())%alignof(Packet)!=0) {
        std::fprintf(stderr,"packet allocation alignment mismatch\n"); return 7;
    }
    double packMs=std::chrono::duration<double,std::milli>(
        std::chrono::steady_clock::now()-packStart).count();
    std::vector<Ray> rays;
    CameraFrame camera=makeCameraFrame(scene);
    for(int y=0;y<scene.height;++y) for(int x=0;x<scene.width;++x)
        for(int s=0;s<2;++s) {
            Rng rng(uint64_t(y*scene.width+x)*1315423911u+s*2654435761u);
            rays.push_back(cameraRay(camera,x+rng.uniform(),y+rng.uniform()));
        }
    // Add fixed diffuse-like rays from points around the mesh.
    for(unsigned i=0;i<4096;++i) {
        Rng rng(0x7348a291u+i);
        Vec o{-2+4*rng.uniform(),.3+1.5*rng.uniform(),-2+4*rng.uniform()};
        Vec d=unit(Vec{2*rng.uniform()-1,-rng.uniform(),2*rng.uniform()-1});
        rays.push_back({o,d});
    }
    uint64_t checksum=0;
    size_t fastExact=0,fastIdMismatch=0,fastCases=0;
    double fastMaxTAbs=0;
    auto recordFast=[&](const ProbeHit& a,const ProbeHit& b) {
        ++fastCases;
        if(same(a,b)) ++fastExact;
        else if(a.id!=b.id) ++fastIdMismatch;
        else if(a.id>=0) fastMaxTAbs=std::max(fastMaxTAbs,std::abs(a.t-b.t));
    };
    for(const Ray& r:rays) {
        ProbeHit a=scalarUncached(r,scene.primitives,faces);
        ProbeHit c=scalar(r,scene.primitives,faces);
        ProbeHit b=triangle_packet::packet(r,packets,faces,scene.primitives);
        ProbeHit fast=triangle_packet::packet_recipdet(r,packets,faces,scene.primitives);
        recordFast(a,fast);
        if(!same(a,c) || !same(a,b)) {
            std::fprintf(stderr,"mismatch id %d/%d/%d t %.17g/%.17g/%.17g\n",
                         a.id,c.id,b.id,a.t,c.t,b.t); return 3;
        }
        checksum+=uint64_t(a.id+1);
    }
    std::vector<Face> tailFaces=faces;
    if(!tailFaces.empty()) tailFaces.pop_back();
    auto tailPackets=pack(tailFaces,scene.primitives);
    for(const Ray& r:rays) {
        auto a=scalarUncached(r,scene.primitives,tailFaces);
        auto b=triangle_packet::packet(r,tailPackets,tailFaces,scene.primitives);
        recordFast(a,triangle_packet::packet_recipdet(r,tailPackets,tailFaces,scene.primitives));
        if(!same(a,b)) return 4;
    }
    for(size_t i=0;i<std::min<size_t>(faces.size(),16);++i) {
        const auto& p=scene.primitives[faces[i].id];
        Vec cr=cross(p.u,p.v), n=unit(cr);
        for(auto uv : {std::pair<double,double>{0,0},{1,0},{0,1},{.5,0},{0,.5},{.5,.5},{.2,.3}}) {
            Vec target=p.p+p.u*uv.first+p.v*uv.second;
            Ray r{target+n*2,-n};
            auto a=scalarUncached(r,scene.primitives,faces);
            auto b=triangle_packet::packet(r,packets,faces,scene.primitives);
            recordFast(a,triangle_packet::packet_recipdet(r,packets,faces,scene.primitives));
            if(!same(a,b)) return 5;
        }
        Ray parallel{p.p+n*2,unit(p.u)};
        auto a=scalarUncached(parallel,scene.primitives,faces);
        auto b=triangle_packet::packet(parallel,packets,faces,scene.primitives);
        recordFast(a,triangle_packet::packet_recipdet(parallel,packets,faces,scene.primitives));
        if(!same(a,b)) return 6;
    }
    using Clock=std::chrono::steady_clock;
    std::printf("{\"triangles\":%zu,\"rays\":%zu,\"correct\":true,\"recipdet_cases\":%zu,\"recipdet_exact\":%zu,\"recipdet_id_mismatches\":%zu,\"recipdet_max_t_abs\":%.17g,\"tail_triangles\":%zu,\"edge_cases\":%zu,\"scalar_face_bytes\":%zu,\"packet_bytes\":%zu,\"packet_alignment\":%zu,\"face_build_ms\":%.6f,\"pack_ms\":%.6f,\"checksum\":%llu,\"rounds\":[",
        faces.size(),rays.size(),fastCases,fastExact,fastIdMismatch,fastMaxTAbs,
        faces.empty()?0:faces.size()-1,std::min<size_t>(faces.size(),16)*8,
        faces.size()*sizeof(FaceData),packets.size()*sizeof(Packet),alignof(Packet),
        faceBuildMs,
        packMs,
        (unsigned long long)checksum);
    volatile uint64_t sink=0;
    for(int round=0;round<7;++round) {
        double ms[4]{};
        int order[4]={0,1,2,3};
        std::mt19937 orderRng(801u+round+unsigned(std::strtoul(argv[2],nullptr,10)));
        std::shuffle(order,order+4,orderRng);
        for(int method:order) {
            auto start=Clock::now();
            for(const Ray& r:rays) {
                ProbeHit h=method==3 ? triangle_packet::packet_recipdet(r,packets,faces,scene.primitives)
                       : method==2 ? triangle_packet::packet(r,packets,faces,scene.primitives)
                       : method==1 ? scalar(r,scene.primitives,faces)
                                   : scalarUncached(r,scene.primitives,faces);
                sink+=uint64_t(h.id+1);
            }
            ms[method]=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
        }
        std::printf("%s{\"scalar_uncached_ms\":%.6f,\"scalar_cached_ms\":%.6f,\"packet4_ms\":%.6f,\"packet4_recipdet_ms\":%.6f}",
                    round?",":"",ms[0],ms[1],ms[2],ms[3]);
    }
    std::printf("],\"sink\":%llu}\n",(unsigned long long)sink);
}

