#pragma once
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

// Row-major bytes. Enforce the advertised total so global bounds and
// the DXR counter overflow check continue to apply.
inline std::vector<uint8_t> readBudget(const std::string& path, size_t count, int mean) {
    if(path.empty()) return {};
    std::ifstream in(path, std::ios::binary);
    std::vector<uint8_t> values(count);
    if(!in.read(reinterpret_cast<char*>(values.data()), count) || in.peek()!=EOF)
        throw std::runtime_error("expected one budget byte per pixel");
    uint64_t total=0;
    for(auto n:values) {
        if(!n) throw std::runtime_error("zero pixel budget");
        total+=n;
    }
    if(total!=uint64_t(count)*mean) throw std::runtime_error("budget mean differs from spp");
    return values;
}
