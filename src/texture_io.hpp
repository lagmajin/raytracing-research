#pragma once
#include "rt.hpp"

namespace rt {
bool readPfm(const std::string&, std::vector<Vec>&, int&, int&, double&);
void buildMipChain(const std::vector<Vec>&, int, int, std::vector<std::vector<Vec>>&, std::vector<std::array<int,2>>&);
}
