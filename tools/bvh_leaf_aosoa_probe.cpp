#include "rt.hpp"
#include "triangle_packet_kernel.hpp"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>

using namespace rt;
using PHit=triangle_packet::Hit;
#ifndef RT_LEAF_WIDTH
#define RT_LEAF_WIDTH 4
#endif
#if RT_LEAF_WIDTH==4
using Block=triangle_packet::LeafAoSoA4;
#elif RT_LEAF_WIDTH==8
using Block=triangle_packet::LeafAoSoA8;
#elif RT_LEAF_WIDTH==16
using Block=triangle_packet::LeafAoSoA16;
#else
#error RT_LEAF_WIDTH must be 4, 8, or 16
#endif
static constexpr size_t Width=RT_LEAF_WIDTH;
using SoA=triangle_packet::GlobalSoA;
using Clock=std::chrono::steady_clock;

struct Workset {
    std::vector<Block> blocks;
    std::vector<uint32_t> refByNode;
    size_t bytes() const { return blocks.capacity()*sizeof(Block)+refByNode.capacity()*sizeof(uint32_t); }
};

template<size_t W> static PHit intersectPacket(const Ray& r,const Workset& w,size_t node,size_t count,bool reciprocal) {
    const size_t slot=w.refByNode[node];
    const size_t block=slot/W, offset=slot%W;
    if constexpr(W==4) return triangle_packet::packet_leaf_aosoa4(r,w.blocks,block,offset,count,reciprocal);
    else if constexpr(W==8) return triangle_packet::packet_leaf_aosoa8(r,w.blocks,block,offset,count,reciprocal);
    else return triangle_packet::packet_leaf_aosoa16(r,w.blocks,block,offset,count,reciprocal);
}static Workset makeWorkset(const Scene& s) {
    Workset w;
    const size_t leavesPerBlock=Width/4;
    size_t groupCount=0;
    for(const Node& n:s.nodes) if(n.left<0) {
        for(int j=n.begin;j<n.end;++j)
            if(s.primitives[s.order[size_t(j)]].shape==Shape::Triangle) { ++groupCount; break; }
    }
    w.blocks.resize((groupCount+leavesPerBlock-1)/leavesPerBlock);
    w.refByNode.assign(s.nodes.size(),UINT32_MAX);
    size_t group=0;
    for(size_t node=0;node<s.nodes.size();++node) {
        const Node& n=s.nodes[node]; if(n.left>=0) continue;
        size_t count=0;
        for(int j=n.begin;j<n.end;++j)
            if(s.primitives[s.order[size_t(j)]].shape==Shape::Triangle) ++count;
        if(!count) continue;
        const size_t slot=(group/leavesPerBlock)*Width+(group%leavesPerBlock)*4;
        w.refByNode[node]=uint32_t(slot); ++group;
        Block& b=w.blocks[slot/Width]; const size_t offset=slot%Width;
        size_t lane=0;
        for(int j=n.begin;j<n.end;++j) {
            const int primitive=s.order[size_t(j)];
            if(s.primitives[primitive].shape!=Shape::Triangle) continue;
            const Primitive& p=s.primitives[primitive];
            const FaceData& f=s.faceData[s.faceIndex[primitive]];
            const size_t k=offset+lane++;
            b.field[SoA::PX][k]=p.p.x; b.field[SoA::PY][k]=p.p.y; b.field[SoA::PZ][k]=p.p.z;
            b.field[SoA::UX][k]=p.u.x; b.field[SoA::UY][k]=p.u.y; b.field[SoA::UZ][k]=p.u.z;
            b.field[SoA::VX][k]=p.v.x; b.field[SoA::VY][k]=p.v.y; b.field[SoA::VZ][k]=p.v.z;
            b.field[SoA::NX][k]=f.cr.x; b.field[SoA::NY][k]=f.cr.y; b.field[SoA::NZ][k]=f.cr.z;
            b.field[SoA::UU][k]=f.uu; b.field[SoA::UV][k]=f.uv;
            b.field[SoA::VV][k]=f.vv; b.field[SoA::DET][k]=f.det;
        }
    }
    return w;
}

static bool query(const Scene& s,const Workset& work,const Ray& r,Hit& h,bool usePacket,
                  bool reciprocalDet,int minLanes,uint64_t& calls) {
    h.t=r.hi; h.primitive=-1;
    int stack[128],top=0; stack[top++]=0;
    while(top) {
        const int node=stack[--top]; const Node& n=s.nodes[node];
        if(!n.box.hit(r,h.t)) continue;
        if(n.left>=0) { stack[top++]=n.right; stack[top++]=n.left; continue; }
        size_t count=0;
        for(int j=n.begin;j<n.end;++j)
            if(s.primitives[s.order[size_t(j)]].shape==Shape::Triangle) ++count;
        if(usePacket && int(count)>=minLanes && count && count==size_t(n.end-n.begin)) {
            ++calls;
            const PHit x=intersectPacket<Width>(r,work,size_t(node),count,reciprocalDet);
            if(x.id>=0 && x.t<=h.t) {
                const int primitive=s.order[size_t(n.begin)+size_t(x.id)];
                const int fi=s.faceIndex[primitive];
                h.primitive=primitive; h.t=x.t; h.n=s.faceData[fi].normal; h.p=r.o+r.d*x.t;
            }
        } else {
            for(int j=n.begin;j<n.end;++j) {
                const int primitive=s.order[size_t(j)]; double t=h.t; Vec normal{};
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
    const auto buildStart=Clock::now(); Workset work=makeWorkset(s);
    size_t leafCount=0,triCandidates=0,packetCandidates=0,packetLeaves=0,laneSlots=0;
    size_t histogram[5]{},pureHistogram[5]{};
    for(size_t i=0;i<s.nodes.size();++i) if(s.nodes[i].left<0) {
        ++leafCount; size_t count=0;
        for(int j=s.nodes[i].begin;j<s.nodes[i].end;++j)
            if(s.primitives[s.order[size_t(j)]].shape==Shape::Triangle) ++count;
        triCandidates+=count; if(count<5) ++histogram[count];
        if(count && count==size_t(s.nodes[i].end-s.nodes[i].begin)) {
            ++packetLeaves; packetCandidates+=count; laneSlots+=((count+3)/4)*4;
            if(count<5) ++pureHistogram[count];
        }
    }
    const double buildMs=std::chrono::duration<double,std::milli>(Clock::now()-buildStart).count();
    std::vector<Ray> rays; const CameraFrame camera=makeCameraFrame(s);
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
    std::printf("{\"width\":%zu,\"rays\":%zu,\"nodes\":%zu,\"leaves\":%zu,\"triangles_per_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"pure_triangle_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"triangle_candidates\":%zu,\"packet_eligible_leaves\":%zu,\"packet_triangle_candidates\":%zu,\"candidate_coverage\":%.9f,\"lane_slots\":%zu,\"lane_utilization\":%.9f,\"leaf_storage_bytes\":%zu,\"leaf_build_ms\":%.6f,\"scalar_cache_matches_core\":true,\"packet_matches_core\":true,\"recipdet_matches_core\":true,\"thresholds_match_core\":true,\"core_ms\":%.6f,\"leaf_scalar_ms\":%.6f,\"leaf_packet4_ms\":%.6f,\"leaf_packet4_recipdet_ms\":%.6f,\"leaf_packet4_min2_ms\":%.6f,\"leaf_packet4_min3_ms\":%.6f,\"leaf_packet4_min4_ms\":%.6f,\"sink\":%llu}\n",
        Width,rays.size(),s.nodes.size(),leafCount,histogram[0],histogram[1],histogram[2],histogram[3],histogram[4],
        pureHistogram[0],pureHistogram[1],pureHistogram[2],pureHistogram[3],pureHistogram[4],triCandidates,
        packetLeaves,packetCandidates,triCandidates?double(packetCandidates)/triCandidates:0,laneSlots,
        laneSlots?double(packetCandidates)/laneSlots:0,work.bytes(),buildMs,ms[0],ms[1],ms[2],ms[3],ms[4],ms[5],ms[6],
        (unsigned long long)sink);
}
