#include "rt.hpp"
#include "camera2d.h"
#include <iostream>
#include <stdexcept>
using namespace rt;
static void check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
int main(int argc,char** argv) {
    try {
        // MJ/CMJ keep one point per square and per projected fine bin.
        for(unsigned side:{1u,2u,4u,6u,8u,64u}) for(unsigned mode:{0u,1u}) {
            for(unsigned seed=0;seed<8;seed++) for(unsigned axis:{0u,1u}) {
                std::vector<bool> used(side*side);
                for(unsigned i=0;i<side*side;++i) {
                    auto j=camera2d::cameraBin(i,side,axis,mode,seed);
                    check(j<used.size() && !used[j],"duplicate MJ bin");
                    check(j/side==(axis?i/side:i%side),"wrong MJ cell");
                    used[j]=true;
                }
            }
        }
        for(unsigned axis:{0u,1u}) {
            double mean=0;
            for(unsigned seed=0;seed<1024;++seed) {
                bool used[64]={};
                for(unsigned i=0;i<64;++i) {
                    auto v=camera2d::cameraSobol(i,axis,seed);
                    check(v<(1u<<23) && !used[v>>17],"Sobol projection");
                    used[v>>17]=true;
                    mean+=(v+.5)/8388608.;
                }
            }
            check(std::abs(mean/(64*1024)-.5)<.0001,"Sobol mean");
        }
        for(unsigned xBits=0;xBits<=6;++xBits) {
            bool used[64]={};
            for(unsigned i=0;i<64;++i) {
                auto x=camera2d::cameraSobol(i,0,91)>>(23-xBits);
                auto y=camera2d::cameraSobol(i,1,91)>>(17+xBits);
                check(!used[(y<<xBits)+x],"Sobol elementary rectangle");
                used[(y<<xBits)+x]=true;
            }
        }
        if(argc>1) {
            Scene sample;
            sample.load(argv[1]);
            int reduced=0,full=0;
            for(const auto& m:sample.materials) if(m.kind==Kind::GGX) {
                m.reduced ? ++reduced : ++full;
                double loss=0;
                for(int j=0;j<1024;++j) {
                    double v=(j+.5)/1024, e=0;
                    for(int k=7;k>=0;--k) e=e*(2*v-1)+m.coeff[k];
                    check(e>0 && e<1,"GGX albedo");
                    loss+=2*v*(1-e)/1024;
                }
                check(std::abs(loss*m.invLoss-1)<1e-5,"GGX compensation normalization");
            }
            check(reduced==1 && full==1,"GGX adaptive fallback");
        }
        // Integrate the PDF independently; rejected directions carry zero weight.
        Rng sampler(513);
        for(double a:{.125,.53,.875}) for(double v:{.3,1.}) {
            Vec n{0,0,1}, d{std::sqrt(1-v*v),0,-v};
            double mass=0, moment=0, count=0, sampled=0;
            for(int i=0;i<256;++i) for(int j=0;j<512;++j) {
                double z=(i+.5)/256, phi=2*pi*(j+.5)/512, r=std::sqrt(1-z*z);
                Vec wi{r*std::cos(phi),r*std::sin(phi),z};
                double pdf=proposalPdf(a,1,n,d,wi);
                mass+=pdf*2*pi/(256*512);
                moment+=pdf*z*2*pi/(256*512);
                check(std::abs(proposalPdf(a,.75,n,d,wi)-(.75*pdf+.25*z/pi))<1e-10,"mixture PDF");
                Vec w=visibleReflection(n,d,a,sampler);
                check(std::abs(length(w)-1)<1e-10,"VNDF unit direction");
                if(w.z>0) { count+=1; sampled+=w.z; }
            }
            if(v==1) check(std::abs(mass-1/(1+a*a))<.002,"VNDF normal mass");
            check(std::abs(count/(256*512)-mass)<.006,"VNDF acceptance");
            check(std::abs(sampled/(256*512)-moment)<.006,"VNDF first moment");
        }
        ShadowHistory history;
        history.frame=2;
        Ray segment{{0,0,0},{1,0,0},0,1};
        ShadowHistory::Entry saved{segment,1,true};
        check(!history.lookup(segment,saved),"unknown edit");
        history.changed.add(Vec{2,0,0});
        check(history.lookup(segment,saved),"separated interval");
        segment.hi=1.1;
        check(!history.lookup(segment,saved),"changed endpoint");
        history.changed.add(Vec{1,0,0});
        check(!history.lookup(saved.ray,saved),"touching endpoint");
        history.frame=3;
        history.changed.lo={2,0,0};
        check(!history.lookup(saved.ray,saved),"stale entry");
        Primitive sphere{Shape::Sphere,0,{0,0,0},{},{},1};
        double t=INFINITY; Vec n;
        check(sphere.intersect({{0,0,3},{0,0,-1}},t,n) && std::abs(t-2)<1e-12,"sphere hit");
        t=INFINITY;
        check(sphere.intersect({{0,0,0},{1,0,0}},t,n) && std::abs(t-1)<1e-12,"inside sphere");
        t=INFINITY;
        check(!sphere.intersect({{2,0,3},{0,0,-1}},t,n),"sphere miss");
        Box b; b.add(Vec{-1,-1,-1}); b.add(Vec{1,1,1});
        check(b.hit({{1,0,3},{0,0,-1}},INFINITY),"parallel grazing box");
        check(!b.hit({{2,0,3},{0,0,-1}},INFINITY),"parallel box miss");
        Primitive quad{Shape::Quad,0,{-1,-1,0},{2,0,0},{0,2,0},0};
        t=INFINITY;
        check(quad.intersect({{0,0,2},{0,0,-1}},t,n) && std::abs(t-2)<1e-12,"quad hit");
        Scene scene; Rng rng(42);
        for(int i=0;i<100;++i) {
            Primitive p=sphere; p.p={rng.uniform()*8-4,rng.uniform()*8-4,rng.uniform()*8-4};
            p.radius=0.1+rng.uniform()*0.5; scene.primitives.push_back(p);
        }
        scene.primitives.push_back(quad); scene.build();
        Scene compressed=scene; compressed.quantize();
        for(int i=0;i<10000;++i) {
            Vec origin{rng.uniform()*12-6,rng.uniform()*12-6,rng.uniform()*12-6};
            Vec dir=unit(Vec{rng.uniform()*2-1,rng.uniform()*2-1,rng.uniform()*2-1});
            Ray ray{origin,dir}; Hit a,c; Stats sa,sc;
            bool ha=scene.intersect(ray,a,sa), hc=scene.intersect(ray,c,sc,true);
            check(ha==hc && (!ha || std::abs(a.t-c.t)<1e-10),"BVH vs brute distance");
            Hit q; Stats sq;
            bool hq=compressed.intersect(ray,q,sq);
            check(hq==hc && (!hq || std::abs(q.t-c.t)<1e-10),"quantized BVH vs brute distance");
            bool aa=scene.intersect(ray,a,sa,false,true), ac=scene.intersect(ray,c,sc,true,true);
            check(aa==ac,"BVH vs brute occlusion");
        }
        check(std::abs(powerHeuristic(3,4)+powerHeuristic(4,3)-1)<1e-15,"MIS partition");
        Scene lightScene;
        lightScene.materials={{Kind::Light,{1,1,1}},{Kind::Light,{9,9,9}}};
        lightScene.primitives={
            {Shape::Quad,0,{-1,2,0},{1,0,0},{0,0,1},0},
            {Shape::Quad,1,{3,2,0},{1,0,0},{0,0,1},0}};
        lightScene.lights={0,1}; lightScene.build(); lightScene.buildLightTree();
        for(Vec from:{Vec{0,0,0},Vec{4,1,0}}) {
            for(auto mode:{LightSampling::Uniform,LightSampling::Power,LightSampling::Spatial,LightSampling::Tree}) {
                std::vector<double> probs,scratch; Stats st;
                lightScene.lightProbabilities(from,mode,probs);
                check(probs.size()==2 && probs[0]>0 && probs[1]>0 &&
                      std::abs(probs[0]+probs[1]-1)<1e-14,"light probabilities");
                if(mode==LightSampling::Power) check(std::abs(probs[0]-0.1)<1e-14,"power ratio");
                int hits=0;
                for(int k=0;k<20000;++k) {
                    double p=0; int id=lightScene.sampleLight(from,mode,rng.uniform(),p,scratch,st);
                    check(std::abs(p-probs[id])<1e-14,"sample PDF");
                    hits+=id==0;
                }
                check(std::abs(double(hits)/20000-probs[0])<0.02,"light frequencies");
                for(int id=0;id<2;++id) {
                    const auto& light=lightScene.primitives[id];
                    Vec point=light.center(), normal=unit(cross(light.u,light.v)), delta=point-from;
                    double expected=probs[id]*dot(delta,delta)/(light.area()*dot(normal,-unit(delta)));
                    check(std::abs(lightScene.lightPdf(id,from,point,normal,mode)-expected)<1e-12,
                          "MIS light PDF");
                }
            }
        }
        Scene budgetScene;
        budgetScene.materials={{Kind::Diffuse,{1,1,1}},{Kind::Light,{2,2,2}}};
        budgetScene.primitives={
            {Shape::Quad,0,{-2,-2,0},{4,0,0},{0,4,0},0},
            {Shape::Quad,1,{-0.5,0.5,2},{1,0,0},{0,-1,0},0}};
        budgetScene.lights={1}; budgetScene.build();
        Stats budgetStats;
        for(int seed=0;seed<20;++seed) {
            Rng a(seed), b(seed); Stats baseStats;
            Options base, limited; base.maxDepth=limited.maxDepth=2;
            limited.directBudget=10;
            Ray ray{{0,0,1},{0,0,-1}};
            Vec full=trace(budgetScene,ray,a,base,baseStats);
            double before=budgetStats.omittedBound;
            Vec reduced=trace(budgetScene,ray,b,limited,budgetStats);
            double omitted=budgetStats.omittedBound-before;
            check(full.x>=reduced.x-1e-12 && full.x-reduced.x<=omitted+1e-12,
                  "path budget bounds paired difference");
        }
        check(budgetStats.budgetSkipped==20,"budget resets for each path");
        check(shadowSurvivalProbability(0,1)==0 && shadowSurvivalProbability(2,1)==1,
              "roulette endpoints");
        double prob=shadowSurvivalProbability(0.1,1);
        check(prob>=0.1 && prob-0.1<1.0/4294967296.0,"roulette quantization");
        check(shadowSurvivalProbability(1e-300,1e300)>0 &&
              shadowSurvivalProbability(INFINITY,1)==1,"roulette extreme bounds");
        Rng visibility(912345);
        Stats rouletteStats; double diffSum=0, diffSq=0;
        constexpr int trials=60000;
        for(int seed=0;seed<trials;++seed) {
            Rng a(seed+100), b(seed+100); Stats baseStats;
            Options base, roulette; base.maxDepth=roulette.maxDepth=2;
            roulette.shadowRoulette=1;
            std::vector<Vec> bins(budgetScene.lights.size());
            roulette.contributions=&bins;
            Ray ray{{0,0,1},{0,0,-1}};
            Vec full=trace(budgetScene,ray,a,base,baseStats);
            Vec sampled=trace(budgetScene,ray,b,roulette,rouletteStats,&visibility);
            Vec reconstructed;
            for(auto c:bins) reconstructed=reconstructed+c;
            check(length(reconstructed-sampled)<1e-10,"per-emitter roulette sum");
            double d=sampled.x-full.x;
            diffSum+=d; diffSq+=d*d;
        }
        double mean=diffSum/trials;
        double se=std::sqrt(std::max(0.0,diffSq/trials-mean*mean)/trials);
        check(rouletteStats.rouletteSkipped>0 && std::abs(mean)<6*se+1e-12,
              "roulette paired mean");
        check(guideSurvivalProbability(0,1)>=0.05 && guideSurvivalProbability(0,1)<0.051 &&
              guideSurvivalProbability(100,1)>0.94 && guideSurvivalProbability(NAN,1)>0.94,
              "guided roulette support and fallback");
        double guidedQ=guideSurvivalProbability(0.25,1);
        check(guidedQ==0.25 && std::abs(guidedQ*(1/guidedQ)-1)<1e-15,
              "guided roulette compensation");
        Stats guidedStats; double guidedDiff=0, guidedSq=0;
        for(int seed=0;seed<trials;++seed) {
            Rng a(seed+700), b(seed+700); Stats baseStats;
            Options base, guided; base.maxDepth=guided.maxDepth=3;
            guided.rrDepth=1; guided.rrGuide=1;
            Ray ray{{0,0,1},{0,0,-1}};
            Vec full=trace(budgetScene,ray,a,base,baseStats);
            Vec sampled=trace(budgetScene,ray,b,guided,guidedStats);
            double d=sampled.x-full.x; guidedDiff+=d; guidedSq+=d*d;
        }
        double guidedMean=guidedDiff/trials;
        double guidedSe=std::sqrt(std::max(0.0,guidedSq/trials-guidedMean*guidedMean)/trials);
        check(guidedStats.pathRouletteKilled>0 && guidedStats.guideLightEvaluations>0 &&
              std::abs(guidedMean)<6*guidedSe+1e-12,"guided roulette paired mean");
        Medium medium; medium.enabled=true; medium.absorption=0.2; medium.scattering=0.3;
        medium.lo={-1,-1,-1}; medium.hi={1,1,1};
        check(std::abs(medium.transmittance({{0,0,3},{0,0,-1}},10)-std::exp(-1))<1e-14,"medium transmittance");
        check(std::abs(medium.transmittance({{0,0,3},{0,0,-1}},3)-std::exp(-0.5))<1e-14,"clipped medium");
        for(double g:{-0.8,0.0,0.8}) {
            double integral=0; int steps=200000;
            for(int i=0;i<steps;++i) integral+=hgPhase(-1+(i+0.5)*2/steps,g)*4*pi/steps;
            check(std::abs(integral-1)<1e-7,"HG normalization");
        }
        std::cout<<"All tests passed\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
