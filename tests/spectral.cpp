#include "rt.hpp"
#include "spectral_layout.hpp"
#include <cstdio>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>

using namespace rt;

namespace {
const char* sceneFile="test_spectral.rt";
const char* tableFile="test_spectral.txt";
const char* pairFile="test_spectral_pair.txt";
const char* room=R"(size 16 16
camera 0 1 4.3  0 1 0  0 1 0  32
material red diffuse .6 .2 .1
material teal diffuse .1 .6 .4
material grey diffuse .75 .75 .75
material lamp light 10 10 10
quad grey -1 0 1   2 0 0   0 0 -2
quad red -1 0 -1  2 0 0   0 2 0
quad red -1 0 1    0 0 -2  0 2 0
quad teal 1 0 -1  0 0 2   0 2 0
quad grey -1 2 -1 2 0 0 0 0 2
quad lamp -.5 1.98 -.5 1 0 0 0 0 1
)";
const char* data=R"(# weights include the quadrature rule
nm X Y Z teal red
410 0 .1 .8 .55 0
550 .4 .8 .1 .65 .2
620 .5 .1 0 0 .9
)";
void check(bool ok,const char* msg) { if(!ok) throw std::runtime_error(msg); }
void put(const char* path,const char* value) {
    std::ofstream out(path);
    check(bool(out<<value),"cannot write fixture");
}

void checkPaths() {
    Scene s;
    s.load(sceneFile);
    put(tableFile,data);
    s.prepareSpectral(tableFile,6);
    s.build();
    const auto& t=s.spectral;
    check(t.wavelengths==3 && t.states==21 && t.steps.size()==30,"state count with two materials");
    check(length(s.materials[3].color-Vec{9,10,9})<1e-13,"white XYZ");
    check(t.steps[t.steps[0].next+1].next==t.steps[t.steps[1].next].next,"permutation sharing");
    // Independent oracle: render each monochromatic path using the ordinary
    // (non-spectral) integrator. Share the random stream, including NEE and MIS.
    const Vec weights[]={{0,.1,.8},{.4,.8,.1},{.5,.1,0}};
    const double red[]={0,.2,.9},teal[]={.55,.65,0};
    Scene mono[3];
    for(int j=0;j<3;++j) {
        mono[j].load(sceneFile);
        mono[j].materials[0].color={red[j],red[j],red[j]};
        mono[j].materials[1].color={teal[j],teal[j],teal[j]};
        mono[j].build();
    }
    int lit=0;
    for(int i=1;i<=2048;++i) {
        Options opt;
        opt.nee=(i%3)!=0;
        opt.maxDepth=1+i%6;
        opt.terminalNee=opt.nee && (i%5)==0;
        Ray ray=cameraRay(s,2+(i*3%13),2+(i*7%13));
        auto evaluate=[&](const Scene& scene) {
            Rng rng(i);
            Stats st;
            return trace(scene,ray,rng,opt,st);
        };
        Vec sum{};
        for(int j=0;j<3;++j) sum=sum+weights[j]*evaluate(mono[j]).x;
        auto actual=evaluate(s);
        if(maxcomp(sum)>0) ++lit;
        check(length(actual-sum)<2e-12,"path differs from wavelength integration");
    }
    check(lit>500,"insufficient illuminated paths");
    bool guarded=false;
    try {
        Options opt;
        opt.maxDepth=7;
        Rng rng(1);
        Stats stats;
        trace(s,cameraRay(s,8,8),rng,opt,stats);
    } catch(const std::invalid_argument&) { guarded=true; }
    check(guarded,"must guard against a deeper trace than the table");
    s.load(sceneFile);
    check(s.spectral.steps.empty() && s.materials[0].spectralColumn==UINT32_MAX,"reload must clear table");
    put(tableFile,"nm X Y Z red teal\n550 0 1 0 0 1\n");
    s.prepareSpectral(tableFile,3);
    for(const auto& x:s.spectral.steps)
        check(std::isfinite(length(x.ratio)) && x.ratio.x==0 && x.ratio.z==0,"zero XYZ channel");
    check(s.spectral.steps[s.spectral.steps[0].next+1].ratio.y==0,"zero denominator");
    s.load(sceneFile);
    s.prepareSpectral(tableFile,1);
    check(s.spectral.steps.empty(),"depth one should never access a transition");
}

void checkPairedLights() {
    // A reflects no energy after a red bounce. B must still contribute.
    put(tableFile,"nm X Y Z teal red\n500 0 1 0 .5 0\n");
    put(pairFile,data);
    Scene a,b,paired;
    for(auto* s:{&a,&b,&paired}) s->load(sceneFile);
    a.prepareSpectral(tableFile,6);
    b.prepareSpectral(pairFile,6);
    paired.prepareSpectral(tableFile,6,pairFile);
    for(auto* s:{&a,&b,&paired}) s->build();
    check(paired.spectral.secondWavelengths==3,"paired wavelength counts");
    int onlySecond=0;
    for(int i=0;i<1024;++i) {
        Options opt;
        opt.maxDepth=1+i%6;
        opt.nee=(i%5)!=0;
        Ray ray=i%11 ? cameraRay(a,1+i%15,1+(i*7)%15)
                     : Ray{{0,1,0},{0,1,0}};
        Stats st;
        Rng r0(i),r1(i),r2(i);
        Vec second{};
        auto first=trace(paired,ray,r0,opt,st,nullptr,nullptr,&second);
        auto expectedA=trace(a,ray,r1,opt,st);
        auto expectedB=trace(b,ray,r2,opt,st);
        check(length(first-expectedA)<2e-12 && length(second-expectedB)<2e-12,
              "paired light result differs from two independent traces");
        if(length(first)==0 && length(second)>0) ++onlySecond;
    }
    check(onlySecond>100,"companion light was not exercised");
    paired.load(sceneFile);
    put(pairFile,"nm X Y Z red teal\n450 0 1 0 .1 .5\n");
    bool rejected=false;
    try { paired.prepareSpectral(tableFile,5,pairFile); }
    catch(const std::runtime_error&) { rejected=true; }
    check(rejected,"different material orders must be rejected");
}

void checkStateSharing() {
    Scene a;
    put(tableFile,"nm X Y Z teal red\n440 .1 .3 .9 .5 .5\n620 .9 .2 0 .2 .2\n");
    put(pairFile,data);
    a.load(sceneFile);
    a.prepareSpectral(tableFile,6);
    check(a.spectral.columns==1 && a.spectral.states==6,"equal tint columns should share states");
    a.load(sceneFile);
    a.prepareSpectral(tableFile,6,pairFile);
    check(a.spectral.columns==2 && a.spectral.states==21,"second spectrum must disambiguate the columns");
    a.load(sceneFile);
    a.prepareSpectral(tableFile,6,tableFile);
    check(a.spectral.columns==1,"both tables agree on shared states");

    a.load(sceneFile);
    a.materials[0].kind=Kind::Unlit;
    bool rejected=false;
    try { a.prepareSpectral(tableFile,2); }
    catch(const std::runtime_error&) { rejected=true; }
    check(rejected,"unlit spectral material must be rejected");
}

void checkStateLayout() {
    // Independent, deliberately slower count-vector oracle. Exercise every
    // transition up to each selected depth. Test capacity limits separately.
    const int sizes[]={0,64,64,32,23,16,12,10,9};
    const int largest[]={0,64,64,64,49,29,20,16,14};
    using Counts=std::array<unsigned,8>;
    for(unsigned k=1;k<=8;++k) {
        Scene scene;
        std::ostringstream source;
        source<<"nm X Y Z";
        for(unsigned j=0;j<k;++j) {
            scene.materialNames.push_back("m"+std::to_string(j));
            scene.materials.push_back({Kind::Diffuse,{.2,.4,.6}});
            source<<" "<<scene.materialNames.back();
        }
        source<<"\n500 1 1 1";
        for(unsigned j=0;j<k;++j) source<<" "<<(j+1)*.1;
        put(tableFile,source.str().c_str());
        const int depth=sizes[k];
        if(largest[k]<64) {
            bool rejected=false;
            try { scene.prepareSpectral(tableFile,largest[k]+1); }
            catch(const std::runtime_error&) { rejected=true; }
            check(rejected && !scene.spectral.maxDepth,"missing state cap");
        }
        scene.prepareSpectral(tableFile,depth);
        const auto& table=scene.spectral;
        std::vector<Counts> rows(1);
        std::map<Counts,uint32_t> ids{{Counts{},0}};
        size_t edge=0;
        for(size_t i=0;i<rows.size();++i) {
            unsigned degree=0;
            for(unsigned c:rows[i]) degree+=c;
            if(degree==unsigned(depth-1)) break;
            for(unsigned j=0;j<k;++j) {
                auto counts=rows[i];
                ++counts[j];
                auto [it,added]=ids.emplace(counts,uint32_t(rows.size()));
                if(added) rows.push_back(counts);
                const auto& step=table.steps.at(edge++);
                check(step.next==it->second*k,"inconsistent canonical transition");
                check(std::abs(step.ratio.y-.1*(j+1))<1.e-12,"incorrect product");
            }
        }
        check(rows.size()==table.states && edge==table.steps.size(),"incomplete layout");
    }
}

void checkDeepLayout() {
    auto deep=makeSpectralLayout(4,48,802);
    check(deep.states.size()==270725 && deep.children.size()==999600,"deep table size");
    for(size_t i=1;i<deep.states.size();++i) {
        auto [parent,k]=deep.states[i];
        check(parent<i && k<4 && deep.children.at(parent*4+k)==i,"deep parent identity");
    }
    bool rejected=false;
    try { (void)makeSpectralLayout(4,48,1024); }
    catch(const std::runtime_error&) { rejected=true; }
    check(rejected,"missing wavelength work limit");
}

void checkInvalid() {
    Scene s;
    s.load(sceneFile);
    for(auto bad:{"","nm X Y Z\n400 1 1 1\n","nm X Y Z red\n500 1 1 1 .4",
        "nm X Y Z red teal\n500 1 1 1 .4 .2\n500 1 1 1 .4 .2",
        "nm X Y Z red teal\n500 1 1 1 .4 1.1","nm X Y Z red teal\n500 -1 1 1 .4 .2",
        "nm X Y Z red teal\n500 1 0 1 .4 .2","nm X Y Z red teal\n500 1 1 1 .4 .2 bad",
        "nm X Y Z red red\n500 1 1 1 .4 .2","nm X Y Z red teal\n500 nan 1 1 .4 .2",
        "nm X Y Z red typo\n500 1 1 1 .4 .2","nm X Y Z red lamp\n500 1 1 1 .4 .2"}) {
        put(tableFile,bad);
        bool threw=false;
        try { s.prepareSpectral(tableFile,4); }
        catch(const std::runtime_error&) { threw=true; }
        check(threw && !s.spectral.maxDepth && s.materials[0].spectralColumn==UINT32_MAX,"invalid spectral input");
    }
    put(tableFile,data);
    s.envColor={1,1,1};
    bool rejected=false;
    try { s.prepareSpectral(tableFile,4); }
    catch(const std::runtime_error&) { rejected=true; }
    check(rejected,"ambiguous environment");
}
}

int main() {
    int result=0;
    try {
        put(sceneFile,room);
        checkPaths();
        checkPairedLights();
        checkStateSharing();
        checkStateLayout();
        checkDeepLayout();
        checkInvalid();
    } catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; result=1; }
    std::remove(sceneFile);
    std::remove(tableFile);
    std::remove(pairFile);
    return result;
}
