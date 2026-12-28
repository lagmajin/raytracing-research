#include "../include/room_parallax.hpp"
#include <cassert>

int main() {
    using namespace room_parallax;
    Cache cache;
    auto path=parse("0,0.032,-0,0.03200001,0.032");
    auto a=cache.visit(path[0]);
    auto b=cache.visit(path[1]);
    assert(a.fill && b.fill && a.slot!=b.slot);
    auto c=cache.visit(path[2]);
    assert(!c.fill && c.slot==a.slot);
    auto d=cache.visit(path[3]);
    assert(d.fill && d.slot==b.slot);
    assert(cache.visit(path[4]).fill);
    for(const auto* bad : {"", "nan", "-inf", "1,", "3cm", "17", "1,,2"}) {
        try { parse(bad); return 1; }
        catch(const std::exception&) {}
    }
}
