#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iostream>
#include <map>
#include <numbers>
#include <set>
#include <vector>
using namespace std;
constexpr double pi = numbers::pi;

// #102. Common prefix quadrature for a unit plane slab. Four branches per
// order: two conditional free flights and two HG cosines. Alternate the
// azimuth quadrature phase by order to avoid a fixed coplanar walk.
void slab(ofstream &out, int order, double g, double z, double mu,
          double weight) {
  double distance = abs((mu > 0 ? 1 - z : z) / mu);
  double collision = -expm1(-distance);
  for (int k = 0; k < 4; k++) {
    double t = -log1p(-collision * ((k & 1) ? .75 : .25));
    double next = z + t * mu;
    double a = (k & 2) ? .75 : .25;
    double c =
        (1 + g * g - pow((1 - g * g) / (1 - g + 2 * g * a), 2)) / (2 * g);
    double v = c * mu + sqrt(max(0., (1 - c * c) * (1 - mu * mu))) *
                            cos((order + .5) * 2.399963229728653);
    double w = weight * collision * .9;
    double contribution = w * exp(-abs((v > 0 ? 1 - next : next) / v));
    out.write(reinterpret_cast<const char *>(&contribution), sizeof(double));
    if (order < 8)
      slab(out, order + 1, g, next, v, w);
  }
}
using Pair = pair<int, int>;
// #101. Tensor product of nested trapezoidal differences. Charge frontier
// evaluations and cache shared nodes on the 1024-interval dyadic lattice.
void sparse(bool narrow, bool adaptive) {
  map<Pair, double> cache, front;
  set<Pair> done;
  auto value = [&](int x, int y) {
    Pair key{x, y};
    if (!cache.contains(key)) {
      double t = x / 1024.;
      cache[key] =
          (narrow ? double(t > .341 && t < .345) : exp(-100 * pow(t - .5, 2))) *
          (1 + y / 1024.);
    }
    return cache[key];
  };
  auto add = [&](int i, int j) {
    if (i > 10 || j > 10 || done.contains({i, j}) || front.contains({i, j}))
      return;
    if ((i && !done.contains({i - 1, j})) || (j && !done.contains({i, j - 1})))
      return;
    double sum = 0;
    auto w = [](int i, int x, int n) {
      return (x == 0 || x == n ? .5 : 1.) * (i && x % 2 == 0 ? -1. : 1.) / n;
    };
    int n = 1 << i, m = 1 << j;
    for (int x = 0; x <= n; x++)
      for (int y = 0; y <= m; y++)
        sum += w(i, x, n) * w(j, y, m) * value(x * 1024 / n, y * 1024 / m);
    front[{i, j}] = sum;
  };
  add(0, 0);
  double sum = 0;
  while (!front.empty()) {
    auto best = front.begin();
    auto score = [&](auto entry) {
      auto [i, j] = entry.first;
      return adaptive ? abs(entry.second) /
                            double(1 << (max(0, i - 1) + max(0, j - 1)))
                      : -double(i + j);
    };
    for (auto it = front.begin(); it != front.end(); ++it)
      if (score(*it) > score(*best))
        best = it;
    if (adaptive ? !done.empty() && score(*best) < 1.e-10 : score(*best) < -5)
      break;
    auto [i, j] = best->first;
    sum += best->second;
    done.insert(best->first);
    front.erase(best);
    add(i + 1, j);
    add(i, j + 1);
  }
  double ref = 1.5 * (narrow ? .004 : sqrt(pi) * erf(5) / 10);
  cout << "grid " << narrow << " " << adaptive << " " << cache.size() << " "
       << abs(sum - ref) << endl;
}
// #100. Octahedral subset of a 33-latitude x 32-azimuth sphere grid plus poles.
// Axes with equal positive weights integrate normalized degree <=2 exactly.
using V = array<double, 3>;
void sphere() {
  vector<V> grid;
  vector<double> weights;
  for (int j = 0; j <= 32; j++) {
    double z = cos(j * pi / 32), r = sin(j * pi / 32);
    int count = (j == 0 || j == 32) ? 1 : 32;
    double w =
        (cos(max(0., j - .5) * pi / 32) - cos(min(32., j + .5) * pi / 32)) /
        (2 * count);
    for (int i = 0; i < count; i++) {
      double a = i * 2 * pi / count;
      grid.push_back({r * cos(a), r * sin(a), z});
      weights.push_back(w);
    }
  }
  vector<int> axes = {0, 481, 489, 497, 505, int(grid.size()) - 1};
  auto kernel = [&](int i, int j) {
    double d = 0;
    for (int k = 0; k < 3; k++)
      d += pow(grid[i][k] - grid[j][k], 2);
    return exp(-2 * d);
  };
  vector<double> mean(grid.size()), penalty(grid.size());
  for (int i = 0; i < int(grid.size()); i++)
    for (int j = 0; j < int(grid.size()); j++)
      mean[i] += weights[j] * kernel(i, j);
  vector<int> greedy;
  for (int t = 1; t <= 6; t++) {
    int best = 0;
    for (int i = 1; i < int(grid.size()); i++)
      if (t * mean[i] - penalty[i] > t * mean[best] - penalty[best])
        best = i;
    greedy.push_back(best);
    for (int i = 0; i < int(grid.size()); i++)
      penalty[i] += kernel(i, best);
  }
  for (auto ids : {axes, greedy}) {
    double error = 0;
    for (int k = 0; k < 3; k++)
      for (int j = -1; j < 3; j++) {
        double q = 0;
        for (int i : ids)
          q += grid[i][k] * (j < 0 ? 1 : grid[i][j]) / 6;
        error = max(error, abs(q - (k == j ? 1. / 3 : 0)));
      }
    cout << "sphere " << error;
    for (int degree : {1, 32, 256}) {
      double ref = 0, q = 0;
      for (int i = 0; i < int(grid.size()); i++)
        ref += weights[i] * pow(max(0., grid[i][2]), degree);
      for (int i : ids)
        q += pow(max(0., grid[i][2]), degree) / 6;
      cout << " " << ref << " " << q << " " << 1. / (2 * (degree + 1));
    }
    cout << endl;
  }
}
int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  ofstream out(argv[1], ios::binary);
  for (double g : {.3, .9})
    slab(out, 1, g, 0., 1., 1.);
  for (bool narrow : {false, true})
    for (bool adaptive : {false, true})
      sparse(narrow, adaptive);
  sphere();
  return !out;
}
