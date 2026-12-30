// Discrete Kitchen light paths. Visibility is evaluated before sampling so the
// exact finite integral and the per-probe errors can be audited independently.
#define GRID123_LIBRARY
#include "grid123.cpp"
#include <numeric>
#include <random>
using namespace std;
constexpr int P = 16, L = 4, S = 256, N = P * L * S;
using Lamps = array<double, L>;
struct Tree {
  Lamps w{};
  double branch[2]{}, total{};
  void set(int i, double v) {
    w[i] = v;
    int j = i / 2;
    branch[j] = w[2 * j] + w[2 * j + 1];
    total = branch[0] + branch[1];
  }
  int sample(double u) const {
    double x = u * total;
    int j = x < branch[0] ? 0 : 1;
    if (j)
      x -= branch[0];
    return j * 2 + (x >= w[2 * j]);
  }
};
int main(int argc, char **argv) {
  if (argc != 2)
    return 2;
  load(argv[1]);
  vector<int> items;
  Box b{eye, eye};
  for (auto &box : boxes) {
    items.push_back(int(items.size()));
    for (int j = 0; j < 3; j++) {
      b.lo[j] = min(b.lo[j], box.lo[j] - .001);
      b.hi[j] = max(b.hi[j], box.hi[j] + .001);
    }
  }
  Grid grid(b, 32, items, 128);
  V camera = eye;
  vector<double> f(N);
  array<double, P> truth{};
  Lamps flux{};
  for (int p = 0; p < P; ++p) {
    eye = {camera[0] - .6 * (p % 4), camera[1] - .2,
           camera[2] - 1.2 * (p / 4) - .6};
    for (int l = 0; l < L; l++) {
      auto t = tris.at(tris.size() - 8 + 2 * l);
      V u = t.b - t.a, v = t.c - t.a, n = cross(u, v);
      double le = l ? 11.2212 : 16.032;
      flux[l] = le * sqrt(dot(n, n));
      for (int i = 0; i < S; i++) {
        V d = t.a - eye;
        for (int j = 0; j < 3; j++)
          d[j] += u[j] * ((i % 16 + .5) / 16.) + v[j] * ((i / 16 + .5) / 16.);
        double r2 = dot(d, d);
        double a = grid.trace(d, 0, 1., 1e30) < 1. - 1e-7
                       ? 0.
                       : le * abs(dot(n, d)) / (r2 * sqrt(r2) * S);
        f[(p * L + l) * S + i] = a;
        truth[p] += a;
      }
    }
  }
  double mass = accumulate(truth.begin(), truth.end(), 0.);
  if (!(mass > 0))
    return 1;
  cout << "mass " << mass << " nonzero "
       << count_if(f.begin(), f.end(), [](double x) { return x > 0; }) << endl;
  // Compare flat and two-level power selection with one varying lamp.
  Tree tree;
  for (int i = 0; i < L; i++)
    tree.set(i, flux[i]);
  mt19937 gen(121);
  auto U = [&]() { return generate_canonical<double, 32>(gen); };
  vector<double> uniforms(1000000);
  for (auto &x : uniforms)
    x = U();
  vector<int> flat(uniforms.size()), hierarchical(uniforms.size());
  const Lamps initial = flux;
  for (int mode = 0; mode < 2; mode++) {
    flux = initial;
    auto begin = chrono::steady_clock::now();

    for (int i = 0; i < int(flat.size()); i++) {
      int j = (i / 32) % 4;
      if (i % 32 == 0) {
        flux[j] = initial[j] * (.5 + (.5 + .5 * sin(i * .001)));
        if (mode)
          tree.set(j, flux[j]);
      }
      if (mode)
        hierarchical[i] = tree.sample(uniforms[i]);
      else {
        double x = uniforms[i] * accumulate(flux.begin(), flux.end(), 0.);
        int k = 0;
        while (k < 3 && x >= flux[k])
          x -= flux[k++];
        flat[i] = k;
      }
    }
    auto end = chrono::steady_clock::now();
    int mismatches = 0;
    if (mode)
      for (size_t i = 0; i < flat.size(); i++)
        mismatches += flat[i] != hierarchical[i];
    cout << "selection " << mode << " ms "
         << chrono::duration<double, milli>(end - begin).count()
         << " mismatches " << mismatches << endl;
    if (mismatches)
      return 1;
  }
  for (int method = 0; method < 5; method++) {
    double mse = 0, bias = 0;
    int accept = 0;
    constexpr int runs = 1024, budget = 1024;
    for (int r = 0; r < runs; r++) {
      array<double, P> estimate{};
      if (method < 2) {
        // 256 independent normalization samples. Initialize from this weighted
        // pool.
        double z = 0;
        int state = 0;
        for (int k = 0; k < 256; k++) {
          int i = gen() % N;
          z += f[i];
          if (U() * z < f[i])
            state = i;
        }
        z *= N / 256.;
        if (z > 0)
          for (int k = 0; k < 768; k++) {
            int j = gen() % N;
            if (U() > (method == 0 ? .1 : .5)) {
              int stride = array<int, 4>{1, 16, S, L * S}[gen() % 4];
              j = (state + N + (gen() % 2 ? stride : -stride)) % N;
            }
            if (U() * f[state] < f[j]) {
              state = j;
              accept++;
            }
            estimate[state / (L * S)] += z / 768;
          }
      } else {
        for (int p = 0; p < P; p++) {
          Tree guide;
          int pilot = method == 2 ? 0 : 16;
          for (int l = 0; l < L; l++) {
            double sum = 0;
            for (int i = 0; i < pilot / L; i++)
              sum += f[(p * L + l) * S + gen() % S];
            guide.set(l, sum);
          }
          double mix = guide.total > 0 ? (method == 3 ? .5 : .9) : 0.;
          for (int k = pilot; k < budget / P; k++) {
            int l = U() < mix ? guide.sample(U()) : gen() % L;
            double pdf =
                (1 - mix) / L + (mix ? mix * guide.w[l] / guide.total : 0);
            estimate[p] += f[(p * L + l) * S + gen() % S] * S /
                           (pdf * (budget / P - pilot));
          }
        }
      }
      for (int p = 0; p < P; p++) {
        double e = estimate[p] - truth[p];
        mse += e * e;
        bias += e;
      }
    }
    cout << method << " mse " << mse / (runs * P) << " bias "
         << bias / (runs * P) << " accept " << double(accept) / (runs * 768)
         << endl;
  }
}
