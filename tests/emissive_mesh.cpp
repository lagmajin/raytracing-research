#include "rt.hpp"
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
using namespace rt;

static void check(bool ok,const char* message) {
    if(!ok) throw std::runtime_error(message);
}
static bool nearVec(Vec a,Vec b,double eps=1e-9) { return length(a-b)<eps; }
static void writeText(const std::string& path,const std::string& content) {
    std::ofstream out(path);
    if(!out) throw std::runtime_error("cannot write "+path);
    out<<content;
}
static bool loadThrows(const std::string& rtPath,const std::string& content) {
    writeText(rtPath,content);
    try { Scene scene; scene.load(rtPath); return false; }
    catch(const std::exception&) { return true; }
}

int main() {
    int failures=0;
    try {
        Primitive tri;
        tri.shape=Shape::Triangle;
        tri.p={-1,3,-1}; tri.u={2,0,0}; tri.v={1,0,2};
        check(nearVec(tri.sampleArea(0.0,0.3),{-1,3,-1}),"triangle sample r1=0 is vertex A");
        check(nearVec(tri.sampleArea(1.0,0.0),{1,3,-1}),"triangle sample (1,0) is vertex B");
        check(nearVec(tri.sampleArea(1.0,1.0),{0,3,1}),"triangle sample (1,1) is vertex C");
        check(nearVec(tri.sampleArea(1.0,0.5),{0.5,3,0}),"triangle sample (1,.5) is BC midpoint");
        for(int i=0;i<=20;++i) for(int j=0;j<=20;++j) {
            double r1=i/20.0, r2=j/20.0;
            double root=std::sqrt(r1), a=root*(1-r2), b=root*r2;
            check(a>=0 && b>=0 && a+b<=1.0+1e-12,"barycentric coefficients stay inside the triangle");
            check(nearVec(tri.sampleArea(r1,r2),tri.p+tri.u*a+tri.v*b,1e-12),
                  "sampleArea matches the uniform barycentric formula");
        }

        const std::string triRt="emissive_mesh_tri.rt";
        writeText(triRt,
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
            "material lamp light 1 1 1\n"
            "triangle lamp -1 3 -1  2 0 0  1 0 2\n");
        {
            Scene s; s.load(triRt); s.build();
            check(s.primitives.size()==1 && s.primitives[0].shape==Shape::Triangle,"triangle primitive loaded");
            check(s.lights.size()==1,"triangle light registers one emitter");
            check(s.materials[s.primitives[0].material].kind==Kind::Light,"triangle uses the light material");
            check(std::abs(s.primitives[0].area()-2.0)<1e-12,"triangle emitter area is 2");
            check(nearVec(s.lightInfo[0].normal,{0,-1,0}),"triangle emitter normal faces down");
            check(std::abs(s.lightInfo[0].power-2.0)<1e-12,"triangle emitter power is area times luminance");
        }
        check(loadThrows("emissive_mesh_sphere.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
            "material lamp light 1 1 1\nsphere lamp 0 0 0 0.5\n"),
            "sphere emitters remain unsupported");

        {
            Scene s;
            s.materials={{Kind::Light,{1,1,1}},{Kind::Diffuse,{.5,.5,.5}}};
            s.primitives={
                {Shape::Triangle,0,{-1,3,-1},{2,0,0},{1,0,2}},
                {Shape::Quad,1,{-2,0,2},{4,0,0},{0,0,-4}}
            };
            s.lights={0};
            s.build();
            Stats stats{};
            double pdfU=s.lightPdf(0,{0,0,0},{0,3,0},{0,-1,0},LightSampling::Uniform,&stats);
            check(std::abs(pdfU-4.5)<1e-12,"uniform triangle light PDF is r2/(N area cos)");
            double pdfP=s.lightPdf(0,{0,0,0},{0,3,0},{0,-1,0},LightSampling::Power,&stats);
            check(std::abs(pdfP-4.5)<1e-12,"single-light power selection probability is 1");
            double back=s.lightPdf(0,{0,0,0},{0,3,0},{0,1,0},LightSampling::Uniform,&stats);
            check(back==0,"back-facing emitter has zero PDF");
            std::vector<double> probs,scratch;
            s.lightProbabilities({0,0,0},LightSampling::Uniform,probs);
            check(probs.size()==1 && std::abs(probs[0]-1.0)<1e-12,"one uniform light probability is 1");
            double selPdf=0;
            int id=s.sampleLight({0,0,0},LightSampling::Uniform,0.37,selPdf,scratch,stats);
            check(id==0 && std::abs(selPdf-1.0)<1e-12,"sampleLight selects the only emitter");
        }

        {
            Scene t;
            t.materials={{Kind::Light,{1,1,1}},{Kind::Diffuse,{.5,.5,.5}}};
            t.primitives={
                {Shape::Triangle,0,{-1,3,-1},{2,0,0},{1,0,2}},
                {Shape::Quad,1,{-2,0,2},{4,0,0},{0,0,-4}}
            };
            t.lights={0};
            t.build();
            Options opt; opt.maxDepth=2; opt.terminalNee=true;
            for(int k=0;k<256;++k) {
                Rng source(1000u+k), copy=source;
                copy.uniform();
                double r1=copy.uniform(), r2=copy.uniform();
                double root=std::sqrt(r1), a=root*(1-r2), b=root*r2;
                double xl=-1+2*a+b, zl=-1+2*b;
                double d2=xl*xl+9.0+zl*zl;
                Stats counter;
                Vec value=trace(t,Ray{{0,1,0},{0,-1,0}},source,opt,counter);
                check(counter.bounce==0 && counter.shadow==1,"one NEE shadow ray and no continuation");
                double expected=9.0/(pi*d2*d2);
                if(!(std::abs(value.x-expected)<1e-9)) {
                    std::cerr<<"emissive mesh NEE mismatch k="<<k<<" value="<<value.x
                             <<" expected="<<expected<<"\n";
                    return 1;
                }
            }
        }

        std::cout<<"emissive mesh tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"emissive mesh test failure: "<<e.what()<<"\n";
        failures=1;
    }
    std::remove("emissive_mesh_tri.rt");
    std::remove("emissive_mesh_sphere.rt");
    return failures;
}
