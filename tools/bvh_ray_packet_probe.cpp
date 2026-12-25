#include "rt.hpp"
#include <immintrin.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <numeric>
#include <vector>

using namespace rt;
using Clock=std::chrono::steady_clock;

static unsigned boxMask4(const Ray* rays,const Box* boxes,const double* limits,unsigned active,
                         const Vec* inverse=nullptr) {
    alignas(32) double lo[4],hi[4],origins[4],directions[4],lower[4],upper[4];
    for(int lane=0;lane<4;++lane) {
        lo[lane]=rays[lane].lo;
        hi[lane]=std::min(rays[lane].hi,limits[lane]);
    }
    for(int axis=0;axis<3;++axis) {
        for(int lane=0;lane<4;++lane) {
            origins[lane]=rays[lane].o[axis]; directions[lane]=rays[lane].d[axis];
            lower[lane]=boxes[lane].lo[axis]; upper[lane]=boxes[lane].hi[axis];
        }
        const __m256d o=_mm256_load_pd(origins),d=_mm256_load_pd(directions);
        const __m256d b0=_mm256_load_pd(lower),b1=_mm256_load_pd(upper);
        const __m256d zero=_mm256_setzero_pd();
        const __m256d parallel=_mm256_cmp_pd(d,zero,_CMP_EQ_OQ);
        const __m256d nonparallel=_mm256_andnot_pd(parallel,_mm256_castsi256_pd(_mm256_set1_epi64x(-1)));
        const __m256d outside=_mm256_or_pd(_mm256_cmp_pd(o,b0,_CMP_LT_OQ),
                                           _mm256_cmp_pd(o,b1,_CMP_GT_OQ));
        __m256d nearv=_mm256_load_pd(lo),farv=_mm256_load_pd(hi);
        const __m256d safeD=_mm256_blendv_pd(d,_mm256_set1_pd(1),parallel);
        __m256d a,b;
        const bool inverseOk=inverse!=nullptr;
        if(inverseOk) {
            alignas(32) double inv[4];
            for(int lane=0;lane<4;++lane) inv[lane]=inverse[lane][axis];
            const __m256d invv=_mm256_load_pd(inv);
            const __m256d da=_mm256_mul_pd(_mm256_sub_pd(b0,o),invv);
            const __m256d db=_mm256_mul_pd(_mm256_sub_pd(b1,o),invv);
            const __m256d absMask=_mm256_castsi256_pd(_mm256_set1_epi64x(0x7fffffffffffffffll));
            const __m256d coordScale=_mm256_max_pd(_mm256_set1_pd(1),_mm256_max_pd(_mm256_and_pd(b0,absMask),
                _mm256_max_pd(_mm256_and_pd(o,absMask),_mm256_and_pd(b1,absMask))));
            const __m256d scale=_mm256_mul_pd(coordScale,_mm256_and_pd(invv,absMask));
            const __m256d eps=_mm256_mul_pd(scale,_mm256_set1_pd(16*std::numeric_limits<double>::epsilon()));
            const __m256d nearv=_mm256_sub_pd(_mm256_min_pd(da,db),eps);
            const __m256d farv=_mm256_add_pd(_mm256_max_pd(da,db),eps);
            __m256d curLo=_mm256_load_pd(lo),curHi=_mm256_load_pd(hi);
            curLo=_mm256_max_pd(curLo,_mm256_blendv_pd(curLo,nearv,nonparallel));
            curHi=_mm256_min_pd(curHi,_mm256_blendv_pd(curHi,farv,nonparallel));
            _mm256_store_pd(lo,curLo); _mm256_store_pd(hi,curHi);
            alignas(32) int64_t bad[4];
            _mm256_store_si256(reinterpret_cast<__m256i*>(bad),_mm256_castpd_si256(
                _mm256_and_pd(parallel,outside)));
            for(int lane=0;lane<4;++lane) if(bad[lane]) active&=~(1u<<lane);
            continue;
        }
        a=_mm256_div_pd(_mm256_sub_pd(b0,o),safeD);
        b=_mm256_div_pd(_mm256_sub_pd(b1,o),safeD);
        const __m256d a0=_mm256_min_pd(a,b),b0v=_mm256_max_pd(a,b);
        nearv=_mm256_max_pd(nearv,_mm256_blendv_pd(nearv,a0,nonparallel));
        __m256d expanded=b0v;
        const __m256d negative=_mm256_cmp_pd(b0v,zero,_CMP_LT_OQ);
        const __m256i step=_mm256_or_si256(_mm256_castpd_si256(negative),_mm256_set1_epi64x(1));
        const __m256d normalized=_mm256_add_pd(b0v,zero);
        const __m256d next=_mm256_castsi256_pd(_mm256_add_epi64(_mm256_castpd_si256(normalized),step));
        const __m256d infinity=_mm256_cmp_pd(b0v,_mm256_set1_pd(INFINITY),_CMP_EQ_OQ);
        expanded=_mm256_blendv_pd(next,b0v,infinity);
        farv=_mm256_min_pd(farv,_mm256_blendv_pd(farv,expanded,nonparallel));
        _mm256_store_pd(lo,nearv); _mm256_store_pd(hi,farv);
        alignas(32) int64_t outsideBits[4]; _mm256_store_si256(reinterpret_cast<__m256i*>(outsideBits),
                                                           _mm256_castpd_si256(_mm256_and_pd(parallel,outside)));
        for(int lane=0;lane<4;++lane) if(outsideBits[lane]) active&=~(1u<<lane);
    }
    unsigned hits=0;
    for(int lane=0;lane<4;++lane) if((active&(1u<<lane)) && lo[lane]<=hi[lane]) hits|=1u<<lane;
    return hits;
}

struct AxisRay { Vec o,d; double lo,hi; int axis; bool valid; };
static AxisRay normalizeAxis(const Ray& r) {
    int axis=0;
    if(std::abs(r.d.y)>std::abs(r.d.x)) axis=1;
    if(std::abs(r.d.z)>std::abs(r.d[axis])) axis=2;
    const double dominant=r.d[axis];
    if(!std::isfinite(dominant) || std::abs(dominant)<std::numeric_limits<double>::min())
        return {{},{},r.lo,r.hi,axis,false};
    AxisRay n; n.axis=axis; n.valid=true;
    n.o={}; n.d={r.d.x/dominant,r.d.y/dominant,r.d.z/dominant};
    if(axis==0) n.d.x=1; else if(axis==1) n.d.y=1; else n.d.z=1;
    n.o={std::fma(-r.o[axis],n.d.x,r.o.x),std::fma(-r.o[axis],n.d.y,r.o.y),std::fma(-r.o[axis],n.d.z,r.o.z)};
    if(axis==0) n.o.x=0; else if(axis==1) n.o.y=0; else n.o.z=0;
    const double a=std::fma(r.lo,dominant,r.o[axis]), b=std::fma(r.hi,dominant,r.o[axis]);
    n.lo=std::min(a,b); n.hi=std::max(a,b);
    n.valid=std::isfinite(n.lo) && !std::isnan(n.hi) && n.hi>=n.lo &&
        std::isfinite(n.o.x) && std::isfinite(n.o.y) && std::isfinite(n.o.z) &&
        std::isfinite(n.d.x) && std::isfinite(n.d.y) && std::isfinite(n.d.z);
    return n;
}
static bool axisNormalizedHit(const Ray& r,const AxisRay& n,const Box& b,double limit) {
    if(!n.valid) return b.hit(r,limit);
    double near=n.lo,far=n.hi;
    const double mappedLimit=std::fma(limit,r.d[n.axis],r.o[n.axis]);
    if(r.d[n.axis]>0) far=std::min(far,mappedLimit); else near=std::max(near,mappedLimit);
    // Mapping t to normalized dominant-axis coordinate is monotone; clip that slab directly.
    near=std::max(near,b.lo[n.axis]); far=std::min(far,std::nextafter(b.hi[n.axis],INFINITY));
    if(near>far) return false;
    for(int k=0;k<3;++k) if(k!=n.axis) {
        if(n.d[k]==0) { if(n.o[k]<b.lo[k] || n.o[k]>b.hi[k]) return false; continue; }
        double a=(b.lo[k]-n.o[k])/n.d[k], z=(b.hi[k]-n.o[k])/n.d[k];
        if(a>z) std::swap(a,z);
        z=std::nextafter(z,INFINITY); near=std::max(near,a); far=std::min(far,z);
        if(near>far) return false;
    }
    return near<=far;
}

static void runAxisReplay(const Scene& s) {
    struct Pair { size_t rayIndex; Box box; double limit; };
    std::vector<Pair> pairs; pairs.reserve(1u<<20);
    // Deterministic ray/node pairs replay the same fixed workload for each kernel.
    std::vector<Ray> rays;
    for(int i=0;i<16384;++i) { Rng rng(0xA51C2025u+unsigned(i)); Vec o{-2+4*rng.uniform(),.1+2*rng.uniform(),-2+4*rng.uniform()}; rays.push_back({o,unit(Vec{rng.uniform()*2-1,-rng.uniform(),rng.uniform()*2-1})}); }
    for(int j=0;j<32;++j) for(size_t i=0;i<rays.size();++i) {
        const auto& node=s.nodes[(i*97+size_t(j)*7919)%s.nodes.size()];
        pairs.push_back({i,node.box,INFINITY});
    }
    std::vector<AxisRay> normalized; normalized.reserve(rays.size());
    for(const Ray& r:rays) normalized.push_back(normalizeAxis(r));
    size_t hits=0; for(const auto& p:pairs) hits+=p.box.hit(rays[p.rayIndex],p.limit);
    for(const auto& p:pairs) if(p.box.hit(rays[p.rayIndex],p.limit)!=axisNormalizedHit(rays[p.rayIndex],normalized[p.rayIndex],p.box,p.limit))
        throw std::runtime_error("axis-normalized ray-box mismatch");
    const Box& root=s.nodes[0].box;
    const Vec center=(root.lo+root.hi)*.5;
    const std::vector<Ray> edgeRays={
        {center,{0,1,0},0,INFINITY},
        {{root.hi.x+1,center.y,center.z},{0,1,0},0,INFINITY},
        {{root.lo.x-1,root.hi.y,center.z},{1,0,0},0,INFINITY},
        {{center.x,center.y,center.z},{0,0,0},0,INFINITY},
        {{root.hi.x+1,center.y,center.z},{0,0,0},0,INFINITY},
        {{root.lo.x-1,center.y,center.z},{std::numeric_limits<double>::denorm_min(),0,0},0,INFINITY}
    };
    for(const Ray& r:edgeRays) if(root.hit(r,INFINITY)!=axisNormalizedHit(r,normalizeAxis(r),root,INFINITY))
        throw std::runtime_error("axis-normalized parallel, grazing, or subnormal mismatch");
    struct Pair4 { Ray rays[4]; Box boxes[4]; double limits[4]; Vec inverses[4]; size_t rayIndex[4]; unsigned expected; };
    std::vector<Pair4> packets(pairs.size()/4);
    for(size_t i=0;i<packets.size();++i) {
        Pair4& packet=packets[i]; packet.expected=0;
        for(int lane=0;lane<4;++lane) {
            const Pair& p=pairs[i*4+size_t(lane)];
            packet.rayIndex[lane]=p.rayIndex;
            packet.rays[lane]=rays[p.rayIndex]; packet.boxes[lane]=p.box; packet.limits[lane]=p.limit;
            packet.inverses[lane]={1/packet.rays[lane].d.x,1/packet.rays[lane].d.y,1/packet.rays[lane].d.z};
            if(p.box.hit(packet.rays[lane],p.limit)) packet.expected|=1u<<lane;
        }
        const unsigned divide=boxMask4(packet.rays,packet.boxes,packet.limits,15);
        const unsigned inverse=boxMask4(packet.rays,packet.boxes,packet.limits,15,packet.inverses);
        if(divide!=packet.expected || inverse!=packet.expected)
            throw std::runtime_error("fixed-pair AVX2 divide/reciprocal box mask mismatch");
    }
    volatile uint64_t sink=0; double divMs=0,normMs=0,packetDivMs=0,packetInvMs=0;
    std::vector<AxisRay> replayNormalized(rays.size());
    std::vector<Vec> replayInverse(rays.size());
    int order[4]={0,1,2,3};
    for(int rep=0;rep<13;++rep) {
        std::rotate(order,order+1,order+4);
        for(int mode:order) { auto start=Clock::now(); for(int inner=0;inner<4;++inner) {
            if(mode==0) for(const auto& p:pairs) sink+=p.box.hit(rays[p.rayIndex],p.limit);
            else if(mode==1) {
                for(size_t i=0;i<rays.size();++i) replayNormalized[i]=normalizeAxis(rays[i]);
                for(const auto& p:pairs) sink+=axisNormalizedHit(rays[p.rayIndex],replayNormalized[p.rayIndex],p.box,p.limit);
            } else if(mode==2) for(const Pair4& packet:packets)
                sink+=boxMask4(packet.rays,packet.boxes,packet.limits,15);
            else {
                for(size_t i=0;i<rays.size();++i)
                    replayInverse[i]={1/rays[i].d.x,1/rays[i].d.y,1/rays[i].d.z};
                for(const Pair4& packet:packets) {
                    Vec inverse[4];
                    for(int lane=0;lane<4;++lane) inverse[lane]=replayInverse[packet.rayIndex[lane]];
                    sink+=boxMask4(packet.rays,packet.boxes,packet.limits,15,inverse);
                }
            }
        }
            double* total=mode==0?&divMs:mode==1?&normMs:mode==2?&packetDivMs:&packetInvMs;
            *total+=std::chrono::duration<double,std::milli>(Clock::now()-start).count(); }
    }
    std::printf("{\"class\":\"axis_normalized_fixed_box_replay\",\"rays\":%zu,\"pairs\":%zu,\"hits\":%zu,\"divide_ms\":%.6f,\"axis_normalized_ms\":%.6f,\"packet_divide_ms\":%.6f,\"packet_inverse_ms\":%.6f,\"ratio\":%.6f,\"sink\":%llu}\n",rays.size(),pairs.size(),hits,divMs/13,normMs/13,packetDivMs/13,packetInvMs/13,normMs/divMs,(unsigned long long)sink);
}

static bool same(const Hit&,const Hit&);
static double millis(Clock::time_point,Clock::time_point);
static void intersectBatch4(const Scene&,const Ray*,Hit*,size_t,uint64_t&,uint64_t&,
                            Stats*,unsigned,uint64_t*,uint64_t*,bool,bool);

static void runInverseClass(const Scene& s,const Scene& bvh8,const Scene& bvh8Inv,
                            const std::vector<Ray>& rays,const char* label) {
    std::vector<Hit> reference(rays.size()),wide(rays.size()),wideInv(rays.size()),packet(rays.size()); Stats stats;
    for(size_t i=0;i<rays.size();++i) {
        s.intersect(rays[i],reference[i],stats,false,false);
        Stats ws,wi; bvh8.intersect(rays[i],wide[i],ws,false,false); bvh8Inv.intersect(rays[i],wideInv[i],wi,false,false);
        if(!same(reference[i],wide[i]) || !same(reference[i],wideInv[i]))
            throw std::runtime_error("BVH8 reciprocal reference mismatch");
    }
    for(bool useInverse:{false,true}) {
        uint64_t lanes=0,slots=0; Stats ls[4]{};
        intersectBatch4(s,rays.data(),packet.data(),rays.size(),lanes,slots,ls,0,nullptr,nullptr,useInverse,false);
        for(size_t i=0;i<rays.size();++i) if(!same(reference[i],packet[i]))
            throw std::runtime_error(useInverse?"reciprocal packet mismatch":"divide packet mismatch");
    }
    volatile uint64_t sink=0; double times[5]{}; int order[5]={0,1,2,3,4};
    for(int rep=0;rep<11;++rep) {
        for(int i=0;i<5;++i) order[i]=(i+rep)%5;
        if(rep&1) std::reverse(order,order+5);
        for(int mode:order) {
            auto start=Clock::now();
            for(int inner=0;inner<5;++inner) {
                if(mode==0 || mode>=3) {
                    const Scene& scene=mode==0?s:(mode==3?bvh8:bvh8Inv);
                    for(const Ray& ray:rays) { Hit h; Stats st; scene.intersect(ray,h,st,false,false); sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests; }
                } else {
                    uint64_t lanes=0,slots=0; Stats ls[4]{};
                    intersectBatch4(s,rays.data(),packet.data(),rays.size(),lanes,slots,ls,0,nullptr,nullptr,mode==2,false);
                    for(const Hit& h:packet) sink+=uint64_t(h.primitive+1);
                    for(const Stats& st:ls) sink+=st.boxTests+st.primitiveTests;
                }
            }
            times[mode]+=millis(start,Clock::now());
        }
    }
    for(double& t:times) t/=11;
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"binary_ms\":%.6f,\"divide_packet_ms\":%.6f,\"inverse_packet_ms\":%.6f,\"bvh8_divide_ms\":%.6f,\"bvh8_inverse_ms\":%.6f,\"ratio_inverse_over_divide\":%.9f,\"sink\":%llu}\n",
        label,rays.size(),times[0],times[1],times[2],times[3],times[4],times[2]/times[1],(unsigned long long)sink);
}

static void intersectBatch4(const Scene& s,const Ray* rays,Hit* hits,size_t count,uint64_t& nodeLanes,uint64_t& nodeSlots,
                            Stats* laneStats=nullptr,unsigned scalarBelow=0,
                            uint64_t* fallbackCalls=nullptr,uint64_t* fallbackRays=nullptr,bool reciprocal=false,bool any=false) {
    for(size_t first=0;first<count;first+=4) {
        const size_t n=std::min<size_t>(4,count-first);
        alignas(32) Ray lanes[4]{};
        alignas(32) Box boxes[4]{};
        alignas(32) double limits[4];
        Vec inverse[4]{};
        bool inverseFinite=true;
        int stack[4][128]{}; int top[4]{};
        unsigned active=(1u<<unsigned(n))-1u;
        for(size_t lane=0;lane<n;++lane) {
            lanes[lane]=rays[first+lane]; hits[first+lane].t=lanes[lane].hi;
            if(reciprocal) {
                inverse[lane]={lanes[lane].d.x==0 ? 0 : 1.0/lanes[lane].d.x,
                               lanes[lane].d.y==0 ? 0 : 1.0/lanes[lane].d.y,
                               lanes[lane].d.z==0 ? 0 : 1.0/lanes[lane].d.z};
                inverseFinite &= std::isfinite(inverse[lane].x) && std::isfinite(inverse[lane].y) && std::isfinite(inverse[lane].z);
                for(int axis=0;axis<3;++axis) {
                    if(lanes[lane].d[axis]!=0 && !std::isnormal(lanes[lane].d[axis])) inverseFinite=false;
                    const double maxCoord=std::max({1.0,std::abs(s.nodes[0].box.lo[axis]),
                        std::abs(lanes[lane].o[axis]),std::abs(s.nodes[0].box.hi[axis])});
                    const double invAbs=std::abs(inverse[lane][axis]);
                    if(invAbs>0 && maxCoord>std::numeric_limits<double>::max()/(32*invAbs)) inverseFinite=false;
                }
            }
            hits[first+lane].primitive=-1; stack[lane][top[lane]++]=0;
        }
        for(int lane=int(n);lane<4;++lane) { lanes[lane]=lanes[0]; limits[lane]=0; }
        auto scalarFinish=[&](size_t lane) {
            const Ray& ray=lanes[lane]; Hit& h=hits[first+lane];
            while(top[lane]) {
                const int id=stack[lane][--top[lane]]; const Node& node=s.nodes[size_t(id)];
                if(laneStats) ++laneStats[lane].boxTests;
                if(!node.box.hit(ray,h.t)) continue;
                if(node.left>=0) {
                    if(top[lane]+2>128) throw std::runtime_error("scalar fallback stack overflow");
                    stack[lane][top[lane]++]=node.right; stack[lane][top[lane]++]=node.left;
                } else for(int i=node.begin;i<node.end;++i) {
                    if(laneStats) ++laneStats[lane].primitiveTests;
                    const int primitive=s.order[size_t(i)]; double t=h.t; Vec normal{};
                    const int face=s.faceIndex.empty()?-1:s.faceIndex[size_t(primitive)];
                    const bool found=face>=0 ? s.primitives[size_t(primitive)].intersectFace(ray,t,normal,&s.faceData[size_t(face)])
                                              : s.primitives[size_t(primitive)].intersect(ray,t,normal);
                    if(found) { h.t=t; h.primitive=primitive; h.n=normal; h.p=ray.o+ray.d*t;
                        if(any) { top[lane]=0; break; } }
                }
            }
        };
        while(active) {
            const unsigned activeCount=unsigned((active&1u)!=0)+unsigned((active&2u)!=0)+
                                       unsigned((active&4u)!=0)+unsigned((active&8u)!=0);
            if(scalarBelow && activeCount<scalarBelow) {
                if(fallbackCalls) ++*fallbackCalls;
                if(fallbackRays) *fallbackRays+=activeCount;
                for(size_t lane=0;lane<n;++lane) if(active&(1u<<lane)) scalarFinish(lane);
                break;
            }
            unsigned current=0;
            int nodeIds[4]{-1,-1,-1,-1};
            for(size_t lane=0;lane<n;++lane) if(top[lane]) {
                nodeIds[lane]=stack[lane][--top[lane]];
                boxes[lane]=s.nodes[size_t(nodeIds[lane])].box;
                limits[lane]=hits[first+lane].t; current|=1u<<lane;
            }
            for(size_t lane=n;lane<4;++lane) { boxes[lane]=boxes[0]; limits[lane]=0; }
            if(!current) break;
            nodeLanes+=unsigned((current&1u)!=0)+unsigned((current&2u)!=0)+unsigned((current&4u)!=0)+unsigned((current&8u)!=0);
            nodeSlots+=4;
            if(laneStats) for(size_t lane=0;lane<n;++lane) if(current&(1u<<lane)) ++laneStats[lane].boxTests;
            const unsigned hitMask=boxMask4(lanes,boxes,limits,current,reciprocal&&inverseFinite?inverse:nullptr);
            for(size_t lane=0;lane<n;++lane) if(hitMask&(1u<<lane)) {
                const Node& node=s.nodes[size_t(nodeIds[lane])];
                Hit& h=hits[first+lane]; const Ray& ray=lanes[lane];
                if(node.left>=0) {
                    if(top[lane]+2>128) throw std::runtime_error("packet traversal stack overflow");
                    stack[lane][top[lane]++]=node.right; stack[lane][top[lane]++]=node.left;
                } else for(int i=node.begin;i<node.end;++i) {
                    if(laneStats) ++laneStats[lane].primitiveTests;
                    const int primitive=s.order[size_t(i)]; double t=h.t; Vec normal{};
                    const int face=s.faceIndex.empty()?-1:s.faceIndex[size_t(primitive)];
                    const bool found=face>=0 ? s.primitives[size_t(primitive)].intersectFace(ray,t,normal,&s.faceData[size_t(face)])
                                              : s.primitives[size_t(primitive)].intersect(ray,t,normal);
                    if(found) { h.t=t; h.primitive=primitive; h.n=normal; h.p=ray.o+ray.d*t;
                        if(any) { top[lane]=0; break; } }
                }
            }
            active=0;
            for(size_t lane=0;lane<n;++lane) if(top[lane]) active|=1u<<lane;
        }
    }
}

static void intersectRefill4(const Scene& s,const Ray* rays,Hit* hits,size_t count,
                             uint64_t& nodeLanes,uint64_t& nodeSlots,uint64_t& refills,
                             Stats* laneStats=nullptr,bool any=false) {
    alignas(32) Ray lanes[4]{}; alignas(32) Box boxes[4]{}; double limits[4]{};
    Hit currentHits[4]{}; size_t rayIds[4]{}; int stack[4][128]{}; int top[4]{};
    size_t next=0; unsigned active=0;
    for(size_t lane=0;lane<4 && next<count;++lane) {
        rayIds[lane]=next++; lanes[lane]=rays[rayIds[lane]]; currentHits[lane].t=lanes[lane].hi;
        currentHits[lane].primitive=-1; stack[lane][top[lane]++]=0; active|=1u<<lane;
    }
    while(active) {
        for(size_t lane=0;lane<4;++lane) if((active&(1u<<lane)) && top[lane]==0) {
            hits[rayIds[lane]]=currentHits[lane];
            if(next<count) {
                rayIds[lane]=next++; lanes[lane]=rays[rayIds[lane]]; currentHits[lane]=Hit{};
                currentHits[lane].t=lanes[lane].hi; currentHits[lane].primitive=-1;
                stack[lane][top[lane]++]=0; ++refills;
            } else active&=~(1u<<lane);
        }
        if(!active) break;
        unsigned current=0; int nodeIds[4]{-1,-1,-1,-1};
        for(size_t lane=0;lane<4;++lane) if(active&(1u<<lane)) {
            nodeIds[lane]=stack[lane][--top[lane]]; boxes[lane]=s.nodes[size_t(nodeIds[lane])].box;
            limits[lane]=currentHits[lane].t; current|=1u<<lane;
        }
        for(size_t lane=0;lane<4;++lane) if(!(current&(1u<<lane))) { boxes[lane]=boxes[0]; limits[lane]=0; }
        nodeLanes+=unsigned((current&1u)!=0)+unsigned((current&2u)!=0)+unsigned((current&4u)!=0)+unsigned((current&8u)!=0);
        nodeSlots+=4;
        if(laneStats) for(size_t lane=0;lane<4;++lane) if(current&(1u<<lane)) ++laneStats[lane].boxTests;
        const unsigned hitMask=boxMask4(lanes,boxes,limits,current);
        for(size_t lane=0;lane<4;++lane) if(hitMask&(1u<<lane)) {
            const Node& node=s.nodes[size_t(nodeIds[lane])]; Hit& h=currentHits[lane]; const Ray& ray=lanes[lane];
            if(node.left>=0) {
                if(top[lane]+2>128) throw std::runtime_error("refill packet stack overflow");
                stack[lane][top[lane]++]=node.right; stack[lane][top[lane]++]=node.left;
            } else for(int i=node.begin;i<node.end;++i) {
                if(laneStats) ++laneStats[lane].primitiveTests;
                const int primitive=s.order[size_t(i)]; double t=h.t; Vec normal{};
                const int face=s.faceIndex.empty()?-1:s.faceIndex[size_t(primitive)];
                const bool found=face>=0 ? s.primitives[size_t(primitive)].intersectFace(ray,t,normal,&s.faceData[size_t(face)])
                                          : s.primitives[size_t(primitive)].intersect(ray,t,normal);
                if(found) { h.t=t; h.primitive=primitive; h.n=normal; h.p=ray.o+ray.d*t;
                    if(any) { top[lane]=0; break; } }
            }
        }
    }
}

static bool same(const Hit& a,const Hit& b) {
    return a.primitive==b.primitive && (a.primitive<0 ||
        (a.t==b.t && a.n.x==b.n.x && a.n.y==b.n.y && a.n.z==b.n.z));
}

static double millis(Clock::time_point a,Clock::time_point b) {
    return std::chrono::duration<double,std::milli>(b-a).count();
}

static bool intersectAxisTree(const Scene& s,const Ray& ray,const AxisRay& normalized,
                              Hit& hit,Stats& stats) {
    hit.t=ray.hi; hit.primitive=-1;
    int stack[64],size=0;
    stack[size++]=0;
    while(size) {
        const Node& node=s.nodes[size_t(stack[--size])];
        ++stats.boxTests;
        if(!axisNormalizedHit(ray,normalized,node.box,hit.t)) continue;
        if(node.left<0) {
            for(int j=node.begin;j<node.end;++j) {
                const int id=s.order[size_t(j)];
                ++stats.primitiveTests;
                Vec normal; double t=hit.t;
                const int face=s.faceIndex.empty() ? -1 : s.faceIndex[size_t(id)];
                const bool found=face>=0
                    ? s.primitives[size_t(id)].intersectFace(ray,t,normal,&s.faceData[size_t(face)])
                    : s.primitives[size_t(id)].intersect(ray,t,normal);
                if(found) {
                    hit.t=t; hit.n=normal; hit.p=ray.o+ray.d*t; hit.primitive=id;
                }
            }
        } else {
            stack[size++]=node.right;
            stack[size++]=node.left;
        }
    }
    return hit.primitive>=0;
}

static void runAxisTraversal(const Scene& s,const Scene& bvh8,const std::vector<Ray>& rays,
                             const char* label) {
    std::vector<Hit> reference(rays.size()),candidate(rays.size()),wide(rays.size());
    std::vector<AxisRay> normalized(rays.size());
    for(size_t i=0;i<rays.size();++i) {
        Stats a,b,c;
        s.intersect(rays[i],reference[i],a,false,false);
        normalized[i]=normalizeAxis(rays[i]);
        intersectAxisTree(s,rays[i],normalized[i],candidate[i],b);
        bvh8.intersect(rays[i],wide[i],c,false,false);
        if(!same(reference[i],candidate[i]) || !same(reference[i],wide[i]))
            throw std::runtime_error("axis-normalized BVH traversal reference mismatch");
    }
    const Box& root=s.nodes[0].box;
    const Vec center=(root.lo+root.hi)*.5;
    const std::vector<Ray> edgeRays={
        {center,{0,1,0},0,INFINITY},
        {{root.hi.x+1,center.y,center.z},{0,1,0},0,INFINITY},
        {{root.lo.x-1,root.hi.y,center.z},{1,0,0},0,INFINITY},
        {center,{0,0,0},0,INFINITY},
        {{root.lo.x-1,center.y,center.z},{std::numeric_limits<double>::denorm_min(),0,0},0,INFINITY},
        {{root.lo.x-1,center.y,center.z},{1,1e-14,-1e-14},0,INFINITY}
    };
    for(const Ray& ray:edgeRays) {
        Hit a,b,c; Stats sa,sb,sc;
        s.intersect(ray,a,sa,false,false);
        intersectAxisTree(s,ray,normalizeAxis(ray),b,sb);
        bvh8.intersect(ray,c,sc,false,false);
        if(!same(a,b) || !same(a,c))
            throw std::runtime_error("axis-normalized BVH edge traversal mismatch");
    }
    volatile uint64_t sink=0;
    double scalarMs=0,axisMs=0,bvh8Ms=0;
    int order[3]={0,1,2};
    for(int rep=0;rep<21;++rep) {
        std::rotate(order,order+1,order+3);
        if(rep&1) std::reverse(order,order+3);
        for(int mode:order) {
            const auto start=Clock::now();
            for(int inner=0;inner<3;++inner) for(size_t i=0;i<rays.size();++i) {
                Hit h; Stats st;
                if(mode==0) s.intersect(rays[i],h,st,false,false);
                else if(mode==1) {
                    AxisRay n=normalizeAxis(rays[i]);
                    intersectAxisTree(s,rays[i],n,h,st);
                } else bvh8.intersect(rays[i],h,st,false,false);
                sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests;
            }
            double* total=mode==0?&scalarMs:mode==1?&axisMs:&bvh8Ms;
            *total+=millis(start,Clock::now());
        }
    }
    scalarMs/=21; axisMs/=21; bvh8Ms/=21;
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"binary_scalar_ms\":%.6f,\"binary_axis_normalized_ms\":%.6f,\"bvh8_ms\":%.6f,\"axis_over_binary\":%.9f,\"axis_over_bvh8\":%.9f,\"sink\":%llu}\n",
        label,rays.size(),scalarMs,axisMs,bvh8Ms,axisMs/scalarMs,axisMs/bvh8Ms,(unsigned long long)sink);
}

static uint64_t morton4(Vec value,Vec lo,Vec hi) {
    unsigned q[3]{};
    for(int axis=0;axis<3;++axis) {
        double t=hi[axis]>lo[axis] ? (value[axis]-lo[axis])/(hi[axis]-lo[axis]) : 0;
        q[axis]=unsigned(std::clamp(t,0.,1.)*15.);
    }
    uint64_t code=0;
    for(unsigned bit=0;bit<4;++bit) for(unsigned axis=0;axis<3;++axis)
        code|=uint64_t((q[axis]>>bit)&1u)<<(3*bit+axis);
    return code;
}

struct SortScratch {
    std::vector<size_t> order,temp;
    std::vector<Ray> rays;
    std::vector<Hit> hits;
    std::vector<size_t> counts,offsets;
    explicit SortScratch(size_t count):order(count),temp(count),rays(count),hits(count),counts(4096),offsets(4096) {}
};

static void intersectSorted4(const Scene& s,const std::vector<Ray>& rays,std::vector<Hit>& hits,
                             int keyMode,SortScratch& scratch,uint64_t& lanes,uint64_t& slots) {
    const Vec dirLo{-1,-1,-1},dirHi{1,1,1}; const Box& bounds=s.nodes[0].box;
    auto directionKey=[&](size_t i) { return size_t(morton4(rays[i].d,dirLo,dirHi)); };
    auto originKey=[&](size_t i) { return size_t(morton4(rays[i].o,bounds.lo,bounds.hi)); };
    auto countingPass=[&](const std::vector<size_t>& input,std::vector<size_t>& output,auto&& key) {
        std::fill(scratch.counts.begin(),scratch.counts.end(),0);
        for(size_t i:input) ++scratch.counts[key(i)];
        size_t sum=0;
        for(size_t bin=0;bin<scratch.counts.size();++bin) {
            const size_t n=scratch.counts[bin]; scratch.offsets[bin]=sum; sum+=n;
        }
        for(size_t i:input) output[scratch.offsets[key(i)]++]=i;
    };
    std::iota(scratch.order.begin(),scratch.order.end(),size_t(0));
    if(keyMode==3) {
        countingPass(scratch.order,scratch.temp,originKey);
        countingPass(scratch.temp,scratch.order,directionKey);
    } else {
        if(keyMode==1) countingPass(scratch.order,scratch.temp,directionKey);
        else countingPass(scratch.order,scratch.temp,originKey);
        scratch.order.swap(scratch.temp);
    }
    for(size_t i=0;i<rays.size();++i) scratch.rays[i]=rays[scratch.order[i]];
    Stats laneStats[4]{};
    intersectBatch4(s,scratch.rays.data(),scratch.hits.data(),rays.size(),lanes,slots,laneStats);
    for(size_t i=0;i<rays.size();++i) hits[scratch.order[i]]=scratch.hits[i];
}

static void runClass(const Scene& s,const Scene& bvh8,const std::vector<Ray>& rays,const char* label) {
    std::vector<Hit> reference(rays.size()),wideReference(rays.size()),packet(rays.size()); Stats stats;
    for(size_t i=0;i<rays.size();++i) {
        s.intersect(rays[i],reference[i],stats,false,false);
        Stats wideStats; bvh8.intersect(rays[i],wideReference[i],wideStats,false,false);
    }
    uint64_t lanes=0,slots=0; Stats laneStats[4]{};
    intersectBatch4(s,rays.data(),packet.data(),rays.size(),lanes,slots,laneStats);
    for(size_t i=0;i<rays.size();++i) if(!same(reference[i],packet[i])) {
        std::fprintf(stderr,"%s mismatch ray=%zu ref=%d got=%d t=%.17g/%.17g\n",label,i,
                     reference[i].primitive,packet[i].primitive,reference[i].t,packet[i].t);
        throw std::runtime_error("ray packet correctness mismatch");
    }
    for(size_t i=0;i<rays.size();++i) if(!same(wideReference[i],packet[i]))
        throw std::runtime_error("ray packet and BVH8 correctness mismatch");
    SortScratch scratch(rays.size());
    for(int keyMode=1;keyMode<=3;++keyMode) {
        uint64_t work=0,slotWork=0;
        intersectSorted4(s,rays,packet,keyMode,scratch,work,slotWork);
        for(size_t i=0;i<rays.size();++i) if(!same(reference[i],packet[i]))
            throw std::runtime_error("sorted ray packet correctness mismatch");
    }
    int order[6]={0,1,2,3,4,5}; volatile uint64_t sink=0;
    double timeMs[6]{}; uint64_t activeLanes[5]{},laneSlots[5]{};
    for(int rep=0;rep<7;++rep) {
        const int rotate=rep%6;
        for(int i=0;i<6;++i) order[i]=(i+rotate)%6;
        if(rep&1) std::reverse(order,order+6);
        for(int mode:order) {
        const auto start=Clock::now();
        for(int inner=0;inner<5;++inner) {
            if(mode==0) for(const Ray& r:rays) {
                Hit h; Stats st; s.intersect(r,h,st,false,false);
                sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests;
            }
            else if(mode==1) { uint64_t work=0,slotWork=0; Stats laneWork[4]{}; intersectBatch4(s,rays.data(),packet.data(),rays.size(),work,slotWork,laneWork);
                   activeLanes[0]+=work; laneSlots[0]+=slotWork;
                   for(const Hit& h:packet) sink+=uint64_t(h.primitive+1);
                   for(const Stats& st:laneWork) sink+=st.boxTests+st.primitiveTests; }
            else if(mode>=2 && mode<=4) {
                uint64_t work=0,slotWork=0; intersectSorted4(s,rays,packet,mode-1,scratch,work,slotWork);
                activeLanes[mode-1]+=work; laneSlots[mode-1]+=slotWork;
                for(const Hit& h:packet) sink+=uint64_t(h.primitive+1);
            } else for(const Ray& r:rays) { Hit h; Stats st; bvh8.intersect(r,h,st,false,false); sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests; }
        }
            timeMs[mode]+=millis(start,Clock::now());
        }
    }
    for(double& value:timeMs) value/=7;
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"node_ray_lanes\":%llu,\"node_lane_slots\":%llu,"
                "\"lane_fill\":%.9f,\"sorted_direction_fill\":%.9f,\"sorted_origin_fill\":%.9f,\"sorted_combined_fill\":%.9f,"
                "\"scalar_binary_ms\":%.6f,\"packet4_ms\":%.6f,\"direction_sort_packet_ms\":%.6f,"
                "\"origin_sort_packet_ms\":%.6f,\"combined_sort_packet_ms\":%.6f,\"bvh8_ms\":%.6f,"
                "\"ratio_packet_over_scalar\":%.9f,\"ratio_packet_over_bvh8\":%.9f,\"sort_memory_bytes\":%zu,\"sink\":%llu}\n",
        label,rays.size(),(unsigned long long)lanes,(unsigned long long)slots,
        slots?double(lanes)/slots:0,
        laneSlots[1]?double(activeLanes[1])/laneSlots[1]:0,
        laneSlots[2]?double(activeLanes[2])/laneSlots[2]:0,
        laneSlots[3]?double(activeLanes[3])/laneSlots[3]:0,
        timeMs[0],timeMs[1],timeMs[2],timeMs[3],timeMs[4],timeMs[5],timeMs[1]/timeMs[0],timeMs[1]/timeMs[5],
        (scratch.order.capacity()+scratch.temp.capacity()+scratch.counts.capacity()+scratch.offsets.capacity())*sizeof(size_t)
          +scratch.rays.capacity()*sizeof(Ray)+scratch.hits.capacity()*sizeof(Hit),
        (unsigned long long)sink);
}

static void runFallbackClass(const Scene& s,const Scene& bvh8,const std::vector<Ray>& rays,const char* label) {
    std::vector<Hit> reference(rays.size()),wide(rays.size()),packet(rays.size()); Stats stats;
    for(size_t i=0;i<rays.size();++i) {
        s.intersect(rays[i],reference[i],stats,false,false);
        Stats ws; bvh8.intersect(rays[i],wide[i],ws,false,false);
        if(!same(reference[i],wide[i])) throw std::runtime_error("fallback reference mismatch");
    }
    for(unsigned threshold=2;threshold<=4;++threshold) {
        uint64_t lanes=0,slots=0,calls=0,finished=0; Stats laneStats[4]{};
        intersectBatch4(s,rays.data(),packet.data(),rays.size(),lanes,slots,laneStats,threshold,&calls,&finished);
        for(size_t i=0;i<rays.size();++i) if(!same(reference[i],packet[i]))
            throw std::runtime_error("fallback correctness mismatch");
    }
    int order[5]={0,1,2,3,4}; volatile uint64_t sink=0; double times[5]{};
    uint64_t calls[3]{},fallbackRays[3]{};
    for(int rep=0;rep<11;++rep) {
        for(int i=0;i<5;++i) order[i]=(i+rep)%5;
        if(rep&1) std::reverse(order,order+5);
        for(int mode:order) {
            auto start=Clock::now();
            for(int inner=0;inner<5;++inner) {
                if(mode==0 || mode==4) for(const Ray& ray:rays) {
                    Hit h; Stats st; (mode==0?s:bvh8).intersect(ray,h,st,false,false);
                    sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests;
                } else {
                    const unsigned threshold=unsigned(mode+1);
                    uint64_t lanes=0,slots=0; Stats laneStats[4]{};
                    intersectBatch4(s,rays.data(),packet.data(),rays.size(),lanes,slots,laneStats,threshold,
                                    &calls[mode-1],&fallbackRays[mode-1]);
                    for(const Hit& h:packet) sink+=uint64_t(h.primitive+1);
                    for(const Stats& st:laneStats) sink+=st.boxTests+st.primitiveTests;
                }
            }
            times[mode]+=millis(start,Clock::now());
        }
    }
    for(double& v:times) v/=11;
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"binary_ms\":%.6f,\"fallback_2_ms\":%.6f,\"fallback_3_ms\":%.6f,\"fallback_4_ms\":%.6f,\"bvh8_ms\":%.6f,\"fallback_2_calls\":%llu,\"fallback_3_calls\":%llu,\"fallback_4_calls\":%llu,\"fallback_2_rays\":%llu,\"fallback_3_rays\":%llu,\"fallback_4_rays\":%llu,\"sink\":%llu}\n",
        label,rays.size(),times[0],times[1],times[2],times[3],times[4],
        (unsigned long long)calls[0],(unsigned long long)calls[1],(unsigned long long)calls[2],
        (unsigned long long)fallbackRays[0],(unsigned long long)fallbackRays[1],(unsigned long long)fallbackRays[2],
        (unsigned long long)sink);
}

static void runRefillClass(const Scene& s,const Scene& bvh8,const std::vector<Ray>& rays,const char* label) {
    std::vector<Hit> reference(rays.size()),wide(rays.size()),fixed(rays.size()),refill(rays.size()); Stats stats;
    for(size_t i=0;i<rays.size();++i) {
        s.intersect(rays[i],reference[i],stats,false,false); Stats ws; bvh8.intersect(rays[i],wide[i],ws,false,false);
        if(!same(reference[i],wide[i])) throw std::runtime_error("refill BVH8 reference mismatch");
    }
    uint64_t fixedLanes=0,fixedSlots=0,refillLanes=0,refillSlots=0,refillCount=0; Stats laneStats[4]{};
    intersectBatch4(s,rays.data(),fixed.data(),rays.size(),fixedLanes,fixedSlots,laneStats);
    intersectRefill4(s,rays.data(),refill.data(),rays.size(),refillLanes,refillSlots,refillCount,laneStats);
    for(size_t i=0;i<rays.size();++i)
        if(!same(reference[i],fixed[i]) || !same(reference[i],refill[i]))
            throw std::runtime_error("refill packet correctness mismatch");
    volatile uint64_t sink=0; double times[4]{}; int order[4]={0,1,2,3};
    for(int rep=0;rep<11;++rep) {
        for(int i=0;i<4;++i) order[i]=(i+rep)%4;
        if(rep&1) std::reverse(order,order+4);
        for(int mode:order) {
            auto start=Clock::now();
            for(int inner=0;inner<5;++inner) {
                if(mode==0 || mode==3) {
                    const Scene& scene=mode==0?s:bvh8;
                    for(const Ray& ray:rays) { Hit h; Stats st; scene.intersect(ray,h,st,false,false); sink+=uint64_t(h.primitive+1)+st.boxTests+st.primitiveTests; }
                } else if(mode==1) {
                    uint64_t lanes=0,slots=0; Stats ls[4]{};
                    intersectBatch4(s,rays.data(),fixed.data(),rays.size(),lanes,slots,ls);
                    for(const Hit& h:fixed) sink+=uint64_t(h.primitive+1);
                    for(const Stats& st:ls) sink+=st.boxTests+st.primitiveTests;
                } else {
                    uint64_t lanes=0,slots=0,refills=0; Stats ls[4]{};
                    intersectRefill4(s,rays.data(),refill.data(),rays.size(),lanes,slots,refills,ls);
                    for(const Hit& h:refill) sink+=uint64_t(h.primitive+1);
                    for(const Stats& st:ls) sink+=st.boxTests+st.primitiveTests;
                }
            }
            times[mode]+=millis(start,Clock::now());
        }
    }
    for(double& t:times) t/=11;
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"fixed_fill\":%.9f,\"refill_fill\":%.9f,\"refills\":%llu,\"binary_ms\":%.6f,\"fixed_ms\":%.6f,\"refill_ms\":%.6f,\"bvh8_ms\":%.6f,\"ratio_refill_over_fixed\":%.9f,\"ratio_refill_over_bvh8\":%.9f,\"sink\":%llu}\n",
        label,rays.size(),fixedSlots?double(fixedLanes)/fixedSlots:0,refillSlots?double(refillLanes)/refillSlots:0,
        (unsigned long long)refillCount,times[0],times[1],times[2],times[3],times[2]/times[1],times[2]/times[3],(unsigned long long)sink);
}

static void runVisibilityClass(const Scene& s,const Scene& bvh8,const std::vector<Ray>& rays,const char* label="finite_any_hit") {
    std::vector<unsigned char> reference(rays.size()); std::vector<Hit> fixed(rays.size()),refill(rays.size());
    Stats stats; uint64_t fixedLanes=0,fixedSlots=0,refillLanes=0,refillSlots=0,refills=0;
    for(size_t i=0;i<rays.size();++i) {
        Hit h,w; Stats hs,ws;
        reference[i]=s.intersect(rays[i],h,hs,false,true)?1:0;
        if((bvh8.intersect(rays[i],w,ws,false,true)?1:0)!=reference[i])
            throw std::runtime_error("visibility BVH8 occlusion mismatch");
    }
    Stats fixedStats[4]{},refillStats[4]{};
    intersectBatch4(s,rays.data(),fixed.data(),rays.size(),fixedLanes,fixedSlots,fixedStats,0,nullptr,nullptr,false,true);
    intersectRefill4(s,rays.data(),refill.data(),rays.size(),refillLanes,refillSlots,refills,refillStats,true);
    for(size_t i=0;i<rays.size();++i)
        if((fixed[i].primitive>=0)!=bool(reference[i]) || (refill[i].primitive>=0)!=bool(reference[i]))
            throw std::runtime_error("visibility packet occlusion mismatch");
    volatile uint64_t sink=0; double times[4]{}; int order[4]={0,1,2,3};
    for(int rep=0;rep<11;++rep) {
        for(int i=0;i<4;++i) order[i]=(i+rep)%4;
        if(rep&1) std::reverse(order,order+4);
        for(int mode:order) {
            auto start=Clock::now();
            for(int inner=0;inner<5;++inner) {
                if(mode==0 || mode==3) {
                    const Scene& scene=mode==0?s:bvh8;
                    for(const Ray& ray:rays) { Hit h; Stats st; const bool hit=scene.intersect(ray,h,st,false,true); sink+=unsigned(hit)+st.boxTests+st.primitiveTests; }
                } else if(mode==1) {
                    uint64_t lanes=0,slots=0; Stats ls[4]{};
                    intersectBatch4(s,rays.data(),fixed.data(),rays.size(),lanes,slots,ls,0,nullptr,nullptr,false,true);
                    for(const Hit& h:fixed) sink+=unsigned(h.primitive>=0);
                    for(const Stats& st:ls) sink+=st.boxTests+st.primitiveTests;
                } else {
                    uint64_t lanes=0,slots=0,count=0; Stats ls[4]{};
                    intersectRefill4(s,rays.data(),refill.data(),rays.size(),lanes,slots,count,ls,true);
                    for(const Hit& h:refill) sink+=unsigned(h.primitive>=0);
                    for(const Stats& st:ls) sink+=st.boxTests+st.primitiveTests;
                }
            }
            times[mode]+=millis(start,Clock::now());
        }
    }
    for(double& t:times) t/=11;
    const size_t blocked=std::accumulate(reference.begin(),reference.end(),size_t(0));
    std::printf("{\"class\":\"%s\",\"rays\":%zu,\"blocked\":%zu,\"fixed_fill\":%.9f,\"refill_fill\":%.9f,\"refills\":%llu,\"binary_ms\":%.6f,\"fixed_ms\":%.6f,\"refill_ms\":%.6f,\"bvh8_ms\":%.6f,\"ratio_refill_over_fixed\":%.9f,\"ratio_refill_over_bvh8\":%.9f,\"sink\":%llu}\n",
        label,rays.size(),blocked,fixedSlots?double(fixedLanes)/fixedSlots:0,refillSlots?double(refillLanes)/refillSlots:0,
        (unsigned long long)refills,times[0],times[1],times[2],times[3],times[2]/times[1],times[2]/times[3],(unsigned long long)sink);
}

int main(int argc,char** argv) try {
    if(argc<2) return 2;
    if(!Scene::hasAvx2()) return 0;
    Scene s; s.load(argv[1]); s.sah=true; s.cacheFaces=true; s.build();
    Scene bvh8; bvh8.load(argv[1]); bvh8.sah=true; bvh8.cacheFaces=true;
    bvh8.eight=true; bvh8.avx=true; bvh8.build();
    Scene bvh8Inv; bvh8Inv.load(argv[1]); bvh8Inv.sah=true; bvh8Inv.cacheFaces=true;
    bvh8Inv.eight=true; bvh8Inv.avx=true; bvh8Inv.reciprocal=true; bvh8Inv.build();
    std::vector<Ray> camera,random,visibility;
    const CameraFrame frame=makeCameraFrame(s);
    for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x) for(int q=0;q<4;++q) {
        Rng rng(uint64_t(y*s.width+x)*1315423911u+uint64_t(q)*2654435761u);
        camera.push_back(cameraRay(frame,x+rng.uniform(),y+rng.uniform()));
    }
    for(int i=0;i<8192;++i) {
        Rng rng(0x387421u+unsigned(i));
        Vec origin{-2+4*rng.uniform(),.1+2*rng.uniform(),-2+4*rng.uniform()};
        Vec direction=unit(Vec{rng.uniform()*2-1,-rng.uniform(),rng.uniform()*2-1});
        random.push_back({origin,direction});
        Rng shadowRng(0x49ab31u+unsigned(i)); Ray shadow{origin,direction}; shadow.hi=.05+3.95*shadowRng.uniform();
        visibility.push_back(shadow);
    }
    std::vector<Ray> edge;
    const Box& root=s.nodes[0].box;
    const Vec center=(root.lo+root.hi)*.5;
    auto setComponent=[](Vec& v,int axis,double value) {
        if(axis==0) v.x=value; else if(axis==1) v.y=value; else v.z=value;
    };
    for(int axis=0;axis<3;++axis) for(int side=0;side<4;++side) {
        Vec origin=center,direction{};
        setComponent(direction,axis,side&1 ? -1 : 1);
        int other0=(axis+1)%3,other1=(axis+2)%3;
        setComponent(origin,other0,(side&2) ? root.hi[other0] : root.lo[other0]);
        setComponent(origin,other1,center[other1]);
        edge.push_back({origin,direction,0,std::numeric_limits<double>::infinity()});
    }
    for(int axis=0;axis<3;++axis) for(int sign=0;sign<2;++sign) for(int corner=0;corner<4;++corner) {
        Vec origin=center,direction{};
        setComponent(origin,axis,sign ? root.hi[axis]+1 : root.lo[axis]-1);
        setComponent(direction,axis,sign ? -1 : 1);
        const int a=(axis+1)%3,b=(axis+2)%3;
        setComponent(origin,a,(corner&1)?root.hi[a]:root.lo[a]);
        setComponent(origin,b,(corner&2)?root.hi[b]:root.lo[b]);
        setComponent(direction,a,(corner&1)?1e-14:-1e-14);
        setComponent(direction,b,(corner&2)?-1e-14:1e-14);
        edge.push_back({origin,direction,0,std::numeric_limits<double>::infinity()});
    }
    for(size_t n=1;n<=edge.size();++n) {
        std::vector<Hit> reference(n),candidate(n),refilled(n); Stats stats;
        for(size_t i=0;i<n;++i) s.intersect(edge[i],reference[i],stats,false,false);
        for(size_t i=0;i<n;++i) {
            Hit wide,wideInverse; Stats wideStats,wideInverseStats;
            bvh8.intersect(edge[i],wide,wideStats,false,false);
            bvh8Inv.intersect(edge[i],wideInverse,wideInverseStats,false,false);
            if(!same(reference[i],wide) || !same(reference[i],wideInverse))
                throw std::runtime_error("axis-parallel or near-grazing BVH8 reference mismatch");
        }
        uint64_t lanes=0,slots=0; Stats laneStats[4]{};
        intersectBatch4(s,edge.data(),candidate.data(),n,lanes,slots,laneStats);
        for(size_t i=0;i<n;++i) if(!same(reference[i],candidate[i]))
            throw std::runtime_error("axis-parallel or partial-packet edge case mismatch");
        intersectBatch4(s,edge.data(),candidate.data(),n,lanes,slots,laneStats,0,nullptr,nullptr,true);
        for(size_t i=0;i<n;++i) if(!same(reference[i],candidate[i]))
            throw std::runtime_error("reciprocal axis-parallel or partial-packet edge mismatch");
        uint64_t refillLanes=0,refillSlots=0,refills=0;
        intersectRefill4(s,edge.data(),refilled.data(),n,refillLanes,refillSlots,refills);
        for(size_t i=0;i<n;++i) if(!same(reference[i],refilled[i]))
            throw std::runtime_error("refill axis-parallel or partial-packet edge mismatch");
    }
    if(argc>2 && std::strcmp(argv[2],"fallback")==0) {
        runFallbackClass(s,bvh8,camera,"camera"); runFallbackClass(s,bvh8,random,"random");
    } else if(argc>2 && std::strcmp(argv[2],"refill")==0) {
        runRefillClass(s,bvh8,camera,"camera"); runRefillClass(s,bvh8,random,"random");
        runVisibilityClass(s,bvh8,visibility);
    } else if(argc>2 && std::strcmp(argv[2],"shadow")==0) {
        if(argc<4) throw std::runtime_error("shadow mode needs a binary captured ray file");
        std::ifstream input(argv[3],std::ios::binary|std::ios::ate);
        if(!input) throw std::runtime_error("cannot open captured shadow ray file");
        const std::streamsize bytes=input.tellg();
        if(bytes<=0 || bytes%std::streamsize(sizeof(Ray))!=0) throw std::runtime_error("invalid captured shadow ray file size");
        input.seekg(0); std::vector<Ray> captured(size_t(bytes)/sizeof(Ray));
        input.read(reinterpret_cast<char*>(captured.data()),bytes);
        if(!input) throw std::runtime_error("failed reading captured shadow ray file");
        runVisibilityClass(s,bvh8,captured,"captured_shadow");
    } else if(argc>2 && std::strcmp(argv[2],"inverse")==0) {
        runInverseClass(s,bvh8,bvh8Inv,camera,"camera"); runInverseClass(s,bvh8,bvh8Inv,random,"random");
    } else if(argc>2 && std::strcmp(argv[2],"axis-traversal")==0) {
        runAxisTraversal(s,bvh8,camera,"camera");
        runAxisTraversal(s,bvh8,random,"random");
    } else if(argc>2 && std::strcmp(argv[2],"axis-replay")==0) { runAxisReplay(s); }
    else { runClass(s,bvh8,camera,"camera"); runClass(s,bvh8,random,"random"); }
} catch(const std::exception& e) { std::fprintf(stderr,"%s\n",e.what()); return 1; }
