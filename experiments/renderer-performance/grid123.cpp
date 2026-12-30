#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <vector>
using namespace std;
#ifdef __CUDACC__
#define GRID_FN __host__ __device__
#else
#define GRID_FN
#endif
using V = array<double, 3>;
GRID_FN V operator-(V a, V b) {
  for (int i = 0; i < 3; i++)
    a[i] -= b[i];
  return a;
}
V operator+(V a, V b) {
  for (int i = 0; i < 3; i++)
    a[i] += b[i];
  return a;
}
GRID_FN double dot(V a, V b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
GRID_FN V cross(V a, V b) {
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
          a[0] * b[1] - a[1] * b[0]};
}
struct Tri {
  V a, b, c;
};
struct Box {
  V lo, hi;
};
vector<Tri> tris;
vector<Box> boxes;
V eye;
void load(filesystem::path path) {
  ifstream scene(path);
  string line;
  while (getline(scene, line)) {
    istringstream in(line);
    string kind, name;
    in >> kind;
    auto vec = [&]() {
      V v{};
      if (!(in >> v[0] >> v[1] >> v[2]))
        throw runtime_error("vector");
      return v;
    };
    if (kind == "camera")
      eye = vec();
    if (kind == "quad") {
      in >> name;
      auto a = vec(), u = vec(), v = vec();
      tris.push_back({a, a + u, a + v});
      tris.push_back({a + u, a + v, a + u + v});
    }
    if (kind != "obj")
      continue;
    string file;
    in >> name >> file;
    for (int i = 0; i < 12; i++) {
      double x;
      if (!(in >> x) || x != (i % 5 == 0))
        throw runtime_error("Kitchen identity transforms only");
    }
    ifstream obj(path.parent_path() / file);
    if (!obj)
      throw runtime_error(file);
    vector<V> verts;
    string s;
    while (getline(obj, s)) {
      if (s.starts_with("v ")) {
        V v;
        if (sscanf(s.c_str() + 2, "%lf%lf%lf", &v[0], &v[1], &v[2]) != 3)
          throw runtime_error("vertex");
        verts.push_back(v);
      }
      if (s.starts_with("f ")) {
        istringstream f(s.substr(2));
        string token;
        vector<V> face;
        while (f >> token)
          face.push_back(verts.at(stoi(token) - 1));
        for (size_t i = 2; i < face.size(); i++)
          tris.push_back({face[0], face[i - 1], face[i]});
      }
    }
  }
  if (tris.empty())
    throw runtime_error("empty scene");
  for (auto &t : tris) {
    Box b{};
    for (int j = 0; j < 3; j++) {
      b.lo[j] = min({t.a[j], t.b[j], t.c[j]});
      b.hi[j] = max({t.a[j], t.b[j], t.c[j]});
    }
    boxes.push_back(b);
  }
}
GRID_FN double intersectGridTriangle(const Tri &t, V d, V origin) {
  auto u = t.b - t.a, v = t.c - t.a, p = cross(d, v), s = origin - t.a,
       q = cross(s, u);
  double det = dot(u, p);
  if (abs(det) < 1e-14)
    return 1e30;
  double x = dot(s, p) / det, y = dot(d, q) / det, z = dot(v, q) / det;
  return x >= 0 && y >= 0 && x + y <= 1 && z > 1e-6 ? z : 1e30;
}
double hit(const Tri &t,V d){return intersectGridTriangle(t,d,eye);}
struct Grid {
  Box bounds;
  int n;
  V step;
  vector<int> offsets, ids, child;
  vector<Grid> sub;
  Grid(Box b, int size, const vector<int> &items, int threshold)
      : bounds(b), n(size) {
    int count = n * n * n;
    offsets.resize(count + 1);
    for (int j = 0; j < 3; j++)
      step[j] = (b.hi[j] - b.lo[j]) / n;
    auto each = [&](int id, auto fn) {
      int a[3], z[3];
      for (int j = 0; j < 3; j++) {
        a[j] = clamp(int(floor((boxes[id].lo[j] - b.lo[j]) / step[j] - 1e-9)),
                     0, n - 1);
        z[j] = clamp(int(floor((boxes[id].hi[j] - b.lo[j]) / step[j] + 1e-9)),
                     0, n - 1);
      }
      for (int k = a[2]; k <= z[2]; k++)
        for (int y = a[1]; y <= z[1]; y++)
          for (int x = a[0]; x <= z[0]; x++)
            fn(x + n * (y + n * k));
    };
    for (int id : items)
      each(id, [&](int c) { offsets[c + 1]++; });
    for (int i = 0; i < count; i++)
      offsets[i + 1] += offsets[i];
    auto cursor = offsets;
    ids.resize(offsets.back());
    for (int id : items)
      each(id, [&](int c) { ids[cursor[c]++] = id; });
    if (!threshold)
      return;
    child.resize(count, -1);
    vector<int> compact;
    for (int i = 0; i < count; i++) {
      int l = offsets[i], r = offsets[i + 1];
      offsets[i] = int(compact.size());
      if (r - l <= threshold) {
        compact.insert(compact.end(), ids.begin() + l, ids.begin() + r);
        continue;
      }
      Box local{};
      int cell = i;
      for (int j = 0; j < 3; j++) {
        local.lo[j] = b.lo[j] + (cell % n) * step[j];
        local.hi[j] = local.lo[j] + step[j];
        cell /= n;
      }
      child[i] = int(sub.size());
      sub.emplace_back(local, 4, vector<int>(ids.begin() + l, ids.begin() + r),
                       0);
    }
    offsets.back() = int(compact.size());
    ids.swap(compact);
  }
  size_t words() const {
    size_t s = offsets.size() + ids.size() + child.size();
    for (auto &g : sub)
      s += g.words();
    return s;
  }
  double trace(V d, double t, double end, double best) const {
    int c[3];
    V next;
    for (int j = 0; j < 3; j++) {
      c[j] = clamp(int(floor((eye[j] + t * d[j] - bounds.lo[j]) / step[j])), 0,
                   n - 1);
      next[j] =
          d[j] == 0
              ? 1e30
              : (bounds.lo[j] + (c[j] + (d[j] > 0)) * step[j] - eye[j]) / d[j];
    }
    while (t <= end && t < best) {
      int i = c[0] + n * (c[1] + n * c[2]);
      int j = int(min_element(next.begin(), next.end()) - next.begin());
      if (!child.empty() && child[i] >= 0)
        best = sub[child[i]].trace(d, t, min(end, next[j]), best);
      else
        for (int k = offsets[i]; k < offsets[i + 1]; k++)
          best = min(best, hit(tris[ids[k]], d));
      t = next[j];
      c[j] += d[j] > 0 ? 1 : -1;
      if (c[j] < 0 || c[j] >= n)
        break;
      next[j] += step[j] / abs(d[j]);
    }
    return best;
  }
};
#ifndef GRID123_LIBRARY
int main(int argc, char **argv) {
  if (argc != 2)
    return 2;
  load(argv[1]);
  Box b{eye, eye};
  vector<int> items;
  for (auto &box : boxes) {
    items.push_back(int(items.size()));
    for (int j = 0; j < 3; j++) {
      b.lo[j] = min(b.lo[j], box.lo[j] - .001);
      b.hi[j] = max(b.hi[j], box.hi[j] + .001);
    }
  }
  vector<V> rays;
  for (int y = 0; y < 180; y++)
    for (int x = 0; x < 320; x++)
      rays.push_back(
          {(x - 160) / 160. - .438, (90 - y) / 160. - .04167, -.89796});
  vector<double> ref;
  for (int i = 0; i < 32; i++) {
    double best = 1e30;
    for (auto &t : tris)
      best = min(best, hit(t, rays[i * 1789]));
    ref.push_back(best);
  }
  using clock_timing = chrono::steady_clock;
  for (auto [n, k] :
       {pair{32, 0}, pair{128, 0}, pair{32, 128}, pair{32, 512}}) {
    auto start = clock_timing::now();
    Grid g(b, n, items, k);
    auto ready = clock_timing::now();
    vector<double> depths(rays.size());
    for (int i = 0; i < 5; i++)
      for (size_t j = 0; j < rays.size(); j++)
        depths[j] = g.trace(rays[j], 0, 1e30, 1e30);
    auto stop = clock_timing::now();
    for (int i = 0; i < 32; i++)
      if (depths[i * 1789] != ref[i])
        throw runtime_error("brute mismatch");
    static vector<double> base = depths;
    if (base != depths)
      throw runtime_error("grid mismatch");
    cout << tris.size() << " " << n << " " << k << " " << g.sub.size() << " "
         << 4 * g.words() << " "
         << chrono::duration<double, milli>(ready - start).count() << " "
         << chrono::duration<double, milli>(stop - ready).count() / 5 << endl;
  }
}

#endif
