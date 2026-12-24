#pragma once
#include "rt.hpp"
#include <stdexcept>

namespace rt {
// Single-thread fixed-path counterfactuals. A miss costs one byte on the tape.
struct Tape {
    std::vector<unsigned char> flags;
    std::vector<Hit> hits;
    size_t pos=0, next=0;
    bool record(bool found,const Hit& h) {
        flags.push_back(found);
        if(found) hits.push_back(h);
        return found;
    }
    bool read(Hit& h) {
        if(!flags.at(pos++)) return false;
        h=hits.at(next++);
        return true;
    }
    void finish() {
        if(pos!=flags.size() || next!=hits.size()) throw std::runtime_error("incomplete replay");
        pos=next=0;
    }
};
struct TraceTape {
    std::vector<Vec> values;
    size_t pos=0;
    void record(Vec value) { values.push_back(value); }
    Vec read() { return values.at(pos++); }
    void finish() {
        if(pos!=values.size()) throw std::runtime_error("incomplete trace replay");
        pos=0;
    }
};
enum Pass { Capture, Normal, SkipShape, SkipQuery, SkipTrace };
inline Pass pass=Capture;
inline Tape queries, shapes;
inline TraceTape traces;
}
