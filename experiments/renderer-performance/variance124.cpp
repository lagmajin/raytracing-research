// Issue 124, equations 7 and 8. Equal uniform PDFs, f(x)=x^2 on [0,1].
// Both techniques take n samples, only the first is stratified.
#include <cmath>
#include <iostream>
#include <random>
int main() {
  std::mt19937 rng(124);
  std::uniform_real_distribution<double> u;
  for (int n : {1, 4, 16}) {
    auto draw = [&](bool stratified) {
      double s = 0;
      for (int i = 0; i < n; ++i) {
        double x = stratified ? (i + u(rng)) / n : u(rng);
        s += x * x;
      }
      return s / n;
    };
    double v[2]{};
    for (int j = 0; j < 2; ++j) {
      double mean = 0, m2 = 0;
      for (int k = 1; k <= 4096; ++k) {
        double a = draw(j == 0), d = a - mean;
        mean += d / k;
        m2 += d * (a - mean);
      }
      // Common single-sample second moment is 1/5. n cancels.
      v[j] = .2 / (n * m2 / 4095);
    }
    double w = n == 1 ? .5 : v[0] / (v[0] + v[1]);
    double mse = 0, base = 0, bias = 0;
    for (int k = 0; k < 100000; ++k) {
      double a = draw(true), b = draw(false);
      double e = w * a + (1 - w) * b - 1. / 3;
      bias += e;
      mse += e * e;
      base += std::pow(.5 * (a + b) - 1. / 3, 2);
    }
    std::cout << n << " " << w << " " << base / 1e5 << " " << mse / 1e5 << " "
              << bias / 1e5 << "\n";
    if (!std::isfinite(mse) || mse > base * 1.001 ||
        std::abs(bias) > 5 * std::sqrt(mse))
      return 1;
  }
}
