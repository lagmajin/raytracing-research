#include "rt.hpp"
#include "../src/bvh_primitives.hpp"

#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>

using namespace rt;
namespace {
void check(bool ok,const char* reason) {
    if(!ok) throw std::runtime_error(reason);
}
bool equal(Vec a,Vec b) { return a.x==b.x && a.y==b.y && a.z==b.z; }

double area(const Box& b) {
    auto d=b.hi-b.lo;
    return d.x*d.y+d.y*d.z+d.z*d.x;
}

// Independent exhaustive split search for small subtrees, including ties.
void checkSweep(const Scene& s,const Node& n) {
    if(n.left<0) return;
    double best=INFINITY;
    std::vector<int> ids(s.order.begin()+n.begin,s.order.begin()+n.end);
    for(int a=0;a<3;++a) {
        std::sort(ids.begin(),ids.end(),[&](int i,int j) {
            auto x=s.primitives[i].center()[a],y=s.primitives[j].center()[a];
            return x<y || (x==y && i<j);
        });
        for(size_t split=1;split<ids.size();++split) {
            Box left,right;
            for(size_t j=0;j<ids.size();++j) (j<split ? left : right).add(s.primitives[ids[j]].bounds());
            best=std::min(best,area(left)*split+area(right)*(ids.size()-split));
        }
    }
    auto cost=[](const Node& child) { return area(child.box)*(child.end-child.begin); };
    check(cost(s.nodes[n.left])+cost(s.nodes[n.right])==best,"incorrect exhaustive split");
}

void builders() {
    Scene s;
    s.sah=true;
    s.bvhBuild.leafSize=1;
    for(int i=0;i<33;++i) s.primitives.push_back({Shape::Sphere,0,
        {double(i%5),double(i%7),double(i%3)},{},{},.25+.125*(i%2)});
    for(int limit:{0,8,64}) for(bool longest:{false,true}) {
        s.bvhBuild.longestAxis=longest;
        s.bvhBuild.sweepLimit=limit;
        s.bvhBuild.cacheGeometry=false;
        s.build();
        auto order=s.order;
        auto nodes=s.nodes;
        check(s.bvhStats.boundsEvaluations>s.primitives.size(),"missing repeated bounds");
        s.bvhBuild.cacheGeometry=true;
        s.build();
        check(s.bvhStats.boundsEvaluations==s.primitives.size(),"expected one bounds evaluation");
        check(s.nodes.size()==nodes.size() && s.order==order,"cache changes ordering");
        for(size_t i=0;i<nodes.size();++i) {
            const auto& a=s.nodes[i]; const auto& b=nodes[i];
            check(equal(a.box.lo,b.box.lo) && equal(a.box.hi,b.box.hi) &&
                  a.left==b.left && a.right==b.right && a.begin==b.begin && a.end==b.end,
                  "cache changes hierarchy");
            if(a.end-a.begin<=limit) checkSweep(s,a);
        }
        check((s.bvhStats.sweepNodes>0)==(limit>0),"sweep limit");
    }
    for(int size:{0,9}) {
        s.bvhBuild.leafSize=size;
        bool threw=false;
        try { s.build(); } catch(const std::invalid_argument&) { threw=true; }
        check(threw,"invalid leaf size");
    }
    s.bvhBuild={};
    s.eight=s.compact=true;
    s.bvhBuild.packCost=0;
    s.primitives.resize(1);
    s.build();
    check(s.bvhStats.packStack==1 && s.compactNodes[0].count==1,"single root");
    s.primitives.clear(); s.build();
    Hit h; Stats stats;
    check(!s.intersect({{},{0,0,1}},h,stats) && !s.bvhStats.leaves && s.compactNodes.empty(),
          "empty rebuild");
}

void faceGuard() {
    using detail::FaceClass;
    using detail::classifyFace;
    check(classifyFace(-1.e-220,.2,1.e100,false)==FaceClass::Divide,"rounded zero sign");
    check(classifyFace(.5,.5,1,true)==FaceClass::Divide,"closed edge needs exact order");
    check(classifyFace(.2,.4,1,true)==FaceClass::Inside,"interior not recognized");
    check(classifyFace(.7,.7,1,true)==FaceClass::Outside,"exterior not recognized");
    check(classifyFace(1.,1.,0.,true)==FaceClass::Divide,"degenerate face");
    check(classifyFace(1.,1.,-1.,true)==FaceClass::Divide,"negative determinant");
    std::mt19937_64 gen(304);
    std::uniform_real_distribution<double> u(-.1,1.1);
    int fallback=0,inside=0,outside=0;
    for(int j=0;j<250000;++j) {
        double det=std::ldexp(1.+.5*u(gen),int(gen()%663)-331);
        double a=u(gen)*det,b=u(gen)*det;
        bool tri=(j&1)!=0;
        if(j%3==0) b=std::nextafter(tri ? det-a : det,(gen()%2 ? 0. : INFINITY));
        if(j%17==0) a=-std::numeric_limits<double>::denorm_min();
        double x=a/det,y=b/det;
        bool ref=!(x<0 || x>1 || y<0 || y>1 || (tri && x+y>1));
        auto outcome=classifyFace(a,b,det,tri);
        if(outcome==FaceClass::Divide) ++fallback;
        else if(outcome==FaceClass::Inside) { ++inside; check(ref,"guard accepted a miss"); }
        else { ++outside; check(!ref,"guard rejected a hit"); }
    }
    check(inside && outside && fallback,"incomplete face coverage");
    std::cout<<"face inside="<<inside<<" outside="<<outside<<" divided="<<fallback<<"\n";
}

void payloads() {
    Scene s;
    s.materials.push_back({Kind::Diffuse,{.5,.5,.5}});
    Primitive tri{Shape::Triangle,0,{0,0,1},{1,0,0},{0,1,0}};
    tri.hasNormals=true;
    tri.normal0={0,0,1}; tri.normalU={.2,0,0}; tri.normalV={0,.35,0};
    tri.uv0={.01,.03}; tri.uvU={.8,.1}; tri.uvV={.1,.7};
    s.primitives={tri,{Shape::Sphere,0,{.2,.3,0},{},{},.25}};
    s.sah=s.eight=s.compact=s.avx=s.maskChildren=s.adaptive=s.interval8=true;
    s.single8=true;
    s.guardFaces=true;
    s.bvhBuild.leafSize=1;
    s.bvhBuild.packCost=.25;
    Ray r{{.2,.3,3},{0.,0.,-1}};
    for(bool cache:{false,true}) for(int texture=0;texture<5;++texture) {
        s.cacheFaces=cache;
        s.albedoPixels.clear(); s.normalPixels.clear(); s.materialAlbedoMaps.clear(); s.opacityPixels.clear();
        if(texture==1) s.albedoPixels.resize(1);
        if(texture==2) s.normalPixels.resize(1);
        if(texture==3) s.materialAlbedoMaps.resize(1);
        if(texture==4) { s.opacityWidth=s.opacityHeight=1; s.opacityPixels={0}; }
        s.build();
        Stats full,partial;
        Hit a,b;
        check(s.intersect(r,a,full) && s.intersect(r,b,partial,false,false,HitAttributes::Path),"payload hit");
        check(b.primitive==(texture==4 ? 1 : 0) && a.t==b.t && a.primitive==b.primitive &&
              equal(a.p,b.p) && equal(a.n,b.n),"alpha or interpolated normal changed");
        if(texture) check(a.uv==b.uv,"required UV omitted");
        check(partial.resolvedHits==(texture!=4 ? 1u : 0u) &&
              partial.resolvedUVs==(texture>=1 && texture<=3 ? 1u : 0u),"deferred counter");
        if(texture==4) check(!partial.deferredHits,"opacity accepted too early");
        Stats shadow;
        check(s.intersect(r,b,shadow,false,true,HitAttributes::Path) && !shadow.resolvedHits,
              "any hit should not resolve attributes");
    }
    s.opacityPixels.clear();
    s.materialAlbedoMaps.resize(1);
    s.materialUV=true;
    for(int mode=0;mode<4;++mode) {
        auto& m=s.materials[0];
        m.albedoMap=mode==1 ? 0 : -1;
        m.detail=mode==2 ? 11u : 0u;
        m.finish=mode==3 ? Finish::Fabric : Finish::Plain;
        Stats stats;
        Hit full,path;
        check(s.intersect(r,full,stats) && s.intersect(r,path,stats,false,false,HitAttributes::Path),
              "material UV hit");
        check(stats.resolvedUVs==unsigned(mode!=0),"material UV demand");
        check(full.primitive==path.primitive && full.t==path.t && (mode==0 || full.uv==path.uv),
              "material UV payload");
    }
    s.materialUV=false;
    s.primitives={tri,tri};
    s.build();
    Hit h;
    Stats st;
    check(s.intersect({r.o,r.d,2,2},h,st) && h.primitive==s.order.back(),"equal-distance tie pruned");
}

void rayCorpus() {
    Scene s;
    std::mt19937 gen(601);
    std::uniform_real_distribution<double> u(-1,1);
    std::vector<Ray> rays;
    for(int i=0;i<137;++i) {
        Vec p{u(gen)*3,u(gen)*2,u(gen)*2};
        if(i%5) s.primitives.push_back({Shape::Sphere,0,p,{},{},.05+.18*std::abs(u(gen))});
        else s.primitives.push_back({Shape::Triangle,0,p,{.5,.06,-.1},{.1,.4,.02}});
    }
    s.primitives.push_back({Shape::Triangle,0,{2,2,1},{1,0,0},{2,0,0}});
    for(int j=0;j<700;++j) {
        Vec d{u(gen),u(gen),-1.};
        if(j%7==0) d.x=-0.;
        if(j%11==0) d.y=1.e-110;
        rays.push_back({{3*u(gen),2*u(gen),3.},d,j%19==0 ? 0. : 1e-6,j%2 ? 2.5 : 10.});
    }
    rays.push_back({{0,0,0},{0,0,0},0,1});
    std::vector<Hit> oracle;
    Stats brute;
    for(const auto& r:rays) {
        Hit h;
        s.intersect(r,h,brute,true);
        oracle.push_back(h);
    }
    uint64_t count=0,pruned=0,interval=0,fallback=0,single=0;
    for(int leaf=1;leaf<=8;++leaf) for(int mode=0;mode<15;++mode) {
        s.sah=mode!=0;
        s.bvhBuild.leafSize=leaf;
        s.bvhBuild.cacheGeometry=(mode%2!=0);
        s.bvhBuild.traversalCost=(mode==3 || mode==9) ? .8 : 0;
        s.bvhBuild.sweepLimit=(mode==0 || mode==6 || mode==11) ? 0 : (mode%3==0 ? 512 : 16);
        s.bvhBuild.longestAxis=mode==4 || mode==10;
        s.bvhBuild.packCost=mode>=6 ? (mode-6)*.2 : -1;
        s.binaryNear=mode>=1 && mode<=4;
        s.cacheFaces=mode%2!=0;
        s.eight=mode>=5;
        s.compact=mode>=7;
        s.inlineLeaves=mode==6 || s.compact;
        s.avx=mode>=8;
        s.reciprocal=mode==2 || mode==4 || mode>=9;
        s.maskChildren=mode>=6;
        s.adaptive=mode>=5;
        s.tileBvh=mode==9;
        s.interval8=(mode==10 || mode==11 || mode==13);
        s.single8=mode>=12;
        s.prefetch8=mode>=13;
        s.history8=mode==14;
        s.guardFaces=(mode%2==1 || mode==12);
        s.sphereMode=mode==8 ? 2 : mode==11 ? 3 : 0;
        s.build();
        if(mode==14) {
            auto original=s.compactNodes;
            s.packGrid8();
            check(s.compactNodes.empty() && s.gridNodes.size()==original.size(),"grid storage");
            for(size_t i=0;i<original.size();++i) {
                auto decoded=s.gridNodes[i].expand();
                const auto& n=original[i];
                check(n.count==decoded.count,"grid lanes");
                for(int j=0;j<n.count;++j) {
                    check(n.child[j]==decoded.child[j],"grid child");
                    for(int a=0;a<3;++a)
                        check(decoded.lo[a][j]<=n.lo[a][j] && decoded.hi[a][j]>=n.hi[a][j],
                              "grid lost endpoint");
                }
            }
        }
        if(mode==3 || mode==4) s.quantize();
        check(s.bvhStats.maxLeaf<=leaf && s.bvhStats.leaves>0,"leaf limit");
        if(mode>=6) check(!s.bvhStats.packFallback && s.bvhStats.packStack>0 &&
                          s.bvhStats.packStack<=Scene::stack8Capacity,"wide stack bound");
        Stats stats;
        for(size_t j=0;j<rays.size();++j) {
            const auto& r=rays[j];
            const auto& a=oracle[j];
            bool expected=a.primitive>=0;
            for(auto attr:{HitAttributes::Full,HitAttributes::Path}) {
                Hit h;
                check(s.intersect(r,h,stats,false,false,attr)==expected,"closest mismatch");
                if(expected) {
                    check(h.primitive==a.primitive && h.t==a.t && equal(h.p,a.p) && equal(h.n,a.n),
                          "nearest hit differs from brute force");
                    if(attr==HitAttributes::Full) check(a.uv==h.uv,"public UV mismatch");
                }
                check(s.intersect(r,h,stats,false,true,attr)==expected,"occlusion mismatch");
                count+=2;
            }
        }
        pruned+=stats.prunedEntries;
        interval+=stats.intervalMasks;
        fallback+=stats.intervalFallback;
        single+=stats.singleQueries;
    }
    check(pruned>0,"no pending nodes pruned");
    if(Scene::hasAvx2()) check(interval && fallback && single,"missing optimized path or guard");
    std::cout<<"queries="<<count<<" pruned="<<pruned<<" interval="<<interval
             <<" fallback="<<fallback<<" single="<<single<<"\n";
}
} // namespace

int main() try {
    builders();
    faceGuard();
    payloads();
    rayCorpus();
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n"; return 1;
}
