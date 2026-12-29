#include "rt.hpp"
#include <chrono>
#include <iostream>
#include <iomanip>
#include <numeric>
#include <stdexcept>
#include "camera2d.h"
using namespace rt;
using Timer=std::chrono::steady_clock;
static void verify(bool ok) { if(!ok) throw std::runtime_error("Light tree consistency failure"); }
int main() {
    for(unsigned k=0;k<36;k++) for(unsigned n:{2u,4u,8u,16u}) {
        bool used[16]{};
        for(unsigned i=0;i<n;i++) {
            auto x=k<28 ? camera2d::pathShift(i,k,31) :
                   k<30 ? camera2d::cameraShift(i,k-28,31) : camera2d::shadowShift(i,k-29,31);
            unsigned bin=x*n/(1u<<23);
            verify(bin<n && !used[bin]);
            used[bin]=true;
        }
    }
    for(unsigned k=0;k<28;k++) {
        bool used[256]{};
        for(unsigned i=0;i<256;i++) {
            unsigned bin=camera2d::pathSobol(i,k,31)>>15;
            verify(bin<256 && !used[bin]);
            used[bin]=true;
        }
    }
    {
        Scene black;
        for(int i=0;i<16;i++) {
            black.materials.push_back({Kind::Light,{0,0,0}});
            black.primitives.push_back({Shape::Quad,i,{double(i),3.,0},{.4,0,0},{0,0,.4}});
            black.lights.push_back(i);
        }
        black.prepareLights();
        black.buildLightTree();
        std::vector<double> probabilities,scratch;
        black.lightProbabilities({0,0,0},LightSampling::Tree,probabilities);
        for(double p:probabilities) verify(std::abs(p-1.0/16)<1e-12);
        Stats stats{};
        for(unsigned i=0;i<16;i++) {
            double pdf=0;
            verify(black.sampleLight({0,0,0},LightSampling::Tree,(i+.5)/16,pdf,scratch,stats)==int(i));
            verify(std::abs(pdf-1.0/16)<1e-12);
        }
        verify(stats.lightWeightEvaluations==16*8);
    }
    std::cout<<"lights,build_us,rebuild_us,method,selection_ns,mis_ns,checksum\n";
    for(int count:{1,4,17,36,100,256}) {
        Scene s;
        for(int i=0;i<count;i++) {
            double e=1+(i*17)%101;
            s.materials.push_back({Kind::Light,{e,e,e}});
            s.primitives.push_back({Shape::Quad,i,{double(i%16),3.,double(i/16)},{.4,0,0},{0,0,.4}});
            s.lights.push_back(i);
        }
        auto timed=[](auto f,int reps) {
            auto start=Timer::now();
            for(int j=0;j<reps;j++) f(j);
            return std::chrono::duration<double,std::nano>(Timer::now()-start).count()/reps;
        };
        double build=timed([&](int){s.prepareLights();s.buildLightTree();},100)/1000;
        double update=timed([&](int j){
            s.materials[j%count].color={.2+j,.3,.4};
            s.prepareLights();s.buildLightTree();
        },100)/1000;
        for(double ratio:{.1,.25,.5,1.}) {
            s.cutRadiusRatio=ratio;
            s.buildLightTree();
            for(Vec point:{Vec{0,0,0},Vec{5,2.99,3},Vec{50,0,20}}) {
                std::vector<double> probs,tmp;
                Stats stats{};
                s.lightProbabilities(point,LightSampling::Tree,probs);
                verify(std::abs(std::accumulate(probs.begin(),probs.end(),0.)-1.)<1e-12);
                for(int k=0;k<2048;++k) {
                    double pdf=0;
                    int id=s.sampleLight(point,LightSampling::Tree,(k+.5)/2048,pdf,tmp,stats);
                    verify(pdf>0 && pdf==probs.at(id));
                    Vec q=s.primitives[id].center(),d=q-point;
                    double recovered=s.lightPdf(id,point,q,{0,-1,0},LightSampling::Tree)*.16*unit(d).y/dot(d,d);
                    verify(std::abs(recovered-pdf)<1e-12);
                }
            }
        }
        s.cutRadiusRatio=0;
        s.buildLightTree();
        verify(s.cutLights.empty());
        for(int factor:{1,2,4}) {
            if(factor!=1 && count!=36) continue;
            s.buildEmitterGrid(factor,factor!=1);
            verify(s.emitterCdf.size()==size_t(1536)*factor*factor*factor*count);
            for(size_t i=0;i<s.emitterCdf.size();i+=count) {
                unsigned last=0;
                for(int j=0;j<count;j++) {
                    verify(s.emitterCdf[i+j]>last);
                    last=s.emitterCdf[i+j];
                }
                verify(last==(1u<<23));
            }
            for(Vec n:{Vec{0,1,0},Vec{0,-1,0},Vec{1,1,1},Vec{0,0,-1}}) {
                Vec p{2,-1,1};
                size_t start=s.emitterRow(p,n);
                Stats stats{};
                std::vector<double> scratch;
                for(int i=0;i<count;i++) {
                    for(unsigned k:{i?s.emitterCdf[start+i-1]:0u,s.emitterCdf[start+i]-1}) {
                        double pdf=0;
                        int id=s.sampleLight(p,LightSampling::Grid,(k+.5)/8388608.,pdf,scratch,stats,n);
                        verify(id==i);
                        Vec q=s.primitives[i].center(),d=q-p;
                        double recovered=s.lightPdf(id,p,q,{0,-1,0},LightSampling::Grid,nullptr,n)*.16*unit(d).y/dot(d,d);
                        verify(std::abs(recovered-pdf)<1e-12);
                    }
                }
            }
        }
        for(LightSampling mode:{LightSampling::Spatial,LightSampling::Tree}) {
            std::vector<double> probs,tmp;
            Stats stats{};
            double sum=0;
            for(Vec p:{Vec{0,0,0},Vec{5,2.999,3},Vec{-10,4,9}}) {
                s.lightProbabilities(p,mode,probs);
                verify(std::abs(std::accumulate(probs.begin(),probs.end(),0.)-1)<1e-12);
                for(int i=0;i<count;i++) {
                    verify(probs[i]>0);
                    Vec q=s.primitives[i].center(),d=q-p;
                    if(p.y<3) {
                        double recovered=s.lightPdf(i,p,q,{0,-1,0},mode)*.16*unit(d).y/dot(d,d);
                        verify(std::abs(recovered-probs[i])<1e-12);
                    }
                    if(mode==LightSampling::Tree) {
                        double pdf=0;
                        verify(s.walkLightTree(p,i,0,pdf,nullptr)==i);
                    }
                }
                for(int j=0;j<512;j++) {
                    double pdf;
                    int id=s.sampleLight(p,mode,(j+.5)/512,pdf,tmp,stats);
                    verify(std::abs(pdf-probs[id])<1e-12);
                    if(mode==LightSampling::Spatial && j==0 && p.y<3) {
                        Stats reverse{};
                        Vec q=s.primitives[id].center();
                        double cached=s.lightPdf(id,p,q,{0,-1,0},mode,&reverse,{},&tmp);
                        verify(reverse.lightWeightEvaluations==0);
                        verify(cached==s.lightPdf(id,p,q,{0,-1,0},mode,&reverse));
                        verify(reverse.lightWeightEvaluations==(count==1 ? 0u : unsigned(count)));
                    }
                }
            }
            double select=timed([&](int j){
                double pdf;
                int id=s.sampleLight({.001*(j%1000),0,2},mode,(j+.5)/10000,pdf,tmp,stats);
                sum+=pdf+id;
            },10000);
            double mis=timed([&](int j){
                int i=j%count;
                sum+=s.lightPdf(i,{.001*(j%1000),0,2},s.primitives[i].center(),{0,-1,0},mode);
            },10000);
            std::cout<<count<<","<<build<<","<<update<<","<<(mode==LightSampling::Tree?"tree":"spatial")
                     <<","<<select<<","<<mis<<","<<sum<<"\n";
        }
    }
}
