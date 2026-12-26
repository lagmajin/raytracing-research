// Issue 56: deterministic 2D analogue of an orthographic depth buffer.
#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <vector>

struct V { double x,z; };
V operator+(V a,V b) { return {a.x+b.x,a.z+b.z}; }
V operator-(V a,V b) { return {a.x-b.x,a.z-b.z}; }
V operator*(V a,double s) { return {a.x*s,a.z*s}; }
double cross(V a,V b) { return a.x*b.z-a.z*b.x; }
struct Segment { V a,b; int id; };
struct Hit { double t; int id; };

Hit closest(V origin,V direction,const std::vector<Segment>& geometry) {
    Hit h{std::numeric_limits<double>::infinity(),-1};
    for (const auto& s:geometry) {
        V e=s.b-s.a,w=s.a-origin;
        double d=cross(direction,e);
        if (std::abs(d)<1e-12) continue;
        double t=cross(w,e)/d,u=cross(w,direction)/d;
        if(t>1e-9 && u>=0 && u<=1 && t<h.t) h={t,s.id};
    }
    return h;
}

// One camera-visible depth per column; accept when the ray approaches that
// depth within a fixed thickness. This is not an implementation of AMD SSR.
Hit screen(V origin,V direction,const std::vector<Segment>& geometry,double minX,double maxX) {
    for(int i=1;i<=100;++i) {
        const double t=i*.01;
        V p=origin+direction*t;
        if(p.x<minX || p.x>maxX) break;
        Hit camera=closest({p.x,0},{0,1},geometry);
        if(camera.id>=0 && std::abs(p.z-camera.t)<.005) return {t,camera.id};
    }
    return {std::numeric_limits<double>::infinity(),-1};
}

int main() {
    V origin{0,1},ray{1,1};
    // Object 1 intersects the ray first but object 2 hides it from the camera.
    // Object 3 is visible to the camera at a later point on the ray.
    std::vector<Segment> hidden={{{.2,1.1},{.2,1.3},1},{{.18,.5},{.22,.5},2},{{.79,1.8},{.81,1.8},3}};
    Hit exact=closest(origin,ray,hidden), proxy=screen(origin,ray,hidden,-1,1);
    if(exact.id!=1 || proxy.id!=3 || std::abs(exact.t-.2)>1e-10 || std::abs(proxy.t-.8)>1e-10)
        throw std::runtime_error("hidden nearest intersection case failed");
    // Only a true off-screen intersection exists; SSR must not claim a hit.
    std::vector<Segment> outside={{{.8,1.7},{.8,1.9},4}};
    Hit offExact=closest(origin,ray,outside),offScreen=screen(origin,ray,outside,-.5,.5);
    if(offExact.id!=4 || offScreen.id!=-1) throw std::runtime_error("off-screen case failed");
    std::cout<<"hidden: exact_id="<<exact.id<<" t="<<exact.t<<" screen_id="<<proxy.id<<" t="<<proxy.t<<"\n"
             <<"offscreen: exact_id="<<offExact.id<<" t="<<offExact.t<<" screen=miss\n";
}
