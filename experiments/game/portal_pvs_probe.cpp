// Synthetic 2D conservative direct-segment rejection; not a renderer feature.
#include <algorithm>
#include <cassert>
#include <cmath>
#include <iostream>
#include <random>

struct Interval { double lo,hi; };
struct Point { double x,y; };

// All endpoints must lie inside the stated intervals. This certificate only
// covers the explicit, static, infinite wall x=0 and one open interval.
bool reject(Interval a,Interval b,Interval opening) {
    const double low=std::min(a.lo,b.lo), high=std::max(a.hi,b.hi);
    return high<opening.lo || low>opening.hi;
}
bool directVisible(Point a,Point b,Interval opening) {
    assert(a.x<0 && b.x>0);
    const double t=-a.x/(b.x-a.x), y=a.y+t*(b.y-a.y);
    // Boundary points are intentionally uncertain/visible.
    return y>=opening.lo && y<=opening.hi;
}

int main() {
    std::mt19937_64 rng(731947);
    std::uniform_real_distribution<double> pos(-10,10), width(.001,2), frac(0,1), gap(.00001,1);
    unsigned long long tested=0,rejected=0,falseReject=0,blocked=0;
    for(int c=0;c<10000;++c) {
        const double ay=pos(rng), by=pos(rng), center=pos(rng), extent=gap(rng);
        const Interval a{ay,ay+width(rng)},b{by,by+width(rng)},opening{center-extent,center+extent};
        const bool certificate=reject(a,b,opening);
        for(int j=0;j<64;++j) {
            const Point p{-0.1-10*frac(rng),a.lo+(a.hi-a.lo)*frac(rng)};
            const Point q{0.1+10*frac(rng),b.lo+(b.hi-b.lo)*frac(rng)};
            const bool visible=directVisible(p,q,opening);
            ++tested; rejected+=certificate; blocked+=!visible; falseReject+=certificate && visible;
        }
    }
    assert(falseReject==0);
    // Strict comparisons keep a grazing cell and an arbitrarily small opening.
    assert(!reject({1,2},{1,2},{0,1}));
    assert(!reject({0,1},{0,1},{.499999999,.500000001}));
    assert(directVisible({-1,.5},{1,.5},{.499999999,.500000001}));
    // A certificate from an older door state is invalid after the door opens.
    const Interval cell{4,5};
    assert(reject(cell,cell,{-1,1}));
    assert(directVisible({-1,4.5},{1,4.5},{4,5}));
    // A mirror at (-1,-2) can redirect (-1,2) toward (1,2) through
    // the opening. The reflected ray crosses the wall at (0,0).
    assert(reject({2,2},{2,2},{-.1,.1}));
    assert(directVisible({-1,-2},{1,2},{-.1,.1}));
    std::cout << "cases=" << tested << " rejected=" << rejected << " blocked=" << blocked
              << " false_reject=" << falseReject << '\n';
}
