#include "rt.hpp"
#include "triangle_packet_kernel.hpp"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

using namespace rt;
using Clock=std::chrono::steady_clock;
using PHit=triangle_packet::Hit;
using SoA=triangle_packet::GlobalSoA;

struct Workset {
    SoA data;
    std::vector<uint32_t> prefix;
    size_t bytes() const { return data.bytes()+prefix.capacity()*sizeof(uint32_t); }
};

static Workset makeWorkset(const Scene& s) {
    Workset w;
    size_t count=0;
    for(const auto& p:s.primitives) if(p.shape==Shape::Triangle) ++count;
    const size_t padded=(count+3)&~size_t(3);
    for(auto& field:w.data.field) field.resize(padded);
    w.prefix.resize(s.order.size()+1);
    size_t k=0;
    for(size_t j=0;j<s.order.size();++j) {
        w.prefix[j]=uint32_t(k);
        const int id=s.order[j];
        if(s.primitives[id].shape!=Shape::Triangle) continue;
        const Primitive& p=s.primitives[id];
        const FaceData& f=s.faceData[s.faceIndex[id]];
        w.data.field[SoA::PX][k]=p.p.x; w.data.field[SoA::PY][k]=p.p.y; w.data.field[SoA::PZ][k]=p.p.z;
        w.data.field[SoA::UX][k]=p.u.x; w.data.field[SoA::UY][k]=p.u.y; w.data.field[SoA::UZ][k]=p.u.z;
        w.data.field[SoA::VX][k]=p.v.x; w.data.field[SoA::VY][k]=p.v.y; w.data.field[SoA::VZ][k]=p.v.z;
        w.data.field[SoA::NX][k]=f.cr.x; w.data.field[SoA::NY][k]=f.cr.y; w.data.field[SoA::NZ][k]=f.cr.z;
        w.data.field[SoA::UU][k]=f.uu; w.data.field[SoA::UV][k]=f.uv;
        w.data.field[SoA::VV][k]=f.vv; w.data.field[SoA::DET][k]=f.det;
        ++k;
    }
    w.prefix.back()=uint32_t(k);
    return w;
}

static bool query(const Scene& s,const Workset& work,const Ray& r,Hit& h,bool useSoA,
                  bool reciprocalDet,int minLanes,uint64_t& calls) {
    h.t=r.hi; h.primitive=-1;
    int stack[128],top=0; stack[top++]=0;
    while(top) {
        const int id=stack[--top]; const Node& n=s.nodes[id];
        if(!n.box.hit(r,h.t)) continue;
        if(n.left>=0) { stack[top++]=n.right; stack[top++]=n.left; continue; }
        const size_t begin=size_t(n.begin), count=work.prefix[size_t(n.end)]-work.prefix[begin];
        if(useSoA && int(count)>=minLanes && count && count==size_t(n.end-n.begin)) {
            ++calls;
            const size_t base=work.prefix[begin];
            PHit x=triangle_packet::packet_global_soa(r,work.data,base,count,reciprocalDet);
            if(x.id>=0 && x.t<=h.t) {
                const int primitive=s.order[begin+size_t(x.id)-base];
                const int fi=s.faceIndex[primitive];
                h.primitive=primitive; h.t=x.t; h.n=s.faceData[fi].normal; h.p=r.o+r.d*x.t;
            }
        } else {
            for(int j=n.begin;j<n.end;++j) {
                const int primitive=s.order[size_t(j)];
                double t=h.t; Vec normal{};
                const int fi=s.faceIndex.empty()?-1:s.faceIndex[primitive];
                const bool hit=fi>=0?s.primitives[primitive].intersectFace(r,t,normal,&s.faceData[fi]):
                                     s.primitives[primitive].intersect(r,t,normal);
                if(hit) { h.primitive=primitive; h.t=t; h.n=normal; h.p=r.o+r.d*t; }
            }
        }
    }
    return h.primitive>=0;
}

static bool same(const Hit& a,const Hit& b) {
    return a.primitive==b.primitive && (a.primitive<0 ||
        (a.t==b.t && a.n.x==b.n.x && a.n.y==b.n.y && a.n.z==b.n.z));
}

int main(int argc,char** argv) {
    if(argc<2) return 2;
    if(!Scene::hasAvx2()) return 0;
    Scene s; s.load(argv[1]); s.sah=true; s.cacheFaces=true; s.build();
    const auto buildStart=Clock::now();
    Workset work=makeWorkset(s);
    size_t leafCount=0,triCandidates=0,packetCandidates=0,packetLeaves=0,laneSlots=0;
    size_t histogram[5]{},pureHistogram[5]{};
    for(size_t i=0;i<s.nodes.size();++i) if(s.nodes[i].left<0) {
        ++leafCount;
        size_t count=0;
        for(int j=s.nodes[i].begin;j<s.nodes[i].end;++j)
            if(s.primitives[s.order[size_t(j)]].shape==Shape::Triangle) ++count;
        triCandidates+=count; if(count<5) ++histogram[count];
        if(count && count==size_t(s.nodes[i].end-s.nodes[i].begin)) {
            ++packetLeaves; packetCandidates+=count; laneSlots+=((count+3)/4)*4;
            if(count<5) ++pureHistogram[count];
        }
    }
    const double buildMs=std::chrono::duration<double,std::milli>(Clock::now()-buildStart).count();
    std::vector<Ray> rays;
    const CameraFrame camera=makeCameraFrame(s);
    for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x) for(int q=0;q<4;++q) {
        Rng rng(uint64_t(y*s.width+x)*1315423911u+q*2654435761u);
        rays.push_back(cameraRay(camera,x+rng.uniform(),y+rng.uniform()));
    }
    for(int i=0;i<8192;++i) {
        Rng rng(0x387421u+i);
        Vec origin{-2+4*rng.uniform(),.1+2*rng.uniform(),-2+4*rng.uniform()};
        Vec direction=unit(Vec{rng.uniform()*2-1,-rng.uniform(),rng.uniform()*2-1});
        rays.push_back({origin,direction});
    }
    uint64_t calls=0;
    for(const Ray& r:rays) {
        Hit reference,candidate; Stats stats; s.intersect(r,reference,stats);
        query(s,work,r,candidate,false,false,1,calls);
        if(!same(reference,candidate)) return 3;
        for(int threshold=1;threshold<=4;++threshold) {
            query(s,work,r,candidate,true,false,threshold,calls);
            if(!same(reference,candidate)) return 4;
            query(s,work,r,candidate,true,true,threshold,calls);
            if(!same(reference,candidate)) return 5;
        }
    }
    int order[7]={0,1,2,3,4,5,6};
    if(argc>2 && std::strlen(argv[2])>=7) for(int i=0;i<7;++i) order[i]=argv[2][i]-'0';
    volatile uint64_t sink=0; double ms[7]{};
    for(int oi=0;oi<7;++oi) {
        const int mode=order[oi]; const int threshold=mode==4?2:mode==5?3:mode==6?4:1;
        const bool reciprocalDet=mode==3; const auto start=Clock::now();
        for(int rep=0;rep<5;++rep) for(const Ray& r:rays) {
            Hit h; Stats stats;
            if(mode==0) s.intersect(r,h,stats);
            else query(s,work,r,h,mode>=2,reciprocalDet,threshold,calls);
            sink+=uint64_t(h.primitive+1);
        }
        ms[mode]=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    }
    std::printf("{\"rays\":%zu,\"nodes\":%zu,\"leaves\":%zu,\"triangles_per_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"pure_triangle_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"triangle_candidates\":%zu,\"packet_eligible_leaves\":%zu,\"packet_triangle_candidates\":%zu,\"candidate_coverage\":%.9f,\"lane_slots\":%zu,\"lane_utilization\":%.9f,\"leaf_storage_bytes\":%zu,\"leaf_build_ms\":%.6f,\"scalar_cache_matches_core\":true,\"packet_matches_core\":true,\"recipdet_matches_core\":true,\"thresholds_match_core\":true,\"core_ms\":%.6f,\"leaf_scalar_ms\":%.6f,\"leaf_packet4_ms\":%.6f,\"leaf_packet4_recipdet_ms\":%.6f,\"leaf_packet4_min2_ms\":%.6f,\"leaf_packet4_min3_ms\":%.6f,\"leaf_packet4_min4_ms\":%.6f,\"sink\":%llu}\n",
        rays.size(),s.nodes.size(),leafCount,histogram[0],histogram[1],histogram[2],histogram[3],histogram[4],
        pureHistogram[0],pureHistogram[1],pureHistogram[2],pureHistogram[3],pureHistogram[4],triCandidates,
        packetLeaves,packetCandidates,triCandidates?double(packetCandidates)/triCandidates:0,laneSlots,
        laneSlots?double(packetCandidates)/laneSlots:0,work.bytes(),buildMs,ms[0],ms[1],ms[2],ms[3],ms[4],ms[5],ms[6],
        (unsigned long long)sink);
}
