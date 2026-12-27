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
        Scene s;
        s.width=64; s.height=64;
        s.eye={0,1,4.3}; s.target={0,1,0}; s.up={0,1,0}; s.fov=32;
        s.focusDistance=4.3; s.aperture=0.1;
        const double cx=32.0, cy=32.0;

        // Aperture zero keeps the exact pinhole path even with lens samples.
        Scene pin=s; pin.aperture=0;
        CameraFrame fp=makeCameraFrame(pin);
        Ray pDef=cameraRay(fp,cx,cy);
        Ray pSampled=cameraRay(fp,cx,cy,0.3,0.7);
        check(nearVec(pDef.o,pSampled.o) && nearVec(pDef.d,pSampled.d),
              "pinhole must ignore lens samples");

        CameraFrame f=makeCameraFrame(s);
        check(std::abs(f.focalDistance-4.3)<1e-9,"explicit focal distance");
        Ray pinDof=cameraRay(f,cx,cy); // default lensU/lensV = -1 -> pinhole

        // Zero-radius lens sample is the lens centre, i.e. the pinhole ray.
        Ray centre=cameraRay(f,cx,cy,0.0,0.0);
        check(nearVec(centre.o,s.eye),"centre lens sample origin at eye");
        check(nearVec(centre.d,pinDof.d),"centre lens sample direction equals pinhole");

        // Every disk sample starts on the lens disk and converges to one Q.
        Vec d0=pinDof.d;
        double tFocus=f.focalDistance/dot(d0,f.forward);
        Vec Q=pinDof.o+d0*tFocus;
        const double samples[][2]={{1.0,0.0},{1.0,0.25},{0.5,0.5},{0.25,0.75},{1.0,0.9}};
        for(const auto& lv:samples) {
            double lensU=lv[0], lensV=lv[1];
            Ray r=cameraRay(f,cx,cy,lensU,lensV);
            double lensRadius=s.aperture*std::sqrt(lensU);
            check(std::abs(length(r.o-s.eye)-lensRadius)<1e-9,"lens disk radius");
            double tHit=length(Q-r.o);
            Vec hit=r.o+r.d*tHit;
            check(length(hit-Q)<1e-8,"thin lens converges on focal point");
        }

        // focusDistance 0 auto-focuses on the target distance.
        Scene autoFocus=s; autoFocus.focusDistance=0;
        CameraFrame fa=makeCameraFrame(autoFocus);
        check(std::abs(fa.focalDistance-length(s.target-s.eye))<1e-9,"auto focus to target");

        CameraFrame square=f;
        square.apertureBlades=4;
        double limit=f.aperture/std::sqrt(2.);
        for(int i=0;i<100;i++) {
            Ray ray=cameraRay(square,cx,cy,1.,i*.01);
            Vec offset=ray.o-s.eye;
            double edge=std::max(std::abs(dot(offset,f.right)),std::abs(dot(offset,f.up)));
            check(std::abs(edge-limit)<1e-10,"square aperture edge");
            check(nearVec(ray.o+ray.d*(f.focalDistance/dot(ray.d,f.forward)),s.target),"polygon focus");
        }
        check(loadThrows("dof_test_bad_focus.rt","aperture-blades 2\n"),"invalid blade count");
        CameraFrame clipped=f;
        clipped.pupilShift=1;
        check(cameraRay(clipped,63,cy,.99,0).hi==0,"off-axis pupil blocked");
        check(cameraRay(clipped,63,cy,.99,.5).hi>0,"opposite pupil transmitted");
        clipped.pupilShift=0;
        clipped.spherical=.25;
        Ray rim=cameraRay(clipped,cx,cy,1,0);
        Vec intercept=rim.o+rim.d*(f.focalDistance/dot(rim.d,f.forward));
        check(nearVec(intercept,s.target+f.right*(.25*f.aperture)),"spherical rim slope");
        check(loadThrows("dof_test_bad_focus.rt","lens-effects 1.2 0\n"),"invalid pupil shift");
        // Parser: focus/aperture load and validate.
        const std::string okRt="dof_test_ok.rt";
        writeText(okRt,
            "size 32 32\n"
            "camera 0 1 4.3  0 1 0  0 1 0  32\n"
            "material white diffuse 0.8 0.8 0.8\n"
            "focus 3.5\n"
            "aperture 0.07\naperture-blades 6\n"
            "quad white -1 0 1 2 0 0 0 0 -2\n");
        Scene loaded; loaded.load(okRt);
        check(std::abs(loaded.focusDistance-3.5)<1e-12,"parsed focus distance");
        check(loaded.apertureBlades==6,"parsed blades");
        check(std::abs(loaded.aperture-0.07)<1e-12,"parsed aperture");

        check(loadThrows("dof_test_bad_aperture.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\naperture -0.1\n"),
            "negative aperture must fail");
        check(loadThrows("dof_test_bad_focus.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\nfocus -2\n"),
            "negative focus must fail");
        check(loadThrows("dof_test_bad_number.rt",
            "size 8 8\ncamera 0 0 1 0 0 0 0 1 0 40\naperture abc\n"),
            "non-numeric aperture must fail");

        std::cout<<"dof tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"dof test failure: "<<e.what()<<"\n";
        failures=1;
    }
    std::remove("dof_test_ok.rt");
    std::remove("dof_test_bad_aperture.rt");
    std::remove("dof_test_bad_focus.rt");
    std::remove("dof_test_bad_number.rt");
    return failures;
}
