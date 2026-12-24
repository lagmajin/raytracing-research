#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace rt;

struct LightPoint { Vec p,n,emission; double area; };
struct Term { Vec p,unoccluded; };
static double norm2(Vec v) { return dot(v,v); }
static Vec term(Vec p,Vec n,Vec albedo,const LightPoint& light) {
    Vec d=light.p-p;
    double r2=norm2(d);
    if(!(r2>0)) return {};
    Vec wi=d/std::sqrt(r2);
    double a=std::max(0.,dot(n,wi)), b=std::max(0.,dot(light.n,-wi));
    return albedo*light.emission*(light.area*a*b/(pi*r2));
}
static bool visible(const Scene& scene,Vec p,Vec n,Vec end,Stats& stats) {
    Vec origin=p+n*1e-6, d=end-origin;
    double dist=length(d);
    if(!(dist>2e-5)) return false;
    Hit hit;
    ++stats.shadow;
    return !scene.intersect({origin,d/dist,1e-6,dist-2e-5},hit,stats,false,true);
}
struct Accum {
    Vec sum{};
    double squares=0;
    void add(Vec v) { sum=sum+v; squares+=norm2(v); }
    double variance(unsigned count) const {
        if(count<2) return 0;
        return std::max(0.,(squares-norm2(sum)/count)/(count-1));
    }
};
static volatile double benchmarkSink=0;
static double timedSamples(const Scene& scene,const std::vector<LightPoint>& lights,
                           Vec p,Vec n,Vec albedo,Vec approximation,unsigned samples,
                           uint64_t seed,bool corrected) {
    Rng rng(seed);
    Stats stats;
    Vec sum{};
    auto start=std::chrono::steady_clock::now();
    for(unsigned i=0;i<samples;++i) {
        size_t j=std::min(size_t(rng.uniform()*lights.size()),lights.size()-1);
        Vec g=term(p,n,albedo,lights[j]);
        bool vis=norm2(g)>0 && visible(scene,p,n,lights[j].p,stats);
        g=g*double(lights.size());
        sum=sum+(corrected ? approximation+(vis?Vec{}:g*(-1)) : (vis?g:Vec{}));
    }
    benchmarkSink=benchmarkSink+sum.x+sum.y+sum.z;
    return std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
}
int main(int argc,char** argv) {
    try {
        if(argc<2 || argc>5) {
            std::cerr<<"usage: rt_visibility_cv_probe scene.rt [grid=8] [samples=2048] [seeds=8]\n";
            return 2;
        }
        unsigned grid=argc>2?unsigned(std::stoul(argv[2])):8;
        unsigned samples=argc>3?unsigned(std::stoul(argv[3])):2048;
        unsigned seeds=argc>4?unsigned(std::stoul(argv[4])):8;
        if(!grid || grid>128 || !samples || !seeds) throw std::runtime_error("invalid dimensions");
        Scene scene; scene.load(argv[1]); scene.build();
        if(scene.medium.enabled || scene.lights.empty()) throw std::runtime_error("surface lights required");
        std::vector<LightPoint> lights;
        for(int id:scene.lights) {
            const Primitive& l=scene.primitives[size_t(id)];
            if(l.shape!=Shape::Quad) throw std::runtime_error("quad lights required");
            Vec normal=unit(cross(l.u,l.v));
            for(unsigned y=0;y<grid;++y) for(unsigned x=0;x<grid;++x)
                lights.push_back({l.p+l.u*((x+.5)/grid)+l.v*((y+.5)/grid),
                                  normal,scene.materials[size_t(l.material)].color,l.area()/(double(grid)*grid)});
        }
        auto camera=makeCameraFrame(scene);
        Stats stats,referenceStats,samplingStats;
        double errBase=0,errCv=0,errApprox=0,varBase=0,varCv=0,energy=0,maxIdentity=0;
        double exactBase=0,exactCv=0;
        uint64_t receivers=0,buildTerms=0,shadowBuild=0,shadowSample=0,worseReceivers=0;
        using clock=std::chrono::steady_clock;
        double buildMs=0,sampleMs=0;
        double timedBuild[5]{},timedBase[5]{},timedCv[5]{};
        for(unsigned y=0;y<8;++y) for(unsigned x=0;x<8;++x) {
            Ray ray=cameraRay(camera,(x+.5)*scene.width/8,(y+.5)*scene.height/8);
            Hit hit;
            if(!scene.intersect(ray,hit,stats)) continue;
            const Material& m=scene.materials[size_t(scene.primitives[size_t(hit.primitive)].material)];
            if(m.kind!=Kind::Diffuse) continue;
            Vec n=dot(ray.d,hit.n)<0?hit.n:-hit.n;
            ++receivers;
            auto start=clock::now();
            std::vector<Term> terms;
            Vec approx{},truth{};
            for(const auto& light:lights) {
                Vec g=term(hit.p,n,m.color,light);
                terms.push_back({light.p,g});
                approx=approx+g;
                ++buildTerms;
            }
            buildMs+=std::chrono::duration<double,std::milli>(clock::now()-start).count();
            for(unsigned repeat=0;repeat<5;++repeat) {
                start=clock::now();
                Vec control{};
                for(const auto& light:lights) control=control+term(hit.p,n,m.color,light);
                timedBuild[repeat]+=std::chrono::duration<double,std::milli>(clock::now()-start).count();
                const uint64_t key=0x8f29abULL ^ (uint64_t(y*8+x)*0x9e3779b97f4a7c15ULL) ^ repeat;
                for(unsigned order=0;order<2;++order) {
                    bool cv=((order+repeat)%2)!=0;
                    double elapsed=timedSamples(scene,lights,hit.p,n,m.color,control,
                                                samples,key,cv);
                    (cv?timedCv[repeat]:timedBase[repeat])+=elapsed;
                }
            }
            for(const auto& t:terms)
                if(norm2(t.unoccluded)>0 && visible(scene,hit.p,n,t.p,referenceStats)) truth=truth+t.unoccluded;
            // Sum the expectation of the correction over the complete discrete domain.
            Vec expected=approx;
            for(const auto& t:terms)
                if(norm2(t.unoccluded)>0 && !visible(scene,hit.p,n,t.p,referenceStats))
                    expected=expected-t.unoccluded;
            maxIdentity=std::max(maxIdentity,length(expected-truth));
            double receiverBase=0,receiverCv=0;
            for(const auto& t:terms) {
                bool vis=norm2(t.unoccluded)>0 && visible(scene,hit.p,n,t.p,referenceStats);
                Vec g=t.unoccluded*double(terms.size());
                Vec base=vis?g:Vec{};
                Vec corrected=approx+(vis?Vec{}:g*(-1));
                receiverBase+=norm2(base-truth)/terms.size();
                receiverCv+=norm2(corrected-truth)/terms.size();
            }
            exactBase+=receiverBase; exactCv+=receiverCv;
            if(receiverCv>receiverBase+1e-14) ++worseReceivers;
            errApprox+=norm2(approx-truth); energy+=norm2(truth);
            for(unsigned seed=0;seed<seeds;++seed) {
                Rng rng(0x8294fe19ULL ^ (uint64_t(y*8+x)*0x9e3779b97f4a7c15ULL) ^ seed);
                Accum base,cv;
                start=clock::now();
                for(unsigned i=0;i<samples;++i) {
                    size_t j=std::min(size_t(rng.uniform()*terms.size()),terms.size()-1);
                    const auto& t=terms[j];
                    bool vis=norm2(t.unoccluded)>0 && visible(scene,hit.p,n,t.p,samplingStats);
                    Vec g=t.unoccluded*double(terms.size());
                    base.add(vis?g:Vec{});
                    cv.add(approx+(vis?Vec{}:g*(-1)));
                }
                sampleMs+=std::chrono::duration<double,std::milli>(clock::now()-start).count();
                errBase+=norm2(base.sum/double(samples)-truth);
                errCv+=norm2(cv.sum/double(samples)-truth);
                varBase+=base.variance(samples); varCv+=cv.variance(samples);
            }
        }
        if(!receivers || !(energy>0)) throw std::runtime_error("no lit diffuse receivers");
        shadowBuild=referenceStats.shadow;
        shadowSample=samplingStats.shadow;
        auto median=[](double (&values)[5]) {
            std::sort(values,values+5);
            return values[2];
        };
        double baseMedian=median(timedBase),cvMedian=median(timedCv),buildMedian=median(timedBuild);
        std::cout<<std::setprecision(10)
          <<"{\"receivers\":"<<receivers<<",\"light_points\":"<<lights.size()
          <<",\"samples_per_seed\":"<<samples<<",\"seeds\":"<<seeds
          <<",\"baseline_relative_rmse\":"<<std::sqrt(errBase/(energy*seeds))
          <<",\"corrected_relative_rmse\":"<<std::sqrt(errCv/(energy*seeds))
          <<",\"uncorrected_relative_error\":"<<std::sqrt(errApprox/energy)
          <<",\"variance_ratio\":"<<(varBase>0?varCv/varBase:0)
          <<",\"enumerated_variance_ratio\":"<<(exactBase>0?exactCv/exactBase:0)
          <<",\"receivers_with_larger_variance\":"<<worseReceivers
          <<",\"enumeration_identity_max_l2\":"<<maxIdentity
          <<",\"approximation_terms\":"<<buildTerms<<",\"approximation_ms\":"<<buildMs
          <<",\"paired_sampling_ms\":"<<sampleMs<<",\"reference_shadow_rays\":"<<shadowBuild
          <<",\"timed_samples_per_receiver\":"<<samples
          <<",\"baseline_median_ms\":"<<baseMedian<<",\"corrected_median_ms\":"<<cvMedian
          <<",\"control_build_median_ms\":"<<buildMedian
          <<",\"shared_sampling_shadow_rays\":"<<shadowSample<<"}\n";
        return 0;
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
