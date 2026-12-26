#include "rt.hpp"
#include "../src/texture_io.hpp"
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
using namespace rt;

static void require(bool ok,const char* message) {
    if(!ok) throw std::runtime_error(message);
}
static bool nearVec(Vec a,Vec b,double eps=1e-9) { return length(a-b)<eps; }
static void writeText(const std::string& path,const std::string& content) {
    std::ofstream out(path);
    if(!out) throw std::runtime_error("cannot write "+path);
    out<<content;
}

int main() {
    int failures=0;
    try {
        {
            Scene s;
            s.materials={{Kind::Diffuse,{.5,.5,.5}}};
            s.primitives={{Shape::Quad,0,{-2,0,2},{4,0,0},{0,0,-4}}};
            s.envColor={0.6,0.7,0.9};
            s.build();
            Options opt; opt.maxDepth=2;

            Stats bgStats; Rng bgRng(1);
            Vec bg=trace(s,Ray{{0,1,0},{0,1,0}},bgRng,opt,bgStats);
            require(nearVec(bg,{0.6,0.7,0.9},1e-12),"primary miss returns the environment color");

            for(int k=0;k<64;++k) {
                Stats st; Rng rng(200u+k);
                Vec v=trace(s,Ray{{0,1,0},{0,-1,0}},rng,opt,st);
                require(st.shadow==0 && st.bounce==1,"env-only lighting escapes via BSDF without shadow rays");
                require(std::abs(v.x-0.30)<1e-9 && std::abs(v.y-0.35)<1e-9 && std::abs(v.z-0.45)<1e-9,
                        "diffuse environment irradiance is albedo times radiance");
            }
        }

        {
            Scene t;
            t.materials={{Kind::Diffuse,{.5,.5,.5}}};
            t.primitives={
                {Shape::Quad,0,{-2,0,2},{4,0,0},{0,0,-4}},
                {Shape::Quad,0,{-2,3,-2},{4,0,0},{0,0,4}},
                {Shape::Quad,0,{-2,0,-2},{4,0,0},{0,3,0}},
                {Shape::Quad,0,{-2,0,2},{4,0,0},{0,3,0}},
                {Shape::Quad,0,{-2,0,2},{0,0,-4},{0,3,0}},
                {Shape::Quad,0,{2,0,-2},{0,0,4},{0,3,0}}
            };
            t.envColor={0.6,0.7,0.9};
            t.build();
            Options opt; opt.maxDepth=2;
            for(int k=0;k<64;++k) {
                Stats st; Rng rng(400u+k);
                Vec v=trace(t,Ray{{0,1,0},{0,-1,0}},rng,opt,st);
                require(st.shadow==0 && st.bounce==1,"enclosed box uses one diffuse bounce");
                require(nearVec(v,{0,0,0},1e-12),"occluders block the environment (no leak through geometry)");
            }
        }

        const std::string envRt="environment_const.rt";
        writeText(envRt,
            "size 8 8\ncamera 0 1 4.3 0 1 0 0 1 0 32\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "quad white -2 0 2 4 0 0 0 0 -4\n"
            "env 0.2 0.3 0.4\n");
        {
            Scene s; s.load(envRt);
            require(s.hasEnv(),"env command enables the environment");
            require(nearVec(s.envRadiance({1,2,3}),{0.2,0.3,0.4},1e-12),"constant environment radiance");
        }

        const std::string mapFile="environment_map.pfm";
        const std::string mapRt="environment_map.rt";
        {
            std::vector<Vec> pixels(2);
            pixels[0]={1,0,0};
            pixels[1]={0,0,1};
            writePfm(mapFile,1,2,pixels);
        }
        writeText(mapRt,
            "size 8 8\ncamera 0 1 4.3 0 1 0 0 1 0 32\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "quad white -2 0 2 4 0 0 0 0 -4\n"
            "envmap "+mapFile+" 1\n");
        {
            Scene s; s.load(mapRt);
            require(s.hasEnv(),"envmap command enables the environment");
            Vec up=s.envRadiance({0.3,0.9,0.2});
            Vec down=s.envRadiance({0.3,-0.9,0.2});
            require(up.x>0.9 && up.z<0.1,"top half of the equirectangular map is red");
            require(down.z>0.9 && down.x<0.1,"bottom half of the equirectangular map is blue (PFM flip)");
        }

        {
            std::ofstream out("environment_crlf.pfm",std::ios::binary);
            out<<"PF\r\n1 1\r\n-2.0\r\n";
            float rgb[3]={.125f,.25f,.5f};
            out.write(reinterpret_cast<const char*>(rgb),sizeof(rgb));
        }
        {
            std::vector<Vec> pixels; int width=0,height=0; double scale=0;
            require(readPfm("environment_crlf.pfm",pixels,width,height,scale),"CRLF PFM loads");
            require(width==1 && height==1 && nearVec(pixels[0],{.25,.5,1}),"CRLF and scale preserve pixel alignment");
        }
        {
            std::ofstream out("environment_large.pfm",std::ios::binary);
            out<<"PF\n2147483647 2147483647\n-1\n";
        }
        {
            std::vector<Vec> pixels; int width=0,height=0; double scale=0;
            require(!readPfm("environment_large.pfm",pixels,width,height,scale),"oversized PFM is rejected");
        }
        std::cout<<"environment tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"environment test failure: "<<e.what()<<"\n";
        failures=1;
    }
    std::remove("environment_const.rt");
    std::remove("environment_map.rt");
    std::remove("environment_map.pfm");
    std::remove("environment_crlf.pfm");
    std::remove("environment_large.pfm");
    return failures;
}
