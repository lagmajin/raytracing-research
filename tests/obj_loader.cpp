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
static bool nearVec(Vec a,Vec b) { return length(a-b)<1e-9; }
static void writeText(const std::string& path,const std::string& content) {
    std::ofstream out(path);
    if(!out) throw std::runtime_error("cannot write "+path);
    out<<content;
}
// Loads an .rt snippet and reports whether Scene::load rejected it.
static bool loadThrows(const std::string& rtPath,const std::string& content) {
    writeText(rtPath,content);
    try { Scene scene; scene.load(rtPath); return false; }
    catch(const std::exception&) { return true; }
}

int main() {
    const std::string obj="rt_obj_loader_test.obj";
    const std::string rt="rt_obj_loader_test.rt";
    const std::string errObj="rt_obj_loader_bad.obj";
    int failures=0;
    try {
        // Successful load: comments, ignored MTL keywords, slash/relative
        // indices, a triangle, and a quad fanned into two triangles.
        writeText(obj,
            "# sample mesh\n"
            "mtllib foo.mtl\n"
            "o Mesh\n"
            "v 0 0 0\n"
            "v 1 0 0\n"
            "v 0 1 0\n"
            "v 1 1 0\n"
            "vn 0 0 1\n"
            "vt 0 0\n"
            "g group\n"
            "usemtl ignored\n"
            "f 1/1/1 2/1/1 3//1\n"
            "f -4 -3 -1 -2\n");
        writeText(rt,
            "size 32 32\n"
            "camera 0 0 5  0 0 0  0 1 0  40\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "material red diffuse 0.65 0.08 0.06\n"
            "sphere white 0 0 0 0.5\n"
            "obj red "+obj+"\n");

        Scene scene;
        scene.load(rt);
        check(scene.primitives.size()==4,"expected sphere plus three OBJ triangles");
        check(scene.primitives[0].shape==Shape::Sphere,"sphere stays first");
        for(size_t i=1;i<scene.primitives.size();++i) {
            const Primitive& p=scene.primitives[i];
            check(p.shape==Shape::Triangle,"OBJ entry must be a triangle");
            check(p.material==1,"OBJ must use the named red material");
        }
        // f 1 2 3 -> p=v1, u=v2-v1, v=v3-v1.
        const Primitive& t0=scene.primitives[1];
        check(nearVec(t0.p,{0,0,0}) && nearVec(t0.u,{1,0,0}) && nearVec(t0.v,{0,1,0}),
              "first OBJ triangle vertices");
        // f -4 -3 -1 -2 resolves to 1 2 4 3; fan -> (1,2,4),(1,4,3).
        const Primitive& t1=scene.primitives[2];
        check(nearVec(t1.p,{0,0,0}) && nearVec(t1.u,{1,0,0}) && nearVec(t1.v,{1,1,0}),
              "quad fan triangle 1 / negative indices");
        const Primitive& t2=scene.primitives[3];
        check(nearVec(t2.p,{0,0,0}) && nearVec(t2.u,{1,1,0}) && nearVec(t2.v,{0,1,0}),
              "quad fan triangle 2 / negative indices");

        // Error paths.
        check(loadThrows("rt_obj_err_material.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\nobj missing "+obj+"\n"),
            "unknown OBJ material must fail");
        {
            const std::string lightRt="rt_obj_light_ok.rt";
            writeText(lightRt,
                "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
                "material lamp light 1 1 1\nobj lamp "+obj+"\n");
            Scene lit;
            lit.load(lightRt);
            check(lit.primitives.size()==3,"emissive OBJ keeps three triangles");
            check(lit.lights.size()==3,"emissive OBJ registers one light per triangle");
            for(int id:lit.lights) {
                const Primitive& lp=lit.primitives[id];
                check(lp.shape==Shape::Triangle,"emissive OBJ light is a triangle");
                check(lit.materials[lp.material].kind==Kind::Light,"emissive OBJ light uses the light material");
            }
            lit.build();
            check(lit.lightInfo.size()==3,"mesh emitters prepare light info");
            double powerSum=0;
            for(double p:lit.lightPowers) powerSum+=p;
            check(std::abs(powerSum-1.0)<1e-12,"mesh emitter selection powers normalize");
            std::remove(lightRt.c_str());
        }
        check(loadThrows("rt_obj_err_missing_file.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
            "material white diffuse 0.8 0.8 0.8\nobj white no_such_obj_file.obj\n"),
            "missing OBJ file must fail");
        writeText(errObj,
            "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
            "f 1 2 99\n");
        check(loadThrows("rt_obj_err_badref.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
            "material white diffuse 0.8 0.8 0.8\nobj white "+errObj+"\n"),
            "out-of-range face reference must fail");

        std::cout<<"obj_loader tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"obj_loader test failure: "<<e.what()<<"\n";
        failures=1;
    }
    std::remove(obj.c_str());
    std::remove(rt.c_str());
    std::remove(errObj.c_str());
    std::remove("rt_obj_err_material.rt");
    std::remove("rt_obj_err_light.rt");
    std::remove("rt_obj_err_missing_file.rt");
    std::remove("rt_obj_err_badref.rt");
    return failures;
}
