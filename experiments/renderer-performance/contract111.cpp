#define BVH114_LIBRARY
#include "bvh114.cpp"
struct Count {
  int tested = 0, passed = 0;
};
vector<Count> counts;
template <bool train> double trace111(V d) {
  double best = 1e30;
  for (int i = 0; i < int(nodes.size());) {
    auto &n = nodes[i];
    double lo = 0, hi = best;
    for (int j = 0; j < 3; j++) {
      double a = (n.b.lo[j] - eye[j]) / d[j], b = (n.b.hi[j] - eye[j]) / d[j];
      lo = max(lo, min(a, b));
      hi = min(hi, max(a, b));
    }
    if (train) {
      counts[i].tested++;
      counts[i].passed += lo <= hi;
    }
    if (lo > hi) {
      i = n.escape;
      continue;
    }
    if (n.end - n.begin <= 6)
      for (int k = n.begin; k < n.end; k++)
        best = min(best, hit(tris[ids[k]], d));
    ++i;
  }
  return best;
}
// Remove internal tests if the observed traversal cost of both children
// on misses is lower than the cost of one parent test. Keep every leaf.
vector<Node> contracted;
void emit(int i, bool parentRemoved) {
  auto n = nodes[i];
  auto c = counts[i];
  bool branch = n.end - n.begin > 6;
  bool remove =
      i && branch && !parentRemoved && c.tested >= 8 && 2 * c.passed > c.tested;
  int pos = contracted.size();
  if (!remove)
    contracted.push_back(n);
  if (branch) {
    emit(i + 1, remove);
    emit(nodes[i + 1].escape, remove);
  }
  if (!remove)
    contracted[pos].escape = contracted.size();
}
int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  load(argv[1]);
  ids.resize(tris.size());
  iota(ids.begin(), ids.end(), 0);
  build(0, ids.size());
  counts.resize(nodes.size());
  vector<V> test;
  vector<double> reference;
  auto start = chrono::steady_clock::now();
  for (int y = 0; y < 180; y++)
    for (int x = 0; x < 320; x++) {
      V d = {(x - 160) / 160. - .438, (90 - y) / 160. - .04167, -.89796};
      if ((x + 3 * y) % 8 == 0)
        trace111<true>(d);
      else
        test.push_back(d);
    }
  emit(0, false);
  cout << nodes.size() << " " << contracted.size() << " "
       << chrono::duration<double, milli>(chrono::steady_clock::now() - start)
              .count()
       << endl;
  for (auto d : test)
    reference.push_back(trace111<false>(d));
  for (int r = 0; r < 6; r++)
    for (int slot = 0; slot < 2; slot++) {
      bool alt = (r + slot) % 2;
      if (alt)
        nodes.swap(contracted);
      start = chrono::steady_clock::now();
      for (size_t i = 0; i < test.size(); i++)
        if (trace111<false>(test[i]) != reference[i])
          return 2;
      cout << alt << " "
           << chrono::duration<double, milli>(chrono::steady_clock::now() -
                                              start)
                  .count()
           << endl;
      if (alt)
        nodes.swap(contracted);
    }
}
