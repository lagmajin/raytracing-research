#include <openpgl/cpp/OpenPGL.h>
#include <openpgl/cpp/SurfaceSamplingDistribution.h>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <random>
#include <vector>

namespace pgl = openpgl::cpp;
using Clock = std::chrono::steady_clock;
constexpr float pi = 3.14159265358979323846f;
float random01(std::mt19937 &rng) { return float(rng() >> 8) * (1.0f / 16777216.0f); }
double ms(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}
float radiance(float z) { return 1.0f + (z > 0.98f ? 99.0f : 0.0f); }

int main() {
    pgl::Device device(PGL_DEVICE_TYPE_CPU_8, 4);
    pgl::FieldConfig config;
    config.Init(PGL_SPATIAL_STRUCTURE_KDTREE, PGL_DIRECTIONAL_DISTRIBUTION_VMM, true, 1000000);
    pgl::Field field(&device, config);
    field.SetSceneBounds({{-1,-1,-1},{1,1,1}});
    std::mt19937 train(4401);
    std::vector<pgl::SampleData> samples(200000);
    auto start = Clock::now();
    for (auto &s : samples) {
        float z = 2 * random01(train) - 1, phi = 2 * pi * random01(train);
        float r = std::sqrt(1-z*z);
        s = {};
        s.position = {random01(train)*0.02f-0.01f, random01(train)*0.02f-0.01f, random01(train)*0.02f-0.01f};
        s.direction = {r*std::cos(phi), r*std::sin(phi), z};
        s.pdf = 1 / (4*pi);
        s.weight = radiance(z) / s.pdf;
        s.distance = 1;
    }
    pgl::SampleStorage storage;
    storage.AddSamples(samples.data(), samples.size());
    double collect = ms(start);
    start = Clock::now();
    field.UpdateSurface(storage);
    double build = ms(start);
    if (!field.Validate()) return 2;
    if (!field.Store("out/openpgl-probe-field.bin")) return 5;
    pgl::SurfaceSamplingDistribution guide(&field);
    float lookup = 0.5f;
    if (!guide.Init(&field, {0,0,0}, lookup)) return 3;
    std::printf("{\"collect_ms\":%.6f,\"build_ms\":%.6f,\"runs\":[", collect, build);
    bool comma = false;
    for (int seed = 0; seed < 8; ++seed) {
        for (int order = 0; order < 2; ++order) {
            int mode = order ^ (seed & 1);
            std::mt19937 rng(5501 + seed);
            double sum = 0, square = 0;
            start = Clock::now();
            for (int i = 0; i < 100000; ++i) {
                pgl_vec3f d;
                if (mode && random01(rng) < 0.5f) {
                    d = guide.Sample({random01(rng), random01(rng)});
                } else {
                    float u = random01(rng), phi = 2*pi*random01(rng);
                    float r = std::sqrt(u);
                    d = {r*std::cos(phi), r*std::sin(phi), std::sqrt(1-u)};
                }
                float cosinePdf = std::fmax(0.0f, d.z) / pi;
                float pdf = mode ? 0.5f * (cosinePdf + guide.PDF(d)) : cosinePdf;
                double value = pdf > 0 ? radiance(d.z) * cosinePdf / pdf : 0;
                if (!std::isfinite(value)) return 4;
                sum += value;
                square += value*value;
            }
            double elapsed = ms(start), mean = sum / 100000;
            double variance = (square - sum*mean) / 99999;
            std::printf("%s{\"seed\":%d,\"mode\":%d,\"mean\":%.9f,\"variance\":%.9f,\"ms\":%.6f}",
                        comma ? "," : "", seed, mode, mean, variance, elapsed);
            comma = true;
        }
    }
    std::puts("]}");
}
