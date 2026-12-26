#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <vector>

namespace rt {

// Lat-long importance distribution. Radiance values may be bilinearly
// interpolated elsewhere; the uniform mixture keeps its support nonzero.
class EnvironmentDistribution {
public:
    struct Direction { double x, y, z; };
    struct Sample { Direction direction; double pdf; };
    static constexpr double pi = 3.14159265358979323846264338327950288;
    const std::vector<double>& cdf() const { return cdf_; }

    // RGB is row-major, top to bottom; each pixel has three linear components.
    EnvironmentDistribution(int width, int height, const std::vector<double>& rgb, double uniformShare = .1)
        : width_(width), height_(height), uniform_(uniformShare) {
        if (width <= 0 || height <= 0 || !(uniformShare > 0 && uniformShare <= 1) ||
            size_t(width) > std::numeric_limits<size_t>::max() / size_t(height) / 3 ||
            rgb.size() != size_t(width)*size_t(height)*3)
            throw std::invalid_argument("invalid environment dimensions or uniform mixture");
        const size_t count = size_t(width)*size_t(height);
        std::vector<double> luminance(count);
        double maximum = 0;
        for (size_t i=0; i<count; ++i) {
            for (int c=0; c<3; ++c)
                if (!std::isfinite(rgb[i*3+c]) || rgb[i*3+c] < 0)
                    throw std::invalid_argument("environment radiance must be finite and nonnegative");
            // Divide first to avoid intermediate overflow with HDR inputs.
            luminance[i] = .2126*rgb[i*3]+.7152*rgb[i*3+1]+.0722*rgb[i*3+2];
            maximum = std::max(maximum, luminance[i]);
        }
        mass_.resize(count);
        cdf_.resize(count);
        double total = 0;
        for (int y=0; y<height_; ++y) {
            const double solidAngle = cellSolidAngle(y);
            for (int x=0; x<width_; ++x) {
                const size_t i=size_t(y)*size_t(width_)+size_t(x);
                mass_[i] = maximum>0 ? (luminance[i]/maximum)*solidAngle : solidAngle;
                total += mass_[i];
                cdf_[i] = total;
            }
        }
        for (double& value : mass_) value /= total;
        for (double& value : cdf_) value /= total;
        cdf_.back()=1;
    }

    Sample sample(double choose, double u, double v) const {
        choose=unitSample(choose); u=unitSample(u); v=unitSample(v);
        Direction d;
        if (choose < uniform_) {
            d=direction(u,1-2*v);
        } else {
            const double t=(choose-uniform_)/(1-uniform_);
            const auto it=std::upper_bound(cdf_.begin(),cdf_.end(),t);
            const size_t idx=std::min(size_t(it-cdf_.begin()),cdf_.size()-1);
            const int x=int(idx%size_t(width_)), y=int(idx/size_t(width_));
            const double c0=std::cos(pi*double(y)/height_), c1=std::cos(pi*double(y+1)/height_);
            d=direction((x+u)/width_, c0+(c1-c0)*v);
        }
        return {d,pdf(d)};
    }

    double pdf(Direction directionValue) const {
        const double len=std::hypot(directionValue.x,directionValue.y,directionValue.z);
        if (!(len > 0) || !std::isfinite(len)) throw std::invalid_argument("invalid environment direction");
        const double yy=std::clamp(directionValue.y/len,-1.,1.);
        double u=.5+std::atan2(directionValue.z,directionValue.x)/(2*pi);
        u-=std::floor(u);
        const double v=std::acos(yy)/pi;
        const int x=std::min(int(u*width_),width_-1), y=std::min(int(v*height_),height_-1);
        return uniform_/(4*pi)+(1-uniform_)*mass_[size_t(y)*size_t(width_)+size_t(x)]/cellSolidAngle(y);
    }

private:
    static double unitSample(double x) {
        if (!(x >= 0 && x < 1) || !std::isfinite(x)) throw std::invalid_argument("random value must be in [0,1)");
        return x;
    }
    static Direction direction(double u,double y) {
        const double angle=2*pi*(u-.5), radius=std::sqrt(std::max(0.,1-y*y));
        return {radius*std::cos(angle),y,radius*std::sin(angle)};
    }
    double cellSolidAngle(int y) const {
        // Stable near the poles, where direct subtraction loses precision.
        return (2*pi/width_)*2*std::sin(pi*(y+.5)/height_)*std::sin(pi/(2*height_));
    }
    int width_,height_;
    double uniform_;
    std::vector<double> mass_,cdf_;
};
}
