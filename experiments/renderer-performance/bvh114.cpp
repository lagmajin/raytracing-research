#define GRID123_LIBRARY
#include "grid123.cpp"
#include <numeric>
struct Node {
  Box b;
  int begin, end, escape;
};
vector<Node> nodes;
vector<int> ids;
vector<Tri> rows;
int build(int a, int b) {
  int i = nodes.size();
  Box box = boxes[ids[a]];
  for (int k = a + 1; k < b; k++)
    for (int j = 0; j < 3; j++) {
      auto &v = boxes[ids[k]];
      box.lo[j] = min(box.lo[j], v.lo[j]);
      box.hi[j] = max(box.hi[j], v.hi[j]);
    }
  nodes.push_back({box, a, b, 0});
  if (b - a > 6) {
    V extent = box.hi - box.lo;
    int j = max_element(extent.begin(), extent.end()) - extent.begin(),
        m = (a + b) / 2;
    auto key = [j](int t) { return boxes[t].hi[j] + boxes[t].lo[j]; };
    nth_element(ids.begin() + a, ids.begin() + m, ids.begin() + b,
                [&](int l, int r) { return key(l) < key(r); });
    build(a, m);
    build(m, b);
  }
  nodes[i].escape = nodes.size();
  return i;
}
double transformed(int k, V d) {
  auto &r = rows[k];
  double det = dot(r.c, d);
  if (abs(det) < 1e-12)
    return hit(tris[k], d);
  V q = eye - tris[k].a;
  double t = -dot(q, r.c) / det;
  for (int j = 0; j < 3; j++)
    q[j] += t * d[j];
  double u = dot(q, r.a), v = dot(q, r.b);
  if (min({abs(u), abs(v), abs(u + v - 1), abs(t - 1e-6)}) < 1e-9)
    return hit(tris[k], d);
  return t > 1e-6 && u >= 0 && v >= 0 && u + v <= 1 ? t : 1e30;
}
template <int N, bool transform = false> double walk(V d, int &overflow) {
  int stack[N + 1], top = 0, i = 0, stop = -1;
  double best = 1e30;
  while (i < int(nodes.size())) {
    auto &node = nodes[i];
    double lo = 0, hi = best;
    for (int j = 0; j < 3; j++) {
      double a = (node.b.lo[j] - eye[j]) / d[j],
             b = (node.b.hi[j] - eye[j]) / d[j];
      lo = max(lo, min(a, b));
      hi = min(hi, max(a, b));
    }
    if (lo <= hi) {
      if (node.end - node.begin > 6) {
        if (N && stop < 0) {
          if (top < N)
            stack[top++] = nodes[i + 1].escape;
          else {
            stop = nodes[i + 1].escape;
            overflow++;
          }
        }
        ++i;
        continue;
      }
      for (int j = node.begin; j < node.end; j++) {
        int k = ids[j];
        best = min(best, transform ? transformed(k, d) : hit(tris[k], d));
      }
    }
    // Thread through the left subtree when the local stack fills.
    if (!N || stop >= 0) {
      i = node.escape;
      if (i == stop)
        stop = -1;
    } else if (top)
      i = stack[--top];
    else
      break;
  }
  return best;
}
#ifndef BVH114_LIBRARY
int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  load(argv[1]);
  ids.resize(tris.size());
  iota(ids.begin(), ids.end(), 0);
  build(0, ids.size());
  for (auto &t : tris) {
    V u = t.b - t.a, v = t.c - t.a, n = cross(u, v), a = cross(v, n),
      b = cross(n, u);
    double s = dot(n, n);
    if (s > 0)
      for (int j = 0; j < 3; j++) {
        a[j] /= s;
        b[j] /= s;
      }
    rows.push_back({a, b, n});
  }
  vector<V> rays;
  vector<double> ref;
  int overflow = 0;
  for (int y = 0; y < 180; y++)
    for (int x = 0; x < 320; x++) {
      rays.push_back(
          {(x - 160) / 160. - .438, (90 - y) / 160. - .04167, -.89796});
      ref.push_back(walk<64>(rays.back(), overflow));
    }
  for (int j = 0; j < 32; j++) {
    double z = 1e30;
    for (auto &t : tris)
      z = min(z, hit(t, rays[j * 1789]));
    if (z != ref[j * 1789])
      return 2;
  }
  for (int r = 0; r < 5; r++)
    for (auto fn : {walk<64>, walk<64, true>, walk<4>, walk<0>}) {
      int bad = 0;
      overflow = 0;
      auto start = chrono::steady_clock::now();
      for (int i = 0; i < int(rays.size()); i++)
        bad += abs(fn(rays[i], overflow) - ref[i]) > 1e-8;
      cout << chrono::duration<double, milli>(chrono::steady_clock::now() -
                                              start)
                  .count()
           << " " << overflow << " " << bad << endl;
      if (bad)
        return 3;
    }
}
#endif
