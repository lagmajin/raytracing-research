#include "bvh_refit.hpp"
#include <iostream>
#include <random>
#include <stdexcept>

using namespace rt;

static void check(bool ok,const char* msg) { if(!ok) throw std::runtime_error(msg); }
static bool same(Vec a,Vec b) { return a.x==b.x && a.y==b.y && a.z==b.z; }

static Scene make(int leaf,bool mixed,bool stream) {
    Scene s;
    s.materials={{Kind::Diffuse,{.3,.4,.6}},{Kind::Light,{3,4,5}}};
    s.sah=s.eight=s.compact=s.cacheFaces=s.interval8=s.avx=s.cacheLightGeometry=true;
    s.bvhBuild.leafSize=leaf;
    s.bvhBuild.sparseBins=true;
    s.bvhBuild.streamPack=stream;
    s.bvhBuild.packCost=stream ? 0 : -1;
    s.single8=leaf==1;
    s.sphereMode=leaf==4 ? 1 : 0;
    for(int i=0;i<289;++i) {
        Primitive p{};
        p.p={double(i%17)-8,(i%3)*.13,double(i/17)-8};
        p.shape=Shape::Sphere; p.radius=.29;
        if(mixed && i%5==0) {
            p.shape=i%10==0 ? Shape::Triangle : Shape::Quad;
            p.u={.5,0,0}; p.v={0,.05,.48};
        }
        s.primitives.push_back(p);
    }
    for(int j=0;j<2;++j) {
        Primitive p{};
        p.p={j*2.-1,4,0}; p.shape=Shape::Quad; p.u={1,0,0}; p.v={0,0,1}; p.material=1;
        s.lights.push_back(int(s.primitives.size()));
        s.primitives.push_back(p);
    }
    s.build(); s.buildLightTree();
    return s;
}

// Independently union original FP64 primitive bounds on the current topology.
static Box verify(const Scene& s,int i) {
    const auto& n=s.compactNodes[i];
    Box result;
    for(int j=0;j<n.count;++j) {
        Box b;
        int c=n.child[j];
        if(c>=0) b=verify(s,c);
        else {
            int start=s.leafBegin(~c),end=s.leafEnd(~c,start);
            for(int k=start;k<end;++k) b.add(s.primitives[s.order[k]].bounds());
            int packet=s.packetByFirst.empty() ? -1 : s.packetByFirst[start];
            if(packet>=0) for(int k=start;k<end;++k) {
                auto& x=s.sphereBlocks[packet];
                check(same({x.x[k-start],x.y[k-start],x.z[k-start]},s.primitives[s.order[k]].p),"stale sphere block");
            }
        }
        for(int a=0;a<3;++a) {
            float lo=n.lo[a][j],hi=n.hi[a][j];
            check(lo<=b.lo[a] && hi>=b.hi[a],"refit lost containment");
            check(std::nextafter(lo,INFINITY)>b.lo[a] && std::nextafter(hi,-INFINITY)<b.hi[a],
                  "refit added repeated padding");
        }
        result.add(b);
    }
    return result;
}

static void checkRays(const Scene& s,const Scene& rebuilt,std::mt19937& rng) {
    Stats stats;
    std::uniform_real_distribution<double> v(-9,9);
    for(int i=0;i<96;++i) {
        Vec o{v(rng),3.1,v(rng)},target{v(rng),.05,v(rng)};
        if(i%4==0) target.x=o.x;
        Ray ray{o,unit(target-o),1e-6,i%3 ? 1e6 : length(target)*.97};
        Hit a,b,c;
        bool hit=s.intersect(ray,a,stats);
        check(hit==s.intersect(ray,b,stats,true) && hit==rebuilt.intersect(ray,c,stats),"hit mismatch");
        check(!hit || (a.primitive==b.primitive && a.primitive==c.primitive && a.t==b.t && a.t==c.t),
              "closest primitive or distance mismatch");
        Hit shadow;
        check(s.intersect(ray,shadow,stats,false,true,HitAttributes::Path)==hit,"visibility mismatch");
    }
}

static void scenario(int leaf,bool mixed,bool stream) {
    auto s=make(leaf,mixed,stream),full=s,rebuilt=s;
    BvhMotion a(s,MotionPolicy::Sparse),b(full,MotionPolicy::Full),c(rebuilt,MotionPolicy::Rebuild);
    std::mt19937 rng(1971+leaf);
    std::uniform_real_distribution<double> v(-.25,.25);
    size_t packets=0;
    for(int step=0;step<26;++step) {
        std::vector<Placement> moves;
        for(uint32_t j=0;j<s.primitives.size();++j)
            if(step%4==0 || (j+step)%19==0 || j==289)
                moves.push_back({j,s.primitives[j].p+Vec{v(rng),v(rng),v(rng)}});
        auto x=a.apply(moves),y=b.apply(moves),z=c.apply(moves);
        check(z.rebuilt && x.changed==moves.size() && y.changed==x.changed,"change count");
        check(x.visited<=y.visited && x.leafBounds<=y.leafBounds && y.primitiveBounds==s.primitives.size(),"refit work");
        check(x.rewritten==y.rewritten,"changed lane count");
        packets+=x.packets;
        verify(s,0); verify(full,0);
        check(same(s.lightInfo[0].center,s.primitives[289].center()) &&
              same(s.lightTree[0].center,rebuilt.lightTree[0].center),"light update");
        checkRays(s,rebuilt,rng);
        check(a.apply(moves).visited==0 && !c.apply(moves).rebuilt && !b.apply({}).changed,"hold frame");
    }
    if(leaf==4 && !mixed && s.avx) check(packets>0,"missing sphere packet updates");
    check(!a.apply({{3,{2e10,0,0}}}).rebuilt && !s.intervalBounds,"interval fallback");
    a.apply({{3,{.25,0,.25}}});
    check(s.intervalBounds,"interval fallback not released");
    verify(s,0);
    // A motion smaller than one ULP still updates geometry, and stops at the leaf.
    a.apply({{1,{3.123456,2.123456,1.123456}}});
    auto tiny=a.apply({{1,{3.123456+1e-12,2.123456,1.123456}}});
    check(tiny.changed==1 && tiny.visited==1 && !tiny.rewritten,"sub-ulp movement");
    verify(s,0);
}

static void guard() {
    auto s=make(4,false,false);
    BvhMotion m(s,MotionPolicy::Adaptive);
    Vec old=s.primitives[0].p;
    for(auto bad:std::vector<Placement>{{0,{}},{9999,{}},{1,{NAN,0,0}},{2,{0,INFINITY,0}},{3,{0,0,1e40}}}) {
        bool rejected=false;
        try { m.apply({{0,{}},bad}); } catch(const std::runtime_error&) { rejected=true; }
        check(rejected && same(s.primitives[0].p,old),"invalid edit mutated geometry");
    }
    std::vector<Placement> all;
    for(uint32_t i=0;i<s.primitives.size();++i) all.push_back({i,s.primitives[i].p+Vec{0,.02,0}});
    auto dense=m.apply(all);
    check(dense.fullPass && !dense.rebuilt && dense.visited==s.compactNodes.size(),"dense update used edge queues");
    verify(s,0);
    auto x=m.apply({{0,{10000,3,-4}}});
    check(x.rebuilt && x.areaRatio>1.25,"auto did not rebuild");
    check(!m.apply({{0,{10000,3,-4}}}).rebuilt,"unexpected rebuild");
    m.apply({{20,{.1,.2,.3}}}); verify(s,0);
    s.build();
    bool rejected=false;
    try { m.apply({}); } catch(const std::runtime_error&) { rejected=true; }
    check(rejected,"stale index after external build");
    auto small=make(1,false,true);
    small.primitives.resize(1); small.lights.clear(); small.build();
    BvhMotion single(small,MotionPolicy::Sparse);
    check(single.apply({{0,{.1,.2,.3}}}).visited==1,"single node");
    verify(small,0);
}

int main() {
    try {
        for(int k:{1,4,8}) for(bool mixed:{false,true}) for(bool stream:{false,true}) scenario(k,mixed,stream);
        guard();
        std::cout<<"12 topologies, 312 updates, 29952 ray comparisons\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
