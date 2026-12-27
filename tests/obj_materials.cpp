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
static void writeText(const std::string& path,const std::string& content) {
    std::ofstream out(path);
    if(!out) throw std::runtime_error("cannot write "+path);
    out<<content;
}

int main() {
    const std::string obj="obj_materials_multi.obj";
    const std::string rt="obj_materials_scene.rt";
    int failures=0;
    try {
        writeText(obj,
            "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
            "v 2 0 0\nv 3 0 0\nv 2 1 0\n"
            "v 4 0 0\nv 5 0 0\nv 4 1 0\n"
            "usemtl red\nf 1 2 3\n"
            "usemtl lamp\nf 4 5 6\n"
            "usemtl ghost\nf 7 8 9\n");
        writeText(rt,
            "size 8 8\ncamera 0 0 5 0 0 0 0 1 0 40\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "material red diffuse 0.65 0.08 0.06\n"
            "material lamp light 1 1 1\n"
            "obj white "+obj+"\n");

        Scene s;
        s.load(rt);
        check(s.primitives.size()==3,"three OBJ triangles loaded");
        for(const Primitive& p:s.primitives)
            check(p.shape==Shape::Triangle,"all OBJ faces are triangles");

        check(s.primitives[0].material==1,"red usemtl group uses the red material");
        check(s.primitives[1].material==2,"lamp usemtl group uses the light material");
        check(s.primitives[2].material==0,"unknown usemtl falls back to the obj default material");

        check(s.materials[s.primitives[0].material].kind==Kind::Diffuse,"red group is diffuse");
        check(s.materials[s.primitives[1].material].kind==Kind::Light,"lamp group is emissive");
        check(s.materials[s.primitives[2].material].kind==Kind::Diffuse,"fallback group is diffuse");

        check(s.lights.size()==1,"only the emissive group registers a light");
        check(s.lights[0]==1,"the lamp triangle is the registered light primitive");

        s.build();
        check(s.lightInfo.size()==1,"one prepared emitter");
        check(std::abs(s.lightInfo[0].power-0.5)<1e-12,"emissive triangle power is area times luminance");
        check(s.lightIndices[1]==0,"lamp triangle maps to light index 0");
        check(s.lightIndices[0]<0 && s.lightIndices[2]<0,"non-emissive triangles have no light index");
        check(s.lightPowers.size()==1 && std::abs(s.lightPowers[0]-1.0)<1e-12,
              "single mesh emitter normalizes selection power");

        {
            std::ofstream map("obj_shared.pfm",std::ios::binary);
            const float white[3]={1,1,1};
            map<<"PF\n1 1\n-1\n";
            map.write(reinterpret_cast<const char*>(white),sizeof(white));
        }
        writeText(rt,"size 8 8\ncamera 0 0 5 0 0 0 0 1 0 40\n"
                     "material a light 1 1 1\nmaterial b light 2 2 2\n"
                     "albedo-map a obj_shared.pfm\nalbedo-map b obj_shared.pfm\n"
                     "surface-detail a panorama\nsurface-detail b panorama\n"
                     "quad a 0 0 0 1 0 0 0 1 0\nquad b 1 0 0 1 0 0 0 1 0\n");
        s.load(rt);
        check(s.materialAlbedoMaps.size()==1,"shared window panorama loaded once");
        check(s.emissionRadiance(0,{0,0,1}).x==1 && s.emissionRadiance(1,{0,0,1}).x==2,
              "shared panorama preserves distinct emitter colors");
        std::cout<<"obj materials tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"obj materials test failure: "<<e.what()<<"\n";
        failures=1;
    }
    std::remove("obj_shared.pfm");
    std::remove(obj.c_str());
    std::remove(rt.c_str());
    return failures;
}
