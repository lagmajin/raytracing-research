#include "rt.hpp"
#include <cmath>
#include <cstdio>
#include <fstream>
#include <stdexcept>
#include <string>
using namespace rt;

static void check(bool ok,const char* why) { if(!ok) throw std::runtime_error(why); }
static bool rejected(const std::string& path,const std::string& body) {
    { std::ofstream f(path); f<<body; }
    try { Scene s; s.load(path); return false; } catch(const std::exception&) { return true; }
}

int main(int argc,char** argv) {
    const std::string path="rt_scene_solids_test.rt";
    try {
        if(argc>1) {
            Scene s; s.load(argv[1]);
            check(s.primitives.size()==110,"example scene should expand to 110 primitives");
        } else {
            { std::ofstream f(path); f<<"size 16 16\ncamera 0 1 5 0 0 0 0 1 0 40\n"
                "material boxmat diffuse .7 .2 .1\nmaterial cylmat diffuse .1 .3 .8\n"
                "box boxmat 0 0 0 2 2 2\ncylinder cylmat 0 0 0 1 2 8\n"; }
            Scene s; s.load(path);
            check(s.primitives.size()==44,"box plus capped cylinder triangle count");
            for(size_t i=0;i<s.primitives.size();++i) {
                const auto& p=s.primitives[i];
                check(p.shape==Shape::Triangle,"solids expand to triangles");
                check(p.material==(i<12?0:1),"expanded triangles preserve material");
                check(length(cross(p.u,p.v))>1e-10,"expanded triangles have area");
            }
            // Box outward normals, in face order: -Z,+Z,-Y,+Y,-X,+X.
            const Vec expected[6]={{0,0,-1},{0,0,1},{0,-1,0},{0,1,0},{-1,0,0},{1,0,0}};
            for(int face=0;face<6;++face)
                check(dot(unit(cross(s.primitives[size_t(face*2)].u,s.primitives[size_t(face*2)].v)),expected[face])>.999,
                      "box face winding must point outward");
            const auto& b0=s.primitives[0]; const auto& b1=s.primitives[1];
            check(b0.uv0==std::array<double,2>{0,0} && b0.uvU==std::array<double,2>{1,0} &&
                  b0.uvV==std::array<double,2>{1,1} && b1.uv0==std::array<double,2>{0,0} &&
                  b1.uvU==std::array<double,2>{1,1} && b1.uvV==std::array<double,2>{0,1},
                  "each box face maps both triangles continuously over its UV square");
            // Cylinder starts with its side, then bottom and top cap triangles.
            auto& side=s.primitives[12];
            check(cross(side.u,side.v).x>0,"cylinder side winding points outward at +X");
            check(cross(s.primitives[14].u,s.primitives[14].v).y<0,"bottom cap points down");
            check(cross(s.primitives[15].u,s.primitives[15].v).y>0,"top cap points up");
            check(s.primitives[12].uv0[0]==0 && s.primitives[12].uvV[0]>.12,
                  "cylinder side has wrapped longitudinal UVs");
            const auto& seamStart=s.primitives[12].p;
            Vec seamEnd=s.primitives[40].p+s.primitives[40].v;
            check(seamStart.x==seamEnd.x && seamStart.y==seamEnd.y && seamStart.z==seamEnd.z,
                  "cylinder final side endpoint exactly reuses the first position");
            check(s.primitives[12].uv0[0]==0 &&
                  s.primitives[40].uv0[0]+s.primitives[40].uvV[0]==1,
                  "cylinder seam shares position while its UV is 0 versus 1");
            check(rejected(path,"size 8 8\ncamera 0 0 2 0 0 0 0 1 0 40\nmaterial m diffuse .5 .5 .5\nbox m 0 0 0 1 0 1\n"),
                  "nonpositive box extent rejected");
            check(rejected(path,"size 8 8\ncamera 0 0 2 0 0 0 0 1 0 40\nmaterial m diffuse .5 .5 .5\ncylinder m 0 0 0 1 2 2\n"),
                  "too few cylinder segments rejected");
            check(rejected(path,"size 8 8\ncamera 0 0 2 0 0 0 0 1 0 40\nmaterial m diffuse .5 .5 .5\nbox m 1e20 0 0 1 1 1\n"),
                  "box too small to survive center precision rejected");
            check(rejected(path,"size 8 8\ncamera 0 0 2 0 0 0 0 1 0 40\nmaterial m diffuse .5 .5 .5\ncylinder m 1e20 0 0 1 2 8\n"),
                  "cylinder too small to survive center precision rejected");
        }
        if(argc==1) std::remove(path.c_str());
        return 0;
    } catch(const std::exception& e) {
        if(argc==1) std::remove(path.c_str());
        std::fprintf(stderr,"scene_solids: %s\n",e.what());
        return 1;
    }
}
