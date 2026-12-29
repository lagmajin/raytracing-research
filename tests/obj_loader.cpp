#include "rt.hpp"
#include "../src/cloth_walk.hpp"
#include "../src/cloth_slots.hpp"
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

static void checkClothWalk() {
    ClothSlots slots(1025);
    auto empty=slots.bytes();
    slots.set(255,0);
    slots.set(256,17);
    slots.set(1024,9);
    slots.set(256,3);
    check(slots.at(255)==0 && slots.at(256)==3 && slots.at(1024)==9,"cloth remap after reordering");
    check(slots.bytes()==empty+3*256*sizeof(uint32_t),"allocate only occupied cloth pages");
    for(int id:{254,512}) {
        bool missing=false;
        try { slots.at(id); } catch(const std::out_of_range&) { missing=true; }
        check(missing,"missing cloth slot must not alias face zero");
    }
    Scene scene;
    scene.materials.resize(1);
    scene.materials[0].detail=18;
    auto triangle=[&](Vec a,Vec b,Vec c) {
        Primitive p{};
        p.shape=Shape::Triangle;
        p.p=a; p.u=b-a; p.v=c-a;
        scene.primitives.push_back(p);
    };
    // A common axis certifies a missing rear face. Opposing normals or
    // ill-conditioned triangles must fall back to tracing.
    triangle({0,0,0},{1,0,0},{0,1,0});
    classifyCloth(scene);
    check(scene.clothNormalMask[0]!=0,"single sheet has no reverse normal");
    triangle({0,0,1},{0,1,1},{1,0,1});
    classifyCloth(scene);
    check(scene.clothNormalMask[0]==0,"opposed surfaces require a ray");
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31,"remote opposing surface");
    scene.primitives[1].p.z=.010;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31 && scene.clothRearMM.at(1)==31,"outward rays diverge");
    scene.primitives[1].p.z=-.010;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==9 && scene.clothRearMM.at(1)==9,"rounded down slab separation");
    scene.primitives[1].p.z=-.0005;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==0,"submillimetre gap must trace");
    scene.primitives.clear();
    triangle({0,0,0},{1,0,0},{0,1,0});
    triangle({-.006,-.008,0},{-.006,-1,0},{-1,-.008,0});
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31,"normal ray cannot bridge a lateral gap");
    scene.primitives[1].p={-.00004,-.00004,0};
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==0,"position guard applies before division");
    scene.primitives.clear();
    triangle({0,0,0},{1,0,0},{0,1,0});
    triangle({1,1,-.003},{1,.01,-.003},{.01,1,-.003});
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31,"projected triangles miss across diagonal");
    scene.primitives[0].shape=Shape::Quad;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==2,"projected quad includes the fourth corner");
    scene.primitives.clear();
    // Shift a narrow tilted patch by 10 mm along its negative normal.
    triangle({0,0,0},{.0008,0,.0006},{0,1,0});
    triangle({.006,0,-.008},{.006,1,-.008},{.0068,0,-.0074});
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==9,"reachable tilted patch must remain traceable");
    scene.primitives.clear();
    triangle({0,0,0},{1,0,1},{0,1,0});
    triangle({0,0,.014},{0,1,.014},{1,0,1.014});
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31 && scene.clothRearMM.at(1)==31,"tilted planes face away");
    scene.primitives[1].p.z=-.014;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==9 && scene.clothRearMM.at(1)==9,"tilted overlapping boxes");
    scene.primitives[1].u.z=.028;
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==0,"straddling target cannot certify separation");
    scene.primitives.clear();
    triangle({0,0,0},{1,0,0},{0,1,0});
    triangle({0,0,-.015},{0,1,-.006},{1,0,-.006});
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==5,"triangle projection excludes fourth corner");
    check(scene.clothRearMM.at(1)==5,"reverse projection uses the opposing plane");
    scene.primitives[1].shape=Shape::Quad;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==5,"quad crosses plane outside source triangle");
    scene.primitives[0].shape=Shape::Quad;
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==0,"overlapping quads cross at fourth corner");
    scene.primitives[1].u={0,1,0};
    scene.primitives[1].v={0,0,-1};
    classifyCloth(scene);
    boundClothRear(scene);
    check(scene.clothRearMM.at(0)==31,"perpendicular wall cannot transmit");
    scene.primitives.clear();
    triangle({0,0,0},{1,0,0},{1,1e-5,0});
    classifyCloth(scene);
    check(scene.clothNormalMask[0]==0,"skinny faces require a ray");
    scene.primitives.clear();
    // Unfold the path across a thirty degree hinge, then walk it back.
    Vec a{0,-1,0}, b{0,1,0}, tip{std::sqrt(.75),0,.5};
    triangle(a,b,{-1,0,0});
    triangle(b,a,tip);
    buildClothEdges(scene);
    int face=0;
    Vec point{-.25,0,0};
    walkCloth(scene,point,face,{.25,0,0});
    check(face==1 && nearVec(point,tip*.25),"cloth hinge rotation");
    walkCloth(scene,point,face,tip*(-.25));
    check(face==0 && nearVec(point,{-.25,0,0}),"cloth reverse rotation");
    scene.primitives[1].v=Vec{0,0,1}-b;
    buildClothEdges(scene);
    check(scene.clothEdges.empty(),"default excludes right angle");
    scene.materials[0].clothFoldDegrees=90;
    buildClothEdges(scene);
    walkCloth(scene,point,face,{.25,0,0});
    check(face==1 && nearVec(point,{0,0,.25}),"right angle cloth walk");
    walkCloth(scene,point,face,{0,0,-.25});
    check(face==0 && nearVec(point,{-.25,0,0}),"right angle return");
    scene.materials[0].clothFoldDegrees=0;
    scene.primitives.clear();
    // Same total 60 degree bend, split across two hinges.
    Vec y{0,1,0}, mid=tip*.25, last{.5,0,std::sqrt(.75)};
    Vec left{-1,0,0};
    for(Vec right:{Vec{},mid,mid+last}) {
        triangle(left-y,right-y,left+y);
        triangle(left+y,right-y,right+y);
        left=right;
    }
    buildClothEdges(scene);
    face=1; point={-.25,0,0};
    ClothFrame original{{0,0,1},{1,0,0}}, frame=original;
    scene.materials[0].clothTurnDegrees=50;
    walkCloth(scene,point,face,{.5,0,0},&frame);
    check(face==1 && nearVec(point,{-.25,0,0}),"turn limit rolls back two hinges");
    check(nearVec(frame.n,original.n) && nearVec(frame.t,original.t),"blocked walk preserves frame");
    scene.materials[0].clothTurnDegrees=60;
    walkCloth(scene,point,face,{.5,0,0},&frame);
    check(face==4 && nearVec(point,mid+last*.25),"turn limit includes exact endpoint angle");
    check(nearVec(frame.t,last) && nearVec(frame.n,cross(last,y)) &&
          nearVec(frame.from(original,y),y),"frame follows both hinges");
    Vec view=unit(Vec{.3,.4,-1});
    check(nearVec(original.from(frame,frame.from(original,view)),view),"frame rotation round trip");
    scene.materials[0].clothTurnDegrees=0;
    face=0;

    scene.primitives.clear();
    for(int i=0;i<26;++i) {
        Vec p{double(i),0,0}, x{1,0,0}, y{0,1,0};
        triangle(p,p+x,p+y);
        triangle(p+y,p+x,p+x+y);
    }
    buildClothEdges(scene);
    Vec start{.2,.25,0};
    point=start;
    walkCloth(scene,point,face,{24.2,.25,0});
    check(face==48 && nearVec(point,{24.2,.25,0}),"cloth 48-edge endpoint");
    face=0; point=start;
    walkCloth(scene,point,face,{24.9,.25,0});
    check(face==0 && nearVec(point,start),"cloth over-budget rollback");
    scene.clothWalkEdges=49;
    walkCloth(scene,point,face,{24.9,.25,0});
    check(face==49 && nearVec(point,{24.9,.25,0}),"cloth configurable endpoint");

    scene.autoClothWalk=true;
    resolveClothWalkLimits(scene);
    check(scene.clothWalkLimit(0)==48,"coarse cloth should retain its default");
    scene.materials.resize(2);
    scene.materials[1].detail=18;
    for(int m=0;m<2;++m) {
        double width=m==0 ? .00001 : .00008;
        double y=2.+m;
        for(int i=0;i<100;++i) {
            Vec p{i*width,y,0}, x{width,0,0}, z{0,.08,0};
            triangle(p,p+x,p+z);
            scene.primitives.back().material=m;
            triangle(p+z,p+x,p+x+z);
            scene.primitives.back().material=m;
        }
    }
    buildClothEdges(scene);
    resolveClothWalkLimits(scene);
    check(scene.clothWalkLimit(0)==256,"fine island not diluted by coarse cloth");
    check(scene.clothWalkLimit(1)==160,"independent material density");
    // Extend the 8 mm sheet with a much wider connected pair of faces.
    triangle({.008,3,0},{.1,3,0},{.008,3.08,0});
    scene.primitives.back().material=1;
    triangle({.008,3.08,0},{.1,3,0},{.1,3.08,0});
    scene.primitives.back().material=1;
    buildClothEdges(scene);
    check(scene.clothEdges.at(int(scene.primitives.size())-2)[1]!=0,"coarse extension shares an edge");
    resolveClothWalkLimits(scene);
    check(scene.clothWalkLimit(1)==160,"connected coarse extension cannot dilute dense patch");
    // A short dense run at the same resolution should not raise the
    // budget for an otherwise coarse connected sheet.
    scene.primitives.clear();
    for(int i=0;i<25;++i) {
        Vec p{i*.00008,0,0}, x{i==24 ? .1 : .00008,0,0}, y{0,.08,0};
        triangle(p,p+x,p+y);
        triangle(p+y,p+x,p+x+y);
    }
    buildClothEdges(scene);
    resolveClothWalkLimits(scene);
    check(scene.clothWalkLimit(0)==48,"48 fine faces do not promote a coarse sheet");
    scene.autoClothWalk=false;
    scene.clothWalkEdges=12;
    resolveClothWalkLimits(scene);
    check(scene.clothWalkLimit(0)==12 && scene.clothWalkLimit(1)==12,"fixed override");
}

int main() {
    const std::string obj="rt_obj_loader_test.obj";
    const std::string rt="rt_obj_loader_test.rt";
    const std::string errObj="rt_obj_loader_bad.obj";
    int failures=0;
    try {
        checkClothWalk();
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

        // The OBJ instance syntax is a row-major 3x4 affine matrix, with
        // translation in the fourth column. Check nonuniform and reflected
        // transforms as well as the inverse-transpose normal transform.
        const std::string transformObj="rt_obj_transform_test.obj";
        const std::string transformRt="rt_obj_transform_test.rt";
        writeText(transformObj,
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 1 1 0\nf 1//1 2//1 3//1\n");
        writeText(transformRt,
            "size 8 8\ncamera 0 0 10 0 0 0 0 1 0 40\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "obj white "+transformObj+" 1 0 0 7 0 1 0 8 0 0 1 9\n"
            "obj white "+transformObj+" -2 0 0 3 0 1 0 4 0 0 .5 5\n"
            "obj white "+transformObj+" 0 -2 0 3 1 0 0 4 0 0 .5 5\n");
        Scene transformed;
        transformed.load(transformRt);
        check(transformed.primitives.size()==3,"all OBJ instances loaded");
        const Primitive& translated=transformed.primitives[0];
        check(nearVec(translated.p,{7,8,9}) && nearVec(translated.u,{1,0,0}) && nearVec(translated.v,{0,1,0}),
              "row-major OBJ translation");
        const Primitive& reflected=transformed.primitives[1];
        check(nearVec(reflected.p,{3,4,5}) && nearVec(reflected.u,{-2,0,0}) && nearVec(reflected.v,{0,1,0}),
              "row-major OBJ reflected nonuniform scale");
        check(reflected.hasNormals && nearVec(reflected.normal0,{-1/std::sqrt(5.0),2/std::sqrt(5.0),0}),
              "OBJ normals use inverse transpose for reflected nonuniform scale");
        const Primitive& rotated=transformed.primitives[2];
        check(nearVec(rotated.p,{3,4,5}) && nearVec(rotated.u,{0,1,0}) && nearVec(rotated.v,{-2,0,0}),
              "row-major OBJ off-diagonal coefficients");
        check(rotated.hasNormals && nearVec(rotated.normal0,{-1/std::sqrt(5.0),2/std::sqrt(5.0),0}),
              "OBJ normals use inverse transpose for rotation and nonuniform scale");
        std::remove(transformObj.c_str());
        std::remove(transformRt.c_str());

        // Split a numeric record across a block and leave the last face unterminated.
        {
            std::ofstream data(errObj,std::ios::binary);
            data<<"#"<<std::string(256*1024-6,' ')<<"\nv +1.0e0 0 0\r\n"
                <<"v 0 1 0\nv 0 0 0\nvn 0 0 +1\nvt .2 .5\n"
                <<"f\t-3/-1/-1 +2/1/+1 3/1/1#end";
            data.close();
            writeText("rt_obj_err_badref.rt","size 8 8\ncamera 0 0 5 0 0 0 0 1 0 40\nmaterial m diffuse 1 1 1\nobj m "+errObj+"\n");
            Scene split;
            split.load("rt_obj_err_badref.rt");
            const auto& face=split.primitives.at(0);
            check(face.hasNormals && nearVec(face.p,{1,0,0}) && face.uv0[0]==.2,"split OBJ tokens");
            for(auto token:{"0","+-1","1/2/1","1//9","1/1/1/1","9223372036854775808"}) {
                writeText(errObj,"v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 1\nvn 0 0 1\nf 1 2 "+std::string(token)+"\n");
                check(loadThrows("rt_obj_err_badref.rt","size 8 8\ncamera 0 0 5 0 0 0 0 1 0 40\nmaterial m diffuse 1 1 1\nobj m "+errObj+"\n"),
                      "invalid OBJ corner");
            }
        }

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

        // A multi-block file above the parallel threshold. Padding uses
        // legal trailing whitespace. The final face has no newline.
        {
            std::string mesh="v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 0 2\nvt 0 0\nvt 1 0\nvt 0 1\n";
            const std::string face="f -3/1/1 -2/2/1 -1/3/1"+std::string(200,' ')+"\n";
            for(int i=0;i<20000;++i) mesh+=i%4096==0 ? "f 1 1 2\n" : face;
            const auto sceneText="size 8 8\ncamera 0 0 5 0 0 0 0 1 0 40\n"
                "material lamp light 1 1 1\nobj lamp "+errObj+" 1 0 0 1 0 1 0 0 0 0 1 0\n";
            writeText("rt_obj_err_badref.rt",sceneText);
            auto verify=[&](const std::string& data) {
                writeText(errObj,data);
                Scene loaded;
                loaded.load("rt_obj_err_badref.rt");
                check(loaded.primitives.size()==19996 && loaded.lights.size()==19996,"OBJ stable compaction");
                const auto& head=loaded.primitives.front();
                check(head.hasNormals && head.normal0.z==1 && head.uvU[0]==1 && head.uvV[1]==1,"OBJ attributes");
                check(nearVec(head.p,{1,0,0}) && nearVec(loaded.primitives.back().p,{2,0,0}),"OBJ face order");
                for(size_t i=0;i<loaded.lights.size();++i)
                    check(loaded.lights[i]==int(i),"OBJ light numbering");
            };
            verify(mesh+"f 2 3 1");
            verify(mesh+"f 2 3 1"+std::string(260,' ')); // delta overflow fallback
            writeText(errObj,mesh+"f 2 3 9");
            try {
                Scene bad; bad.load("rt_obj_err_badref.rt");
                check(false,"accepted invalid parallel face");
            } catch(const std::runtime_error& e) {
                check(std::string(e.what()).find(errObj+":20008:")!=std::string::npos,"OBJ fallback lost source row");
            }
        }
        // Studio layout: material changes, interleaved positions and UVs,
        // CRLF on Windows, ordered emission and late failure rollback.
        {
            std::string mesh;
            for(int i=0;i<13000;++i) {
                mesh+=i%2 ? "usemtl lamp\n" : "usemtl matte\n";
                mesh+="v 0 0 0\nvt 0 0\nv 1 0 0\nvt 1 0\nv 0 1 0\nvt 0 1\nf";
                for(int j=1;j<=3;++j) {
                    auto n=std::to_string(3*i+j);
                    mesh+=" "+n+"/"+n;
                }
                mesh+="\n";
            }
            const std::string text="size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\n"
                "material matte diffuse .5 .5 .5\nmaterial lamp light 1 1 1\nobj matte "+errObj+"\n";
            writeText(errObj,mesh);
            writeText("rt_obj_err_badref.rt",text);
            Scene loaded;
            loaded.load("rt_obj_err_badref.rt");
            check(loaded.primitives.size()==13000 && loaded.lights.size()==6500,"studio OBJ counts");
            for(size_t i=0;i<6500;++i) {
                const auto& p=loaded.primitives[i*2];
                check(loaded.lights[i]==int(i*2+1) && p.uvU[0]==1 && p.uvV[1]==1,"studio order and UV");
            }
            mesh.replace(mesh.rfind("39000"),5,"99999");
            writeText(errObj,mesh);
            check(loadThrows("rt_obj_err_badref.rt",text),"studio late UV reference");
        }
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
