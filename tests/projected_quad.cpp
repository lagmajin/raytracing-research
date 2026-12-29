#include "projected_quad.hpp"
#include <cassert>
#include <random>

int main() {
    using namespace rt;
    Vec n{0,1,0};
    Primitive q{Shape::Quad,0,{-1.2,.12,-.7},{2.4,1.5,0},{0,0,1.4}};
    std::mt19937 rng(42);
    std::uniform_real_distribution<double> draw;
    double total=0;
    for(int i=0;i<16;i++) {
        double x=(i%4+.5)/4,y=(i/4+.5)/4;
        total+=detail::projectedQuad<false>(q,{},n,x,y,q.p+x*q.u+y*q.v);
    }
    assert(std::abs(total-16)<1e-10);
    for(int i=0;i<10000;i++) {
        double x=draw(rng),y=draw(rng);
        double pdf=detail::projectedQuad<true>(q,{},n,x,y);
        assert(x>=0 && y>=0 && x<1 && y<1 && pdf>0);
        Vec hit=q.p+x*q.u+y*q.v;
        assert(pdf==detail::projectedQuad<false>(q,{},n,x,y,hit));
    }
    double x=.2,y=.8;
    assert(detail::projectedQuad<true>(q,{0,.2,0},n,x,y)==1 && x==.2 && y==.8);
    // Independent area integral and area-to-solid-angle PDF round trip.
    for(Vec from : {Vec{},Vec{0,.2,0},Vec{0,.8,0},Vec{0,.12,0}}) {
        Vec face=cross(q.u,q.v);
        double area=length(face);
        Vec p=q.p-from;
        double integral=0,probability=0;
        constexpr int steps=2048;
        for(int j=0;j<steps;++j) for(int i=0;i<steps;++i) {
            double a=(i+.5)/steps,b=(j+.5)/steps;
            Vec hit=q.p+a*q.u+b*q.v,w=hit-from;
            double r=length(w), cosine=dot(face,-w)/(area*r);
            double jacobian=area*cosine/(r*r);
            integral+=std::max(0.,dot(n,w)/r)*jacobian;
            if(i%(steps/16) || j%(steps/16)) continue;
            double pdf=detail::projectedQuad<false>(q,from,n,a,b,hit,true);
            double solidPdf=pdf*r*r/(area*cosine);
            probability+=solidPdf*jacobian;
        }
        assert(std::abs(probability/(16*16)-1)<1e-9);
        assert(std::abs(integral/(steps*steps)-detail::quadMass(p,q.u,q.v,n,true))<3e-5);
        for(int j=0;j<10000;++j) {
            double a=draw(rng),b=draw(rng);
            double pdf=detail::projectedQuad<true>(q,from,n,a,b,{},true);
            assert(a>=0 && b>=0 && a<1 && b<1 && pdf>0);
            Vec hit=q.p+a*q.u+b*q.v;
            assert(pdf==detail::projectedQuad<false>(q,from,n,a,b,hit,true));
        }
    }
    double mass=detail::quadMass({-1,1,-1},{2,0,0},{0,0,2},n);
    assert(std::abs(mass-2*std::sqrt(2.)*std::atan(1/std::sqrt(2.)))<1e-12);
}
