#pragma once

#include <algorithm>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <vector>

namespace rt {
template<class T>
std::vector<T> cropImageRegion(const std::vector<T>& source,
                               std::size_t canvasWidth,std::size_t canvasHeight,
                               std::size_t x,std::size_t y,
                               std::size_t width,std::size_t height) {
    if(!canvasWidth || !canvasHeight || !width || !height ||
       x>canvasWidth || y>canvasHeight || width>canvasWidth-x || height>canvasHeight-y)
        throw std::invalid_argument("image crop must be a positive rectangle inside the canvas");
    const auto max=std::numeric_limits<std::size_t>::max();
    if(canvasHeight>max/canvasWidth || height>max/width)
        throw std::length_error("image crop dimensions overflow address space");
    if(source.size()!=canvasWidth*canvasHeight)
        throw std::invalid_argument("image crop source size does not match canvas dimensions");
    std::vector<T> result(width*height);
    for(std::size_t row=0;row<height;++row)
        std::copy_n(source.begin()+std::ptrdiff_t((y+row)*canvasWidth+x),
                    std::ptrdiff_t(width),result.begin()+std::ptrdiff_t(row*width));
    return result;
}
}
