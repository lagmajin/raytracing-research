#define BVH114_LIBRARY
#include "bvh114.cpp"
#include <span>
using Clock = chrono::steady_clock;
V mul(V a, double k) {
  for (double &v : a)
    v *= k;
  return a;
}
using Segment = pair<double, double>;
constexpr int N = 128;
// Clip a homogeneous polygon against one plane before perspective division.
// A triangle clipped by two parallel half-spaces has at most five
// vertices. Reuse stack scratch instead of allocating per candidate.
span<V> clip(span<V> poly, span<V> scratch, int axis, double limit,
             bool lower) {
  int count = 0;
  if (poly.empty())
    return scratch.first(count);
  V p = poly.back();
  for (V q : poly) {
    bool a = lower ? p[axis] >= limit : p[axis] <= limit,
         b = lower ? q[axis] >= limit : q[axis] <= limit;
    if (a != b)
      scratch[count++] =
          p + mul(q - p, (limit - p[axis]) / (q[axis] - p[axis]));
    if (b)
      scratch[count++] = q;
    p = q;
  }
  return scratch.first(count);
}
int main(int argc, char **argv) {
  if (argc != 3 && argc != 4)
    return 1;
  load(argv[1]);
  ids.resize(tris.size());
  iota(ids.begin(), ids.end(), 0);
  build(0, ids.size());
  V a{}, u{}, v{};
  ifstream f(argv[1]);
  string line;
  while (getline(f, line)) {
    istringstream s(line);
    string kind, name;
    s >> kind >> name;
    if (kind == "quad" && name == "lamp295") {
      for (auto p : {&a, &u, &v})
        for (double &x : *p)
          s >> x;
      break;
    }
  }
  if (dot(u, u) < 2)
    return 2;
  ofstream file(argv[2], ios::binary);
  V camera = eye;
  int overflow = 0, num = 0, failures = 0;
  for (int y = 12; y < 90 && (argc == 3 || num < 4); y += 13)
    for (int x = 10; x < 160; x += 17) {
      eye = camera;
      V dir = {(x - 79.5) / 80. - .438, (44.5 - y) / 80. - .04167, -.89796};
      double t = walk<0>(dir, overflow);
      if (t > 1e29)
        continue;
      eye = camera + mul(dir, t - 1e-5);
      V d = a - eye, n = cross(u, v);
      double det = dot(d, n);
      if (abs(det) < .1)
        continue;
      int lit = 0;
      for (int j = 0; j < 4; j++)
        for (int i = 0; i < 4; i++)
          lit += walk<0>(d + mul(u, (i + .5) / 4) + mul(v, (j + .5) / 4),
                         overflow) >= .99999;
      if (!lit || lit == 16)
        continue;
      auto start = Clock::now();
      array<vector<Segment>, N> lines;
      V A = mul(cross(v, d), 1 / det), B = mul(cross(d, u), 1 / det),
        C = mul(n, 1 / det);
      auto transform = [&](V p) {
        V r = p - eye;
        return V{dot(A, r), dot(B, r), dot(C, r)};
      };
      // The projection pyramid has 0<=A,B<=C and 0<C<1.
      // A box entirely outside any one plane cannot affect a row.
      auto outside = [&](const Box &box, V plane, double offset = 0.) {
        V corner;
        for (int j = 0; j < 3; j++)
          corner[j] = plane[j] < 0 ? box.lo[j] : box.hi[j];
        return dot(corner - eye, plane) + offset < -1.e-9;
      };
      int candidates = 0;
      for (int node = 0; node < int(nodes.size());) {
        const auto &b = nodes[node];
        if (argc == 3 && (outside(b.b, A) || outside(b.b, B) ||
                          outside(b.b, C - A) || outside(b.b, C - B) ||
                          outside(b.b, C) || outside(b.b, mul(C, -1), 1.))) {
          node = b.escape;
          continue;
        }
        ++node;
        if (b.end - b.begin > 6)
          continue;
        for (int k = b.begin; k < b.end; k++) {
          const auto &tri = tris[ids[k]];
          ++candidates;
          V p = transform(tri.a), q = transform(tri.b), r = transform(tri.c);
          if (max({p[2], q[2], r[2]}) <= 1e-6 ||
              min({p[2], q[2], r[2]}) >= .99999)
            continue;
          array<V, 5> polygon{p, q, r}, scratch;
          span<V> poly = span<V>(polygon).first(3);
          if (min({p[2], q[2], r[2]}) < 1e-6 ||
              max({p[2], q[2], r[2]}) > .99999)
            poly = clip(clip(poly, scratch, 2, 1e-6, true), polygon, 2, .99999,
                        false);
          if (poly.empty())
            continue;
          double lo = 1, hi = 0;
          for (auto &h : poly) {
            h = mul(h, 1 / h[2]);
            lo = min(lo, h[1]);
            hi = max(hi, h[1]);
          }
          for (int j = max(0, int(ceil(lo * N - .5)));
               j < N && (j + .5) / N < hi; j++) {
            double b = (j + .5) / N, L = 1, R = 0;
            V prev = poly.back();
            for (auto h : poly) {
              if ((prev[1] > b) != (h[1] > b)) {
                double s = prev[0] +
                           (h[0] - prev[0]) * (b - prev[1]) / (h[1] - prev[1]);
                L = min(s, L);
                R = max(s, R);
              }
              prev = h;
            }
            if (L < R)
              lines[j].emplace_back(L, R);
          }
        }
      }
      double width = 0;
      int mismatch = 0, open = 0;
      array<double, N * N> grid{};
      for (int j = 0; j < N; j++) {
        auto &row = lines[j];
        sort(row.begin(), row.end());
        double end = 0;
        double before = width;
        auto gap = [&](double left, double right) {
          if (left >= right)
            return;
          width += right - left;
          for (int i = 0; i < N; i++)
            if ((i + .5) / N > left && (i + .5) / N < right)
              grid[j * N + i] = 1.;
        };
        for (auto [l, r] : row) {
          gap(end, l);
          end = max(end, r);
        }
        gap(end, 1);
        double fraction = width - before;
        file.write(reinterpret_cast<char *>(&fraction), 8);
      }
      auto mid = Clock::now();
      for (int j = 0; j < N; j++)
        for (int i = 0; i < N; i++) {
          bool clear = walk<0>(d + mul(u, (i + .5) / N) + mul(v, (j + .5) / N),
                               overflow) >= .99999;
          open += clear;
          mismatch += clear != bool(grid[j * N + i]);
        }
      auto done = Clock::now();
      file.write(reinterpret_cast<char *>(grid.data()), sizeof(grid));
      cout << x << " " << y << " " << mismatch << " " << width / N << " "
           << double(open) / (N * N) << " "
           << chrono::duration<double, milli>(mid - start).count() << " "
           << chrono::duration<double, milli>(done - mid).count() << " "
           << candidates << endl;
      failures += mismatch;
      ++num;
      if (argc == 4 && num == 4)
        break;
    }
  return num == 0 || failures || !file;
}
