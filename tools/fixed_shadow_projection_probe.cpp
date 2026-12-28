#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <limits>
#include <random>
#include <vector>

namespace {

constexpr int H = 16;
constexpr int N = 128;
constexpr int MaxD = 127 * 15;

struct Endpoint {
    int c;
    int m;
    int d;
};

struct FixedEndpoint {
    int r;
    int t;
};

int floorDiv(std::int64_t n, int d) {
    const std::int64_t q = n / d;
    const std::int64_t r = n % d;
    return static_cast<int>(q - (r < 0));
}

FixedEndpoint quantize(const Endpoint& e, int bits) {
    const int scale = 1 << bits;
    const int q = e.c / e.d;
    const std::int64_t r = std::int64_t(q) * scale
        + (std::int64_t(e.c - q * e.d) * scale + e.d / 2) / e.d;
    const std::int64_t t = (std::int64_t(e.m) * scale + e.d / 2) / e.d;
    return {static_cast<int>(r), static_cast<int>(t)};
}

int fixedFloor(const FixedEndpoint& e, int y, int sign, int bits, int bias) {
    const int z = e.r - y * e.t;
    const std::int64_t value = std::int64_t(sign) * z + bias;
    const std::int64_t scale = std::int64_t(1) << bits;
    return value >= 0 ? static_cast<int>(value >> bits)
                      : -static_cast<int>((-value + scale - 1) >> bits);
}

Endpoint edgeEndpoint(const std::array<int, 3>& a,
                      const std::array<int, 3>& b,
                      int x, int u) {
    const int fa = H * (a[0] - x) - a[2] * (u - x);
    const int fb = H * (b[0] - x) - b[2] * (u - x);
    const int wa = std::abs(fb);
    const int wb = std::abs(fa);
    const int d = std::abs((a[0] - x) * b[2] - (b[0] - x) * a[2]);
    return {wa * a[1] + wb * b[1], wa + wb, d};
}

std::vector<Endpoint> generateEndpoints() {
    std::mt19937 rng(403501);
    std::uniform_int_distribution<int> xy(0, 127), z(1, 15);
    std::vector<Endpoint> out;
    out.reserve(900000);
    for (int batch = 0; batch < 32; ++batch) {
        for (int i = 0; i < 65536; ++i) {
            std::array<int, 3> a{xy(rng), xy(rng), z(rng)};
            std::array<int, 3> b{xy(rng), xy(rng), z(rng)};
            int x = xy(rng), u = xy(rng);
            if (batch % 3 == 1) {
                a[2] = 12 + int(rng() % 4);
                b[2] = 12 + int(rng() % 4);
                x = int(rng() % 9);
                a[0] = int(rng() % 12);
                b[0] = 111 + int(rng() % 17);
            }
            const int fa = H * (a[0] - x) - a[2] * (u - x);
            const int fb = H * (b[0] - x) - b[2] * (u - x);
            if (std::int64_t(fa) * fb >= 0) continue;
            const Endpoint e = edgeEndpoint(a, b, x, u);
            if (e.d <= 0 || e.d > MaxD || e.c > 127 * e.m || e.m > H * e.d) {
                std::cerr << "generated endpoint violates the proved domain\n";
                std::exit(2);
            }
            out.push_back(e);
        }
    }
    return out;
}

struct ErrorCounts {
    std::uint64_t q16 = 0;
    std::uint64_t q17 = 0;
    std::uint64_t q18NoBias = 0;
    std::uint64_t q18 = 0;
};

ErrorCounts audit(const std::vector<Endpoint>& endpoints) {
    ErrorCounts errors;
    for (std::size_t i = 0; i < endpoints.size(); ++i) {
        const Endpoint& e = endpoints[i];
        const int y = int((i * 37 + 11) % N);
        const int sign = (i & 1) ? 1 : -1;
        const int exact = floorDiv(std::int64_t(sign) * (e.c - y * e.m), e.d);
        errors.q16 += fixedFloor(quantize(e, 16), y, sign, 16, 64) != exact;
        errors.q17 += fixedFloor(quantize(e, 17), y, sign, 17, 64) != exact;
        errors.q18NoBias += fixedFloor(quantize(e, 18), y, sign, 18, 0) != exact;
        errors.q18 += fixedFloor(quantize(e, 18), y, sign, 18, 64) != exact;
    }
    return errors;
}

template<class F>
double medianMs(F&& fn, std::uint64_t& checksum) {
    std::array<double, 7> ms{};
    for (std::size_t repeat = 0; repeat < ms.size() + 1; ++repeat) {
        const auto begin = std::chrono::steady_clock::now();
        const std::uint64_t value = fn();
        const auto end = std::chrono::steady_clock::now();
        checksum ^= value + 0x9e3779b97f4a7c15ull + (checksum << 6) + (checksum >> 2);
        if (repeat) ms[repeat - 1] = std::chrono::duration<double, std::milli>(end - begin).count();
    }
    std::sort(ms.begin(), ms.end());
    return ms[ms.size() / 2];
}

} // namespace

int main() {
    const auto endpoints = generateEndpoints();
    const ErrorCounts errors = audit(endpoints);

    // Published Q17 counterexample: this edge endpoint expands the upper end by one.
    const std::array<int, 3> a{2, 6, 13}, b{123, 114, 13};
    const Endpoint witness = edgeEndpoint(a, b, 7, 124);
    const int exactWitness = floorDiv(witness.c - 127 * witness.m, witness.d);
    const int q17Witness = fixedFloor(quantize(witness, 17), 127, 1, 17, 64);
    const int q18Witness = fixedFloor(quantize(witness, 18), 127, 1, 18, 64);

    // Cap the timing set so the probe remains cheap in CI while still amortizing setup.
    const std::size_t timedCount = std::min<std::size_t>(endpoints.size(), 250000);
    std::vector<FixedEndpoint> fixed(timedCount);
    std::uint64_t exactChecksum = 0, fixedChecksum = 0;
    const double exactMs = medianMs([&] {
        std::uint64_t sum = 0;
        for (std::size_t i = 0; i < timedCount; ++i)
            for (int y = 0; y < N; ++y) {
                sum += std::uint32_t(floorDiv(std::int64_t(endpoints[i].c) - y * endpoints[i].m,
                                              endpoints[i].d));
                sum += std::uint32_t(floorDiv(-std::int64_t(endpoints[i].c - y * endpoints[i].m),
                                              endpoints[i].d));
            }
        return sum;
    }, exactChecksum);
    const double fixedMs = medianMs([&] {
        for (std::size_t i = 0; i < timedCount; ++i) fixed[i] = quantize(endpoints[i], 18);
        std::uint64_t sum = 0;
        for (std::size_t i = 0; i < timedCount; ++i)
            for (int y = 0; y < N; ++y) {
                sum += std::uint32_t(fixedFloor(fixed[i], y, 1, 18, 64));
                sum += std::uint32_t(fixedFloor(fixed[i], y, -1, 18, 64));
            }
        return sum;
    }, fixedChecksum);

    std::cout << std::fixed << std::setprecision(6)
              << "{\"endpoints\":" << endpoints.size()
              << ",\"audit_mismatches\":{\"q16_bias64\":" << errors.q16
              << ",\"q17_bias64\":" << errors.q17
              << ",\"q18_bias0\":" << errors.q18NoBias
              << ",\"q18_bias64\":" << errors.q18 << "}"
              << ",\"witness\":{\"exact\":" << exactWitness
              << ",\"q17\":" << q17Witness << ",\"q18\":" << q18Witness << "}"
              << ",\"timed_endpoints\":" << timedCount
              << ",\"receiver_values_per_endpoint\":" << (2 * N)
              << ",\"exact_ms\":" << exactMs
              << ",\"fixed18_ms\":" << fixedMs
              << ",\"speedup\":" << exactMs / fixedMs
              << ",\"checksum_equal\":" << (exactChecksum == fixedChecksum ? "true" : "false")
              << "}\n";

    if (errors.q16 == 0 || errors.q17 == 0 || errors.q18NoBias == 0 || errors.q18 != 0)
        return 1;
    if (exactWitness != -40 || q17Witness != -39 || q18Witness != -40)
        return 1;
    return exactChecksum == fixedChecksum ? 0 : 1;
}
