#include <future>
#include <thread>
#include <cstdlib>
#include <chrono>
#include <cstdio>
#include "rt.hpp"
#include "bvh_primitives.hpp"

#include <stdexcept>
#include <utility>

namespace rt {
void Box::add(Vec p) {
    lo={std::min(lo.x,p.x),std::min(lo.y,p.y),std::min(lo.z,p.z)};
    hi={std::max(hi.x,p.x),std::max(hi.y,p.y),std::max(hi.z,p.z)};
}
void Box::add(const Box& b) { add(b.lo); add(b.hi); }
Box Primitive::bounds() const {
    Box b;
    if(shape==Shape::Sphere) {
        Vec r{radius,radius,radius}; b.add(p-r); b.add(p+r);
    } else {
        b.add(p); b.add(p+u); b.add(p+v);
        if(shape==Shape::Quad) b.add(p+u+v);
    }
    // Zero-thickness quads need a nonzero box in finite precision.
    Vec e{1e-8,1e-8,1e-8}; b.lo=b.lo-e; b.hi=b.hi+e;
    return b;
}
Vec Primitive::center() const {
    return shape==Shape::Sphere ? p : p+(u+v)*(shape==Shape::Triangle ? 1.0/3 : 0.5);
}

namespace {

// The factor two in the surface area cancels in the SAH comparison.
double area(const Box& box) {
    auto d=box.hi-box.lo;
    return d.x*d.y+d.y*d.z+d.z*d.x;
}

struct Geometry { Box box; Vec center; };
struct Bin {
    Box box;
    int count=0;
    void merge(const Bin& other) {
        if(other.count) { box.add(other.box); count+=other.count; }
    }
    double cost() const { return count ? count*area(box) : 0; }
};

struct Cut {
    double cost=INFINITY;
    int axis=-1, index=0;
    void offer(int a,int i,double value) {
        if(value<cost) { cost=value; axis=a; index=i; }
    }
};

class Builder {
    Scene& s;
    std::vector<Node>& output;
    unsigned lanes=1;
    Builder(Builder& parent,std::vector<Node>& nodes,BvhBuildStats& local,unsigned n)
        : s(parent.s),output(nodes),lanes(n),stats(local),options(parent.options),
          sorted(parent.sorted.size()),prefix(parent.prefix.size()) {
        stats.scratchBytes=sorted.capacity()*sizeof(int)+prefix.capacity()*sizeof(double);
    }
    BvhBuildStats& stats;
    const BvhBuildOptions& options;
    std::vector<Geometry> cache;
    std::vector<int> sorted;
    std::vector<double> prefix;
    // An axis is completely partitioned before descending to either child.
    // The occupancy mask below guards the bins left over from a previous axis.
    Bin occupied[32];

    Vec center(int id) const {
        return cache.empty() ? s.primitives[id].center() : cache[id].center;
    }
    Box bounds(int id) const {
        return cache.empty() ? s.primitives[id].bounds() : cache[id].box;
    }
    auto comparator(int axis) const {
        return [this,axis](int a,int b) {
            double x=center(a)[axis],y=center(b)[axis];
            return x==y ? a<b : x<y;
        };
    }

    template<int N,class Bucket>
    void sparse(int begin,int end,int axis,Bucket bin,Cut& cut) {
        unsigned mask=0;
        for(int i=begin;i<end;++i) {
            int id=s.order[i],j=bin(id,axis);
            unsigned bit=1u<<j;
            if(mask&bit) {
                occupied[j].box.add(bounds(id));
                ++occupied[j].count;
            } else {
                occupied[j]={bounds(id),1};
                mask|=bit;
            }
        }
        // The dense search visits boundaries from high to low. An empty
        // bin repeats the previous partition, which cannot win a strict tie.
        int active[N],n=0;
        while(mask) {
            int j=detail::highestLane(mask);
            active[n++]=j;
            mask^=1u<<j;
        }
        stats.binCandidates+=n-1;
        double before[N];
        Bin left,right;
        for(int j=n-1;j>0;--j) {
            left.merge(occupied[active[j]]);
            before[j-1]=left.cost();
        }
        for(int j=0;j+1<n;++j) {
            right.merge(occupied[active[j]]);
            cut.offer(axis,active[j],before[j]+right.cost());
        }
    }

    template<int N>
    Cut binned(int begin,int end,const Box& centers) {
        auto bin=[&](int id,int axis) {
            double t=(center(id)[axis]-centers.lo[axis])/(centers.hi[axis]-centers.lo[axis]);
            return int(std::clamp(t*N,0.,double(N-1)));
        };
        Cut cut;
        int first=0,last=3;
        if(options.longestAxis) {
            auto extent=centers.hi-centers.lo;
            first=extent.y>extent.x ? 1 : 0;
            if(extent.z>extent[first]) first=2;
            last=first+1;
        }
        for(int a=first;a<last;a++) {
            double span=centers.hi[a]-centers.lo[a];
            if(!(span>0 && std::isfinite(span))) continue;
            if(cache.empty()) stats.boundsEvaluations+=end-begin;
            if(options.sparseBins) {
                if(end-begin==2) {
                    // Every separating axis gives the same two singleton
                    // boxes. Preserve the ordering on the first valid axis.
                    int& x=s.order[begin];
                    int& y=s.order[begin+1];
                    double cost=area(bounds(x))+area(bounds(y));
                    ++stats.pairCuts;
                    ++stats.binCandidates;
                    if(!std::isfinite(cost)) return {};
                    if(center(x)[a]>center(y)[a]) std::swap(x,y);
                    return {cost,a,begin+1};
                }
                sparse<N>(begin,end,a,bin,cut);
                continue;
            }
            Bin bins[N],left[N],right;
            stats.binCandidates+=N-1;
            for(int i=begin;i<end;++i) {
                int id=s.order[i];
                auto& item=bins[bin(id,a)];
                item.box.add(bounds(id));
                ++item.count;
            }
            left[0]=bins[0];
            for(int i=1;i<N;i++) { left[i]=left[i-1]; left[i].merge(bins[i]); }
            for(int i=N-1;i>0;i--) {
                right.merge(bins[i]);
                if(left[i-1].count && right.count)
                    cut.offer(a,i,left[i-1].cost()+right.cost());
            }
        }
        if(cut.axis>=0) {
            int threshold=cut.index;
            cut.index=int(std::partition(s.order.begin()+begin,s.order.begin()+end,
                [&](int id){return bin(id,cut.axis)<threshold;})-s.order.begin());
        }
        return cut;
    }

    Cut split(int begin,int end,const Box& centers) {
        switch(s.sahBins) {
        case 4: return binned<4>(begin,end,centers);
        case 8: return binned<8>(begin,end,centers);
        case 16: return binned<16>(begin,end,centers);
        case 32: return binned<32>(begin,end,centers);
        default: throw std::runtime_error("invalid SAH bin count");
        }
    }

    // Sweep all nonempty boundaries on all three axes. Only the best ordering
    // is kept. Scratch is reused across the entire recursive build.
    Cut sweep(int begin,int end) {
        const int n=end-begin;
        Cut best;
        ++stats.sweepNodes;
        if(cache.empty()) stats.boundsEvaluations+=uint64_t(6)*(n-1);
        for(int a=0;a<3;++a) {
            std::copy_n(s.order.begin()+begin,n,sorted.begin());
            std::sort(sorted.begin(),sorted.begin()+n,comparator(a));
            Box left,right;
            for(int i=1;i<n;++i) {
                left.add(bounds(sorted[i-1]));
                prefix[i]=i*area(left);
            }
            for(int i=n-1;i>0;--i) {
                right.add(bounds(sorted[i]));
                best.offer(a,begin+i,prefix[i]+(n-i)*area(right));
            }
            // Total comparator (including primitive index) makes the order
            // for the next axis independent of the order passed to sort.
            if(best.axis==a) std::copy_n(sorted.begin(),n,s.order.begin()+begin);
        }
        return best;
    }

public:
    explicit Builder(Scene& scene,int count)
        : s(scene),output(scene.nodes),stats(s.bvhStats),options(s.bvhBuild) {
        if(options.leafSize<1 || options.leafSize>8 || options.sweepLimit<0 ||
           !std::isfinite(options.traversalCost) || options.traversalCost<0 ||
           (!s.sah && (options.sweepLimit || options.traversalCost>0 || options.longestAxis || options.sparseBins)) ||
           (options.streamPack && (options.packCost<0 || !s.compact)) ||
           !std::isfinite(options.packCost) || (options.packCost>=0 && !s.eight))
            throw std::invalid_argument("invalid BVH build parameters");
        stats={};
        if(std::getenv("RT_MAIN_PARALLEL") && !options.cacheGeometry)
            lanes=std::clamp(std::thread::hardware_concurrency(),1u,8u);
        if(options.sparseBins && options.leafSize==1 && count>0)
            s.nodes.reserve(s.nodes.size()+2*size_t(count)-1);
        if(options.cacheGeometry) {
            cache.reserve(s.primitives.size());
            for(const auto& p:s.primitives) cache.push_back({p.bounds(),p.center()});
            stats.boundsEvaluations=cache.size();
        }
        auto size=std::min(count,options.sweepLimit);
        sorted.resize(size);
        prefix.resize(size);
        stats.scratchBytes=cache.capacity()*sizeof(Geometry)+sorted.capacity()*sizeof(int)
                           +prefix.capacity()*sizeof(double);
    }

    int build(int begin,int end,int depth) {
        Node node; node.begin=begin; node.end=end;
        Box centers;
        const int count=end-begin;
        if(cache.empty()) stats.boundsEvaluations+=count;
        for(int i=begin;i<end;++i) {
            int id=s.order[i];
            node.box.add(bounds(id));
            centers.add(center(id));
        }
        int index=int(output.size());
        output.push_back(node);
        auto leaf=[&] {
            ++stats.leaves;
            stats.maxLeaf=std::max(stats.maxLeaf,count);
            return index;
        };
        if(count==1 || (count<=options.leafSize && (options.traversalCost==0 || depth>=24)))
            return leaf();
        // After 24 SAH levels median splits bound total depth below 56 for int sizes.
        Cut cut;
        if(s.sah && depth<24)
            cut=count<=options.sweepLimit ? sweep(begin,end) : split(begin,end,centers);
        if(count<=options.leafSize) {
            // A split pays for another traversal. This is an expected work
            // model, not a statement about intersection correctness or time.
            if(cut.axis<0 || !(cut.cost < (count-options.traversalCost)*area(node.box))) return leaf();
        }
        int mid=cut.index;
        if(mid<=begin || mid>=end) {
            Vec extent=centers.hi-centers.lo;
            int axis=extent.y>extent.x ? 1 : 0;
            if(extent.z>extent[axis]) axis=2;
            mid=begin+count/2;
            std::nth_element(s.order.begin()+begin,s.order.begin()+mid,s.order.begin()+end,comparator(axis));
        }
        int left,right;
        if(lanes>1 && count>=32768) {
            // Order spans are disjoint. Keep right-hand nodes and scratch private
            // until the serial preorder offset becomes known.
            std::vector<Node> branch;
            BvhBuildStats local{};
            unsigned budget=lanes;
            Builder child(*this,branch,local,budget/2);
            auto job=std::async(std::launch::async,[&]{child.build(mid,end,depth+1);});
            lanes-=budget/2;
            left=build(begin,mid,depth+1);
            job.get();
            lanes=budget;
            right=int(output.size());
            for(auto& n:branch) if(n.left>=0) {n.left+=right;n.right+=right;}
            output.insert(output.end(),branch.begin(),branch.end());
            stats.boundsEvaluations+=local.boundsEvaluations;
            stats.binCandidates+=local.binCandidates;
            stats.pairCuts+=local.pairCuts;
            stats.sweepNodes+=local.sweepNodes;
            stats.leaves+=local.leaves;
            stats.maxLeaf=std::max(stats.maxLeaf,local.maxLeaf);
            stats.scratchBytes+=local.scratchBytes+branch.capacity()*sizeof(Node);
        } else {
            left=build(begin,mid,depth+1);
            right=build(mid,end,depth+1);
        }
        output[index].left=left;
        output[index].right=right;
        return index;
    }
};
} // namespace

int Scene::buildNode(int begin,int end,int depth) {
    auto start=std::chrono::steady_clock::now();
    int root=Builder(*this,end-begin).build(begin,end,depth);
    if(std::getenv("RT_MAIN_TIMING")) std::fprintf(stderr,"binary_ms=%.4f nodes_main=%zu scratch_sum=%llu parallel_main=%d\n",
        std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count(),
        nodes.size(),(unsigned long long)bvhStats.scratchBytes,int(std::getenv("RT_MAIN_PARALLEL") && !bvhBuild.cacheGeometry && end-begin>=32768));
    return root;
}
} // namespace rt
