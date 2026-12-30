// Isolated limiting cases for issues 117, 116 and 115. Not full paper ports.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iostream>
#include <random>
#include <stdexcept>
using namespace std;
constexpr int countTrials = 500000;
mt19937 gen(117);
double u() { return generate_canonical<double, 32>(gen); }
template <class F> void run(const char *name, double exact, F draw) {
  double sum = 0, sq = 0;
  auto start = chrono::steady_clock::now();
  for (int i = 0; i < countTrials; i++) {
    double v = draw();
    sum += v;
    sq += v * v;
  }
  double ms =
      chrono::duration<double, milli>(chrono::steady_clock::now() - start)
          .count();
  double mean = sum / countTrials,
         var = max(0., sq / countTrials - mean * mean);
  cout << name << " " << exact << " " << mean << " " << var << " " << ms << " "
       << var * ms << endl;
  if (!isfinite(mean) || abs(mean - exact) > 6 * sqrt(var / countTrials) + 1e-9)
    throw runtime_error("mean outside tolerance");
}
// HG azimuth integrated density with respect to cos(theta).
double hg(double g, double x) {
  double a = 1 + g * g - 2 * g * x;
  return .5 * (1 - g * g) / (a * sqrt(a));
}
double sampleHG(double g) {
  double t = (1 - g * g) / (1 - g + 2 * g * u());
  return clamp((1 + g * g - t * t) / (2 * g), -1., 1.);
}
int main() {
  // Scalar layer. Top reflectance r, bottom albedo b, one-way attenuation t.
  for (double r : {.04, .8}) {
    const double b = .9, t = .97, a = b * t * t;
    double R = r + (1 - r) * (1 - r) * a / (1 - r * a);
    run("walk", R, [&]() {
      if (u() < r)
        return 1.;
      while (u() < a)
        if (u() >= r)
          return 1.;
      return 0.;
    });
    // Integrate escape at each visit. Roulette continuation q >= r*a.
    run("escape", R, [&]() {
      double q = .5 + .5 * r * a, v = r, w = (1 - r) * (1 - r) * a;
      for (;;) {
        v += w;
        if (u() >= q)
          return v;
        w *= r * a / q;
      }
    });
  }
  // Two HG scatterings, fixed incoming and final directions. The convolution
  // equals HG(g^2). Bridge samples either endpoint with equal probability.
  for (double g : {.5, .9})
    for (double z : {-.8, .8})
      for (bool bridge : {false, true}) {
        run(bridge ? "angular_bridge" : "forward", hg(g * g, z), [&]() {
          double x = sampleHG(g), phi = 6.283185307179586 * u();
          double y = clamp(x * z + sqrt((1 - x * x) * (1 - z * z)) * cos(phi),
                           -1., 1.);
          if (!bridge)
            return hg(g, y);
          if (u() < .5)
            swap(x, y);
          double a = hg(g, x), b = hg(g, y);
          return 2 * a * b / (a + b);
        });
      }
  // Free flight in sigma(x)=c+0.8*x on [0,1]. Track until first real event.
  for (double c : {.1, 3.})
    for (bool split : {false, true}) {
      run(split ? "decomposition" : "delta", exp(-c - .4), [&]() {
        double limit = split ? min(1., -log1p(-u()) / c) : 1.;
        double base = split ? 0. : c, major = base + .8, x = 0;
        for (;;) {
          x -= log1p(-u()) / major;
          if (x >= limit)
            return limit == 1. ? 1. : 0.;
          if (u() * major < base + .8 * x)
            return 0.;
        }
      });
    }
}
