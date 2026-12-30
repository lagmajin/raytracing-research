#define GRID123_LIBRARY
#include "grid123.cpp"
#include <cuda_runtime.h>
struct Node {
  V lo, step;
  int n, first;
};
struct Index {
  int start, count, child;
};
template <bool root>
__device__ double walk(const Node *nodes, const Index *cells, const int *ids,
                       const Tri *geom, V origin, V d, int node, double t,
                       double end, double best) {
  Node g = nodes[node];
  int c[3];
  double next[3];
  for (int j = 0; j < 3; ++j) {
    c[j] =
        max(0, min(g.n - 1,
                   int(floor((origin[j] + t * d[j] - g.lo[j]) / g.step[j]))));
    next[j] =
        d[j] == 0
            ? 1e30
            : (g.lo[j] + (c[j] + (d[j] > 0)) * g.step[j] - origin[j]) / d[j];
  }
  while (t <= end && t < best) {
    Index cell = cells[g.first + c[0] + g.n * (c[1] + g.n * c[2])];
    int j = next[1] < next[0] ? 1 : 0;
    if (next[2] < next[j])
      j = 2;
    if constexpr (root) {
      if (cell.child >= 0)
        best = walk<false>(nodes, cells, ids, geom, origin, d, cell.child, t,
                           fmin(end, next[j]), best);
    }
    for (int k = 0; k < cell.count; k++)
      best = fmin(best,
                  intersectGridTriangle(geom[ids[cell.start + k]], d, origin));
    t = next[j];
    c[j] += d[j] > 0 ? 1 : -1;
    if (c[j] < 0 || c[j] >= g.n)
      break;
    next[j] += g.step[j] / fabs(d[j]);
  }
  return best;
}
__global__ void traceGrid(const Node *nodes, const Index *cells, const int *ids,
                          const Tri *geom, V origin, const V *rays,
                          double *depth, int n) {
  int i = blockIdx.x * blockDim.x + threadIdx.x;
  if (i < n)
    depth[i] =
        walk<true>(nodes, cells, ids, geom, origin, rays[i], 0, 0., 1e30, 1e30);
}
void check(cudaError_t e) {
  if (e != cudaSuccess)
    throw runtime_error(cudaGetErrorString(e));
}
template <class T> struct Buffer {
  T *data = nullptr;
  explicit Buffer(const vector<T> &v) {
    check(cudaMalloc(&data, v.size() * sizeof(T)));
    check(cudaMemcpy(data, v.data(), v.size() * sizeof(T),
                     cudaMemcpyHostToDevice));
  }
  Buffer(const Buffer &) = delete;
  ~Buffer() { cudaFree(data); }
};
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
  vector<double> depths(rays.size()), ref;
  Buffer<Tri> geom(tris);
  Buffer<V> directions(rays);
  Buffer<double> out(depths);
  cudaEvent_t a, z;
  check(cudaEventCreate(&a));
  check(cudaEventCreate(&z));
  using Timer = chrono::steady_clock;
  for (auto [n, k] : {pair{128, 0}, pair{32, 128}, pair{32, 512}}) {
    auto begin = Timer::now();
    Grid g(b, n, items, k);
    vector<Node> nodes;
    vector<Index> cells;
    vector<int> ids;
    auto append = [&](const Grid &q) {
      nodes.push_back({q.bounds.lo, q.step, q.n, int(cells.size())});
      for (int i = 0; i < q.n * q.n * q.n; i++)
        cells.push_back(
            {int(ids.size()) + q.offsets[i], q.offsets[i + 1] - q.offsets[i],
             q.child.empty() || q.child[i] < 0 ? -1 : q.child[i] + 1});
      ids.insert(ids.end(), q.ids.begin(), q.ids.end());
    };
    append(g);
    for (auto &child : g.sub)
      append(child);
    auto upload = Timer::now();
    Buffer<Node> nd(nodes);
    Buffer<Index> ci(cells);
    Buffer<int> id(ids);
    check(cudaDeviceSynchronize());
    auto ready = Timer::now();
    vector<float> times;
    for (int r = 0; r < 24; r++) {
      check(cudaEventRecord(a));
      traceGrid<<<(rays.size() + 127) / 128, 128>>>(
          nd.data, ci.data, id.data, geom.data, eye, directions.data, out.data,
          int(rays.size()));
      check(cudaGetLastError());
      check(cudaEventRecord(z));
      check(cudaEventSynchronize(z));
      float ms;
      check(cudaEventElapsedTime(&ms, a, z));
      if (r >= 3)
        times.push_back(ms);
    }
    sort(times.begin(), times.end());
    check(cudaMemcpy(depths.data(), out.data, depths.size() * sizeof(double),
                     cudaMemcpyDeviceToHost));
    if (ref.empty())
      for (auto &d : rays)
        ref.push_back(g.trace(d, 0, 1e30, 1e30));
    int bad = 0;
    for (size_t i = 0; i < ref.size(); i++)
      bad += ref[i] != depths[i];
    cout << n << " " << k << " "
         << nodes.size() * sizeof(Node) + cells.size() * sizeof(Index) +
                ids.size() * sizeof(int)
         << " " << chrono::duration<double, milli>(upload - begin).count()
         << " " << chrono::duration<double, milli>(ready - upload).count()
         << " " << times[10] << " " << times[19] << " " << bad << endl;
    if (bad)
      return 1;
  }
  check(cudaEventDestroy(a));
  check(cudaEventDestroy(z));
}
