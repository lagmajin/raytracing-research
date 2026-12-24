#include "rt.hpp"
#include <openpgl/cpp/OpenPGL.h>
#include <openpgl/cpp/SurfaceSamplingDistribution.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <vector>

namespace pgl = openpgl::cpp;
using namespace rt;
using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
double luminance(Vec c) { return .2126*c.x+.7152*c.y+.0722*c.z; }
Vec direction(double y,double phi) {
    double r=std::sqrt(std::max(0.,1-y*y));
    return {r*std::cos(phi),y,r*std::sin(phi)};
}
struct Result { double mean,variance,ms; };
int main(int argc,char** argv) {
    Scene scene; scene.load("scenes/cornell.rt"); scene.build();
    const Vec points[]={{0,0,.6},{-.8,0,-.8},{-.45,0,-.5}};
    int pointId=argc>1 ? std::atoi(argv[1]) : 0;
    int trainingSeed=argc>2 ? std::atoi(argv[2]) : 71001;
    if(pointId<0 || pointId>=3 || trainingSeed<0) return 1;
    const Vec point=points[pointId];
    Options opt; opt.maxDepth=6;
    auto incident=[&](Vec d,Rng& rng) {
        Stats stats;
        return luminance(trace(scene,{point+Vec{0,1e-5,0},d},rng,opt,stats));
    };
    pgl::Device device(PGL_DEVICE_TYPE_CPU_8,4);
    pgl::FieldConfig config;
    config.Init(PGL_SPATIAL_STRUCTURE_KDTREE,PGL_DIRECTIONAL_DISTRIBUTION_VMM,true,1000000);
    pgl::Field field(&device,config);
    field.SetSceneBounds({{-1,-1,-1},{1,2,1}});
    pgl::SampleStorage storage;
    std::vector<pgl::SampleData> samples;
    std::vector<pgl::ZeroValueSampleData> zeros;
    Rng train(trainingSeed);
    auto start=Clock::now();
    for(int i=0;i<32768;++i) {
        Vec d=direction(train.uniform(),2*pi*train.uniform());
        double l=incident(d,train);
        pgl_vec3f pd{float(d.x),float(d.y),float(d.z)};
        if(l>0) {
            pgl::SampleData s{};
            s.position={float(point.x),float(point.y),float(point.z)};
            s.direction=pd; s.pdf=float(1/(2*pi)); s.weight=float(l/s.pdf); s.distance=1;
            samples.push_back(s);
        } else {
            pgl::ZeroValueSampleData s{};
            s.position={float(point.x),float(point.y),float(point.z)};
            s.direction=pd; s.volume=false; zeros.push_back(s);
        }
    }
    storage.AddSamples(samples.data(),samples.size());
    storage.AddZeroValueSamples(zeros.data(),zeros.size());
    double collect=elapsed(start);
    start=Clock::now(); field.UpdateSurface(storage); double build=elapsed(start);
    if(!field.Validate()) return 2;
    pgl::SurfaceSamplingDistribution guide(&field);
    float lookup=.5f;
    if(!guide.Init(&field,{float(point.x),float(point.y),float(point.z)},lookup)) return 3;
    auto evaluate=[&](int count,uint64_t seed,bool mixed) {
        Rng rng(seed),path(seed+1000000);
        double sum=0,sq=0;
        auto t=Clock::now();
        for(int i=0;i<count;++i) {
            Vec d;
            if(mixed && rng.uniform()<.5) {
                float u=float(rng.uniform()),v=float(rng.uniform());
                pgl_vec3f p=guide.Sample({u,v}); d={p.x,p.y,p.z};
            } else d=direction(std::sqrt(rng.uniform()),2*pi*rng.uniform());
            double cosine=std::max(0.,d.y)/pi;
            double pdf=cosine;
            if(mixed) pdf=.5*(cosine+guide.PDF({float(d.x),float(d.y),float(d.z)}));
            double value=cosine>0 && pdf>0 ? incident(d,path)*cosine/pdf : 0;
            if(!std::isfinite(value)) throw std::runtime_error("nonfinite estimate");
            sum+=value; sq+=value*value;
        }
        return Result{sum/count,(sq-sum*sum/count)/(count-1),elapsed(t)};
    };
    Result ref=evaluate(262144,81001,false);
    std::printf("{\"collect_ms\":%.6f,\"build_ms\":%.6f,\"reference\":{\"mean\":%.9f,\"variance\":%.9f,\"ms\":%.6f},\"runs\":[",
                collect,build,ref.mean,ref.variance,ref.ms);
    bool comma=false;
    for(int seed=0;seed<8;++seed) for(int order=0;order<2;++order) {
        bool mixed=(order^(seed&1))!=0;
        Result r=evaluate(8192,91001+seed,mixed);
        std::printf("%s{\"seed\":%d,\"mixed\":%d,\"mean\":%.9f,\"variance\":%.9f,\"ms\":%.6f}",
                    comma?",":"",seed,int(mixed),r.mean,r.variance,r.ms);
        comma=true;
    }
    std::puts("]}");
}
