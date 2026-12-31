#ifdef _MSC_VER
#include <intrin.h>
#endif
#include "rt.hpp"
#include "shadow_eight.hpp"
#include "bvh_bounds.hpp"
#include "bvh_interval.hpp"
#ifdef RT_REPLAY
#include "replay.hpp"
#endif
#include "bvh_primitives.hpp"
#if defined(__SSE2__) || defined(_M_X64)
#include <emmintrin.h>
#define RT_SSE2 1
#endif
#include <type_traits>

namespace rt {
using detail::highestLane;
using detail::faceDistance;
using detail::sphereDistance;

bool Box::hit(const Ray& r,double limit) const {
    double entry;
    return detail::boxEntry(*this,r,limit,entry);
}

bool Primitive::intersect(const Ray& r,double& t,Vec& n) const {
    if(shape!=Shape::Sphere) return faceDistance(*this,r,t,nullptr,&n);
    if(!sphereDistance(*this,r,t)) return false;
    n=(r.o+r.d*t-p)/radius;
    return true;
}

bool Primitive::intersectFace(const Ray& r,double& t,Vec& n,const FaceData* data) const {
    return faceDistance(*this,r,t,data,&n);
}

template<class T> static unsigned scalar8(const T& n,const Ray& r,double limit,double* entry) {
    unsigned mask=0;
    for(int j=0;j<n.count;j++) {
        double nearT=r.lo,farT=std::min(limit,r.hi);
        for(int a=0;a<3;a++) {
            double lo=*boundLo(n,a,j),hi=*boundHi(n,a,j);
            if(r.d[a]==0) {
                if(r.o[a]<lo || r.o[a]>hi) { farT=-INFINITY; break; }
            } else {
                double x=(lo-r.o[a])/r.d[a],y=(hi-r.o[a])/r.d[a];
                if(x>y) std::swap(x,y);
                nearT=std::max(nearT,x);
                farT=std::min(farT,std::nextafter(y,INFINITY));
                if(nearT>farT) break;
            }
        }
        if(nearT<=farT) {
            entry[j]=nearT;
            mask|=1u<<j;
        }
    }
    return mask;
}

bool Scene::hasSimd() {
#ifdef RT_SSE2
    return true;
#else
    return false;
#endif
}

// Two boxes per SSE2 vector. At a slab boundary recheck the exact scalar
// nextafter rule. Since nextafter is monotone, a one-ULP gap is sufficient.
static int pairMask(const Box& x,const Box& y,const Ray& ray,double limit) {
#ifdef RT_SSE2
    if(ray.d.x!=0 && ray.d.y!=0 && ray.d.z!=0) {
        __m128d lo=_mm_set1_pd(ray.lo),hi=_mm_set1_pd(std::min(ray.hi,limit));
        for(int i=0;i<3;i++) {
            __m128d o=_mm_set1_pd(ray.o[i]),d=_mm_set1_pd(ray.d[i]);
            __m128d a=_mm_div_pd(_mm_sub_pd(_mm_set_pd(y.lo[i],x.lo[i]),o),d);
            __m128d b=_mm_div_pd(_mm_sub_pd(_mm_set_pd(y.hi[i],x.hi[i]),o),d);
            lo=_mm_max_pd(lo,_mm_min_pd(a,b));
            hi=_mm_min_pd(hi,_mm_max_pd(a,b));
        }
        int mask=_mm_movemask_pd(_mm_cmple_pd(lo,hi));
        // An outward expansion can only rescue a miss at the next double.
        // Widen positive finite far endpoints by one representable step.
        __m128d upper=_mm_castsi128_pd(_mm_add_epi64(_mm_castpd_si128(_mm_max_pd(hi,_mm_setzero_pd())),_mm_set1_epi64x(1)));
        if(ray.lo>0 && !_mm_movemask_pd(_mm_and_pd(_mm_cmpgt_pd(lo,hi),_mm_cmple_pd(lo,upper))))
            return mask;
    }
#endif
    return int(x.hit(ray,limit)) | (int(y.hit(ray,limit))<<1);
}
// Test each box once with the current upper bound. A closer primitive can
// later invalidate a pending subtree, but a tie at the endpoint is legal.
template<class Nodes,class Test>
static bool walkBinary(const Scene& s,const Nodes& tree,const Ray& ray,Hit& h,
                       Stats& stats,bool any,Test&& test) {
    struct Work { int id; double t; };
    Work stack[64];
    int size=0;
    auto bounds=[&](int id)->decltype(auto) {
        if constexpr(std::is_same_v<typename Nodes::value_type,Node>) return (tree[id].box);
        else return s.decode(tree[id]);
    };
    Vec inv{};
    const bool useInv=s.reciprocal && detail::rayInverse(ray,inv) && detail::bounded(bounds(0));
    auto visit=[&](int id,Work& work) {
        ++stats.boxTests;
        work.id=id;
        const auto& box=bounds(id);
        return useInv ? detail::reciprocalEntry(box,ray,inv,h.t,work.t)
                      : detail::boxEntry(box,ray,h.t,work.t);
    };
    if(!visit(0,stack[0])) return false;
    ++size;
    while(size) {
        Work current=stack[--size];
        if(current.t>h.t) { ++stats.prunedEntries; continue; }
        const auto& node=tree[current.id];
        if(node.left<0) {
            for(int j=node.begin;j<node.end;++j)
                if(test(s.order[j]) && any) return true;
        } else {
            Work a,b;
            bool left=visit(node.left,a),right=visit(node.right,b);
            if(left && right) {
                if(b.t<a.t) std::swap(a,b);
                stack[size++]=b;
                stack[size++]=a;
            } else if(left) stack[size++]=a;
            else if(right) stack[size++]=b;
        }
    }
    return false;
}
bool Scene::intersect(const Ray& ray,Hit& h,Stats& stats,bool brute,bool any,HitAttributes attributes) const {
#ifdef RT_WITH_EMBREE
    if(!brute && embree && opacityPixels.empty()) return intersectEmbree(ray,h,stats,any);
#endif
#ifdef RT_REPLAY
    if(pass==SkipQuery) {
        h.t=ray.hi; h.primitive=-1;
        return queries.read(h);
    }
#endif
    // Alpha tests need the complete hit payload before a candidate can win.
    // Dispatch once per ray so that the full path keeps a branch-free payload.
    bool result=attributes==HitAttributes::Path && opacityPixels.empty()
        ? intersectGeometry<true>(ray,h,stats,brute,any)
        : intersectGeometry<false>(ray,h,stats,brute,any);
#ifdef RT_REPLAY
    if(pass==Capture) return queries.record(result,h);
#endif
    return result;
}

bool Scene::linkedOccluded(const Ray& ray,int light,Stats& stats,bool brute) const {
    Hit hit;
    return opacityPixels.empty() ? intersectGeometry<true,true>(ray,hit,stats,brute,true,light)
                                 : intersectGeometry<false,true>(ray,hit,stats,brute,true,light);
}

void Scene::resolvePathHit(const Ray& ray,Hit& h,Stats& stats,bool brute) const {
    const auto& p=primitives[h.primitive];
    h.p=ray.o+ray.d*h.t;
    Vec n;
    if(p.shape==Shape::Sphere) n=(h.p-p.p)/p.radius;
    else if(!brute && !faceIndex.empty() && faceIndex[h.primitive]>=0) n=faceData[faceIndex[h.primitive]].normal;
    else {
        auto cr=cross(p.u,p.v);
        n=cr/std::sqrt(dot(cr,cr));
    }
    h.n=p.shadingNormalAt(h.p,n);
    ++stats.resolvedHits;
    bool needUV=!albedoPixels.empty() || !normalPixels.empty() || !materialAlbedoMaps.empty();
    if(materialUV && p.material>=0 && size_t(p.material)<materials.size()) {
        const auto& m=materials[p.material];
        needUV=!albedoPixels.empty() || !normalPixels.empty() || m.albedoMap>=0 ||
               m.detail!=0 || m.finish==Finish::Fabric;
    }
    if(needUV) {
        h.uv=p.texcoordAt(h.p,n);
        ++stats.resolvedUVs;
    }
}

template<bool defer,bool linked>
bool Scene::intersectGeometry(const Ray& ray,Hit& h,Stats& stats,bool brute,bool any,int light) const {
    h.t=ray.hi; h.primitive=-1;
    auto faceCache=[&](int i) -> const FaceData* {
        int face=brute || faceIndex.empty() ? -1 : faceIndex[i];
        return face>=0 ? &faceData[face] : nullptr;
    };
    auto finish=[&]() {
        if(h.primitive<0) return false;
        if(defer && !any) {
            resolvePathHit(ray,h,stats,brute);
        }
        return true;
    };
    auto test=[&](int i) {
        if constexpr(linked) if(!linkedShadow(light,i)) return false;
        stats.tested(i);
        ++stats.primitiveTests;
#ifdef RT_REPLAY
        if(pass==SkipShape) return shapes.read(h);
#endif
        const auto& p=primitives[i];
        Vec n;
        double t=h.t;
        detail::FaceCoordinates coords;
        bool found=p.shape==Shape::Sphere ? sphereDistance(p,ray,t)
                   : faceDistance(p,ray,t,faceCache(i),defer ? nullptr : &n,
                                  defer ? nullptr : &coords,guardFaces && !brute ? &stats : nullptr);
        if(found) {
            if(defer) {
                ++stats.deferredHits;
                h.primitive=i;
                h.t=t;
            } else {
                Vec point=ray.o+ray.d*t;
                if(p.shape==Shape::Sphere) n=(point-p.p)/p.radius;
                // Use the same barycentric weights as the face test. UVs
                // and smooth normals must not solve the system again.
                auto uv=p.shape==Shape::Sphere ? p.texcoordAt(point,n) : coords.uv(p);
                if(!opacityPixels.empty() && p.shape!=Shape::Sphere) {
                    const auto& m=materials[p.material];
                    if(sampleOpacity(uv[0]*m.uvScale[0]+m.uvOffset[0],uv[1]*m.uvScale[1]+m.uvOffset[1])<opacityThreshold)
                        found=false;
                }
                if(found) {
                    h.t=t; h.n=p.shape==Shape::Sphere ? n : coords.shadingNormal(p,n);
                    h.p=point; h.primitive=i; h.uv=uv;
                }
            }
        }
#ifdef RT_REPLAY
        if(pass==Capture) return shapes.record(found,h);
#endif
        return found;
    };
#ifndef RT_REPLAY
    if(any && !brute && !shadowAux.empty() && shadowAux[0]>=48) {
        auto decode=[&](unsigned idx) {
            float v;
            std::memcpy(&v,&shadowAux[idx],4);
            return double(v);
        };
        auto traverse=[&](unsigned node) {
            unsigned frame=shadowAux[0]==49 ? shadowAux[1009+node] : 0;
            Ray local{shadowFrame(ray.o,frame),shadowFrame(ray.d,frame),ray.lo,ray.hi};
            unsigned mask=0;
            for(unsigned c=0;c<8;++c) {
                unsigned b=1+node*48+c;
                Box box{{decode(b),decode(b+8),decode(b+16)},
                        {decode(b+24),decode(b+32),decode(b+40)}};
                ++stats.boxTests;
                if(box.hit(local,h.t)) mask|=1u<<c;
            }
            return mask;
        };
        unsigned groups=traverse(0);
        if(shadowScan) {
            auto pop=[](unsigned& mask) {
#ifdef _MSC_VER
                unsigned long bit;
                _BitScanForward(&bit,mask);
#else
                unsigned bit=__builtin_ctz(mask);
#endif
                mask&=mask-1;
                return unsigned(bit);
            };
            while(groups) {
                unsigned n=pop(groups), leaves=traverse(n+1);
                const auto* ids=shadowAux.data()+shadowAux.size()-64+n*8;
                while(leaves) {
                    unsigned id=ids[pop(leaves)];
                    if(shadowScan==2 && leaves) {
                        unsigned mask=leaves,next=ids[pop(mask)];
                        if(next<primitives.size()) {
#if defined(RT_SSE2)
                            _mm_prefetch(reinterpret_cast<const char*>(&primitives[next]),_MM_HINT_T0);
#elif defined(__GNUC__)
                            __builtin_prefetch(&primitives[next]);
#endif
                        }
                    }
                    if(id<primitives.size() && test(id)) return true;
                }
            }
        } else for(unsigned n=0;n<8;++n) if(groups&(1u<<n)) {
            unsigned leaves=traverse(n+1);
            for(unsigned c=0;c<8;++c) if(leaves&(1u<<c)) {
                unsigned id=shadowAux[shadowAux.size()-64+n*8+c];
                if(id<primitives.size() && test(id)) return true;
            }
        }
    }
#endif
    if(brute) {
        for(int i=0;i<int(primitives.size());++i) if(test(i) && any) return true;
    } else if(binaryNear && (!nodes.empty() || !quantizedNodes.empty())) {
        if(quantizedNodes.empty() ? walkBinary(*this,nodes,ray,h,stats,any,test) :
                                    walkBinary(*this,quantizedNodes,ray,h,stats,any,test))
            return true;
    } else if(!quantizedNodes.empty()) {
        std::array<int,64> stack{}; int count=0; stack[count++]=0;
        while(count) {
            const auto& node=quantizedNodes[stack[--count]]; ++stats.boxTests;
            if(!decode(node).hit(ray,h.t)) continue;
            if(node.left<0) {
                for(int i=node.begin;i<node.end;++i) if(test(order[i]) && any) return true;
            } else { stack[count++]=node.right; stack[count++]=node.left; }
        }
    } else if(!packed.empty() || !compactNodes.empty() || !gridNodes.empty() || !tiledNodes.empty()) {
        auto traverse=[&](const auto& tree) {
            // Fixed packing needs at most ceil(56/3)*7+1 entries.
            // Area packing checks its own worst-case occupancy at build time.
            struct Work { int id; double t; };
            Work todo[stack8Capacity];
            int size=1;
            todo[0]={0,ray.lo};
            const bool vectorize=avx && ray.d.x!=0 && ray.d.y!=0 && ray.d.z!=0;
            IntervalRay8 interval{};
            bool useInterval=false;
            if constexpr(std::is_same_v<std::decay_t<decltype(tree[0])>,Small8>) {
                if(interval8) {
                    useInterval=intervalBounds && vectorize && interval.prepare(ray);
                    if(!useInterval) ++stats.intervalFallback;
                }
            }
            Vec inv{};
            bool useInv=false;
            if constexpr(!std::is_same_v<std::decay_t<decltype(tree[0])>,Node8>) {
                useInv=!useInterval && reciprocal && vectorize && detail::rayInverse(ray,inv);
            }
            if constexpr(std::is_same_v<std::decay_t<decltype(tree[0])>,Small8>) {
                if(!linked && single8 && defer && adaptive && bvhStats.maxLeaf==1 && (useInterval || useInv)) {
                    walkSingle8(*this,ray,h,stats,any,inv,useInterval ? &interval : nullptr);
                    return finish();
                }
            }
            while(size) {
                auto w=todo[--size];
                if((nearFirst || adaptive || nearestOnly) && w.t>h.t) {
                    ++stats.prunedEntries;
                    continue;
                }
                if(w.id<0) {
                    int ref=~w.id;
                    int first=leafBegin(ref);
                    int stop=leafEnd(ref,first);
#ifdef RT_WITH_EMBREE
                    if(stats.leafVisits) stats.leafVisits->push_back(first);
#endif
                    if(!linked && !packetByFirst.empty() && packetByFirst[first]>=0) {
                        int count=stop-first;
                        double distances[4];
                        ++stats.spherePackets;
                        stats.sphereLanes+=count;
                        unsigned fallback=0;
                        unsigned hits=sphereMask(sphereBlocks[packetByFirst[first]],ray,h.t,
                                                 sphereMode==1 || sphereMode==4,sphereGuardThreshold,distances,
                                                 sphereMode==3 || sphereMode==4 ? &fallback : nullptr)&((1u<<count)-1);
                        fallback&=(1u<<count)-1;
                        if(sphereMode>=2) stats.primitiveTests+=count;
                        for(int j=0;j<count && hits;j++,hits>>=1) if(hits&1) {
                            ++stats.sphereCandidates;
                            int id=order[first+j];
                            if(sphereMode==1 || sphereMode==4 || (fallback&(1u<<j))) {
                                if(fallback&(1u<<j)) ++stats.sphereFallbacks;
                                if(test(id) && any) return true;
                            } else if(distances[j]<=h.t) {
                                const auto& pr=primitives[id];
                                h.primitive=id; h.t=distances[j];
                                if(defer) ++stats.deferredHits;
                                else {
                                    h.p=ray.o+ray.d*h.t;
                                    h.n=(h.p-pr.p)/pr.radius;
                                    h.uv=pr.texcoordAt(h.p,h.n);
                                }
                                if(any) return true;
                            }
                        }
                    } else for(int j=first;j<stop;j++) if(test(order[j]) && any) return true;
                    continue;
                }
                const auto& n=tree[w.id];
                stats.boxTests+=n.count;
                ++stats.packedVisits;
                stats.packedGroups+=1+(!useInterval && n.count>4);
                double entry[8];
                unsigned mask;
                if constexpr(!std::is_same_v<std::decay_t<decltype(tree[0])>,Node8>) {
                    if constexpr(std::is_same_v<std::decay_t<decltype(n)>,Small8>) {
                        if(useInterval) {
                            mask=intervalMask8(n,interval,h.t,entry);
                            ++stats.intervalMasks;
                        } else if(useInv) mask=mask8Inv(n,ray,inv,h.t,entry);
                        else mask=vectorize ? mask8Avx(n,ray,h.t,entry) : scalar8(n,ray,h.t,entry);
                    } else if(useInv) mask=mask8Inv(n,ray,inv,h.t,entry);
                    else mask=vectorize ? mask8Avx(n,ray,h.t,entry) : scalar8(n,ray,h.t,entry);
                } else mask=vectorize ? mask8Avx(n,ray,h.t,entry) : scalar8(n,ray,h.t,entry);
                // Any-hit rays need a blocker, not the closest primitive.
                bool sortNear=nearFirst || (adaptive && !any && (mask & (mask-1)));
                int start=size;
                auto push=[&](int j) {
                    int pos=size++;
                    if(sortNear) while(pos>start && todo[pos-1].t<entry[j]) {
                        todo[pos]=todo[pos-1]; --pos;
                    }
                    todo[pos]={n.child[j],entry[j]};
                };
                // High to low preserves stack order, including equal entries.
                if(maskChildren) {
                    while(mask) {
                        int j=highestLane(mask);
                        mask^=1u<<j;
                        push(j);
                    }
                } else {
                    for(int j=n.count-1;j>=0;--j) if(mask&(1u<<j)) push(j);
                }
                if(nearestOnly && !any && size>start+1) {
                    int nearest=start;
                    for(int k=start+1;k<size;k++) if(todo[k].t<todo[nearest].t) nearest=k;
                    std::swap(todo[nearest],todo[size-1]);
                }
            }
            return finish();
        };
        if(tileBvh && !tiledNodes.empty()) return traverse(tiledNodes);
        if(!gridNodes.empty()) return traverse(GridView{gridNodes});
        return compactNodes.empty() ? traverse(packed) : traverse(compactNodes);
    } else if(wide && !nodes.empty()) {
        // Collapse two levels on traversal. No separate packed tree.
        int stack[128],size=0;
        ++stats.boxTests;
        if(nodes[0].box.hit(ray,h.t)) stack[size++]=0;
        while(size) {
            const auto& n=nodes[stack[--size]];
            if(n.left<0) {
                for(int j=n.begin;j<n.end;j++) if(test(order[j]) && any) return true;
                continue;
            }
            int ids[4],num=0;
            for(int id:{n.left,n.right}) {
                const auto& child=nodes[id];
                if(child.left<0) ids[num++]=id;
                else { ids[num++]=child.left; ids[num++]=child.right; }
            }
            stats.boxTests+=num;
            int mask=0,i=0;
            if(simd) for(;i+1<num;i+=2)
                mask|=pairMask(nodes[ids[i]].box,nodes[ids[i+1]].box,ray,h.t)<<i;
            for(;i<num;i++) if(nodes[ids[i]].box.hit(ray,h.t)) mask|=1<<i;
            for(int j=num-1;j>=0;j--) if(mask&(1<<j)) stack[size++]=ids[j];
        }
    } else if(!nodes.empty()) {
        std::array<int,64> stack{}; int count=0; stack[count++]=0;
        while(count) {
            const Node& node=nodes[stack[--count]]; ++stats.boxTests;
            if(!node.box.hit(ray,h.t)) continue;
            if(node.left<0) {
                for(int i=node.begin;i<node.end;++i) if(test(order[i]) && any) return true;
            } else {
                stack[count++]=node.right; stack[count++]=node.left;
            }
        }
    }
    return finish();
}
} // namespace rt
